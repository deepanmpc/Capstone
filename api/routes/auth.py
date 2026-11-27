from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Form, HTTPException
from pydantic import BaseModel

from api import audit
from api.security import Principal, current_user, decode, make_token, verify_password
from store.models import SessionLocal, User

router = APIRouter(prefix="/auth", tags=["auth"])
MAX_FAILS, LOCK_MIN = 5, 15


class RefreshIn(BaseModel):
    refresh_token: str


@router.post("/token")
def login(username: str = Form(...), password: str = Form(...)):
    with SessionLocal() as db:
        u = db.query(User).filter_by(username=username.strip().lower()).first()
        nowt = datetime.now(timezone.utc)
        if u and u.locked_until and u.locked_until.replace(tzinfo=timezone.utc) > nowt:
            raise HTTPException(429, f"Account locked after {MAX_FAILS} failed attempts. Try again later.")
        if not u or not u.active or not verify_password(password, u.password_hash):
            if u:
                u.failed_logins += 1
                if u.failed_logins >= MAX_FAILS:
                    u.locked_until = nowt + timedelta(minutes=LOCK_MIN)
                    u.failed_logins = 0
                db.commit()
            audit.write(db, username[:64], "login_failed")
            raise HTTPException(401, "Incorrect username or password")
        u.failed_logins, u.locked_until = 0, None
        db.commit()
        audit.write(db, u.username, "login")
        return {"access_token": make_token(u), "refresh_token": make_token(u, "refresh"), "token_type": "bearer",
                "user": {"username": u.username, "role": u.role, "full_name": u.full_name}}


@router.post("/refresh")
def refresh(body: RefreshIn):
    data = decode(body.refresh_token, "refresh")
    with SessionLocal() as db:
        u = db.query(User).filter_by(username=data["sub"]).first()
        if not u or not u.active:
            raise HTTPException(401, "User disabled")
        return {"access_token": make_token(u), "refresh_token": make_token(u, "refresh"), "token_type": "bearer"}


@router.get("/me")
def me(p: Principal = Depends(current_user)):
    with SessionLocal() as db:
        u = db.query(User).filter_by(username=p.username).first()
        return {"username": u.username, "role": u.role, "full_name": u.full_name}
