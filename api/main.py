"""C10 API service: FastAPI app, /api/v1 (REQ-F-19, REQ-I-03/04/05)."""
from __future__ import annotations

import asyncio
import os
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from api.routes import admin, assistant, auth, evaluation, events, ingest, reports, samples
from api.security import decode, hash_password
from api.state import RT, ensure_camera
from lpr.config import PIPELINE_VERSION
from store.models import SessionLocal, User, init_db

WEB_DIST = os.path.join(os.path.dirname(os.path.dirname(__file__)), "web", "dist")


def seed() -> None:
    init_db()
    with SessionLocal() as db:
        if not db.query(User).count():
            for u, r, n in (("admin", "admin", "Campus Administrator"), ("operator", "operator", "Gate Operator"),
                            ("viewer", "viewer", "Auditor")):
                pw = os.environ.get(f"LPR_{u.upper()}_PASSWORD", f"{u}123")
                db.add(User(username=u, role=r, full_name=n, password_hash=hash_password(pw)))
            db.commit()
            print("[lpr] created demo users admin/admin123, operator/operator123, viewer/viewer123 - change them!")
    # Real recorded clips from samples/videos play on the entry-gate camera; the simulator stays as a labelled demo.
    ensure_camera("gate-entry", "Entry gate (recorded clips)", "folder", "Entry gate, lane 1", "samples/videos")
    ensure_camera("gate-1", "Demo: synthetic plates", "simulator", "Generated scenes, not a real camera", "simulator")
    ensure_camera("upload", "Manual upload", "upload", "Dashboard uploads", "")
    from store.models import Camera
    with SessionLocal() as db:   # relabel demo cameras created by earlier versions
        for cid, name in (("gate-1", "Demo: synthetic plates"), ("gate-2", "Demo exit: synthetic plates")):
            c = db.get(Camera, cid)
            if c and c.kind == "simulator" and not c.name.startswith("Demo"):
                c.name, c.location = name, "Generated scenes, not a real camera"
        db.commit()


def _retention_loop() -> None:
    while True:
        time.sleep(6 * 3600)
        try:
            admin.run_retention()
        except Exception as e:  # pragma: no cover
            print("[lpr] retention failed:", e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    seed()
    RT.init()
    RT.loop = asyncio.get_running_loop()
    # warm the models in the background so the first request is fast
    threading.Thread(target=lambda: (RT.pipeline.versions()), daemon=True).start()
    threading.Thread(target=_retention_loop, daemon=True).start()
    if os.environ.get("LPR_AUTOSTART_SIM") == "1":
        threading.Thread(target=lambda: ingest.start_stream("gate-1", "system"), daemon=True).start()
    yield


app = FastAPI(title="Hybrid OCR-VLM License Plate Recognition API", version=PIPELINE_VERSION, lifespan=lifespan,
              docs_url="/api/docs", openapi_url="/api/v1/openapi.json")
app.add_middleware(CORSMiddleware, allow_origins=os.environ.get("LPR_CORS", "http://localhost:5173").split(","),
                   allow_credentials=True, allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    if not request.url.path.startswith("/api/docs"):
        resp.headers.setdefault("Content-Security-Policy",
                                "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
                                "font-src 'self' data: https://fonts.gstatic.com; connect-src 'self' ws: wss:; frame-ancestors 'none'")
    return resp


# RFC 9457 problem details
def _problem(status: int, title: str, detail, instance: str) -> JSONResponse:
    return JSONResponse({"type": "about:blank", "title": title, "status": status, "detail": detail, "instance": instance},
                        status_code=status, media_type="application/problem+json")


@app.exception_handler(HTTPException)
async def http_exc(request: Request, exc: HTTPException):
    from http import HTTPStatus
    r = _problem(exc.status_code, HTTPStatus(exc.status_code).phrase, exc.detail, request.url.path)
    for k, v in (exc.headers or {}).items():
        r.headers[k] = v
    return r


@app.exception_handler(RequestValidationError)
async def val_exc(request: Request, exc: RequestValidationError):
    msg = "; ".join(f"{'.'.join(str(x) for x in e['loc'][1:])}: {e['msg']}" for e in exc.errors())
    return _problem(422, "Unprocessable Content", msg, request.url.path)


API = "/api/v1"
for r in (auth.router, events.router, ingest.router, admin.router, reports.router, evaluation.router, samples.router, assistant.router):
    app.include_router(r, prefix=API)


@app.get(f"{API}/health")
def health():
    from api.routes.ingest import STREAMS
    return {"status": "ok", "version": PIPELINE_VERSION, "pipeline_ready": RT.pipeline is not None,
            "fallback_breaker": RT.pipeline.fallback.breaker.state if RT.pipeline else None,
            "streams": {k: {"running": v.get("running"), "error": v.get("error")} for k, v in STREAMS.items()}}


@app.get("/metrics", response_class=PlainTextResponse)
def metrics():
    return RT.prometheus()


@app.websocket(f"{API}/stream")
async def stream(ws: WebSocket):
    token = ws.query_params.get("token", "")
    try:
        decode(token)
    except HTTPException:
        await ws.close(code=4401)
        return
    await ws.accept()
    RT.clients.add(ws)
    try:
        await ws.send_json({"type": "hello", "version": PIPELINE_VERSION})
        while True:
            msg = await ws.receive_text()
            if msg == "ping":
                await ws.send_text('{"type":"pong"}')
    except WebSocketDisconnect:
        pass
    finally:
        RT.clients.discard(ws)


# ---- single-page dashboard ------------------------------------------------------------------
if os.path.isdir(WEB_DIST):
    app.mount("/assets", StaticFiles(directory=os.path.join(WEB_DIST, "assets")), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith(("api/", "metrics")):
            raise HTTPException(404, "Not Found")   # unknown API paths are errors, never the dashboard page
        f = os.path.join(WEB_DIST, path)
        if path and os.path.isfile(f) and os.path.realpath(f).startswith(os.path.realpath(WEB_DIST)):
            return FileResponse(f)
        return FileResponse(os.path.join(WEB_DIST, "index.html"))
