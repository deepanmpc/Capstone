"""Model evaluation runs (REQ-A-01..03): ablation A1-A5, by-condition accuracy, tau sweep, error list."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from api import audit
from api.security import Principal, require
from api.state import RT, new_job, run_job
from lpr import evaluate
from store.models import EvalRun, SessionLocal

router = APIRouter(prefix="/evaluation", tags=["evaluation"])


@router.post("/run")
async def start_eval(per_condition: int = Form(10), seed: int = Form(42), dataset: UploadFile | None = File(None),
                     p: Principal = Depends(require("admin"))):
    if dataset is not None and dataset.filename:
        data = await dataset.read()
        try:
            samples = evaluate.zip_set(data)
        except Exception as e:
            raise HTTPException(422, f"Could not read dataset: {e}")
        if not samples:
            raise HTTPException(422, "No labelled images found in ZIP")
        name = f"upload:{dataset.filename} ({len(samples)} images)"
    else:
        per_condition = max(2, min(per_condition, 100))
        samples = None
        name = f"synthetic D3: {per_condition}/condition x 6 conditions, seed {seed}"
    with SessionLocal() as db:
        run = EvalRun(created_by=p.username, dataset=name)
        db.add(run)
        db.commit()
        rid = run.id
        audit.write(db, p.username, "evaluation_start", rid, {"dataset": name})
    job = new_job("evaluation", run_id=rid, dataset=name)

    def work(j):
        smp = samples or evaluate.synthetic_set(per_condition, seed)
        j["total"] = len(smp)

        def prog(i, n):
            j["progress"] = round(i / n, 3)
            if i % 3 == 0 or i == n:
                RT.broadcast({"type": "job", "job": j})
        res = evaluate.run(smp, RT.settings, prog)
        with SessionLocal() as db:
            r = db.get(EvalRun, rid)
            r.status, r.result = "done", res
            db.commit()
        j["result_ready"] = True

    run_job(job, work)
    return {"run_id": rid, "job": job}


@router.get("/runs")
def runs(p: Principal = Depends(require("viewer"))):
    with SessionLocal() as db:
        return [{"id": r.id, "created_at": r.created_at.isoformat(), "created_by": r.created_by, "dataset": r.dataset,
                 "status": r.status, "summary": [{"config": x["config"], "exact_match": x["exact_match"]}
                                                 for x in (r.result or {}).get("results", [])]}
                for r in db.query(EvalRun).order_by(EvalRun.created_at.desc()).limit(30).all()]


@router.get("/runs/{rid}")
def run_detail(rid: str, p: Principal = Depends(require("viewer"))):
    with SessionLocal() as db:
        r = db.get(EvalRun, rid)
        if not r:
            raise HTTPException(404, "Run not found")
        return {"id": r.id, "created_at": r.created_at.isoformat(), "created_by": r.created_by, "dataset": r.dataset,
                "status": r.status, "result": r.result}
