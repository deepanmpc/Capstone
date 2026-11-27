"""REQ-S-01/02/06: argon2id passwords, short-lived JWT access + refresh tokens, RBAC, login lockout."""
from __future__ import annotations

import os
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordBearer

from store.models import DATA_DIR, SessionLocal, User

_ph = PasswordHasher()
ACCESS_MIN = int(os.environ.get("LPR_ACCESS_MIN", "15"))
REFRESH_H = int(os.environ.get("LPR_REFRESH_H", "8"))
ROLES = {"viewer": 1, "operator": 2, "admin": 3}


def _secret() -> str:
    s = os.environ.get("LPR_JWT_SECRET")
    if s:
        return s
    path = os.path.join(DATA_DIR, ".jwt_secret")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(secrets.token_hex(32))
        os.chmod(path, 0o600)
    return open(path).read().strip()


SECRET = _secret()
oauth2 = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token", auto_error=False)


def hash_password(p: str) -> str:
    return _ph.hash(p)


def verify_password(p: str, h: str) -> bool:
    try:
        return _ph.verify(h, p)
    except (VerifyMismatchError, Exception):
        return False


def make_token(user: User, kind: str = "access") -> str:
    exp = datetime.now(timezone.utc) + (timedelta(minutes=ACCESS_MIN) if kind == "access" else timedelta(hours=REFRESH_H))
    return jwt.encode({"sub": user.username, "role": user.role, "typ": kind, "exp": exp, "jti": secrets.token_hex(8)},
                      SECRET, algorithm="HS256")


def decode(token: str, kind: str = "access") -> dict:
    try:
        data = jwt.decode(token, SECRET, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, "Token expired")
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid token")
    if data.get("typ") != kind:
        raise HTTPException(401, "Wrong token type")
    return data


class Principal:
    def __init__(self, username: str, role: str) -> None:
        self.username, self.role = username, role

    def can(self, role: str) -> bool:
        return ROLES.get(self.role, 0) >= ROLES[role]


def current_user(request: Request, token: str | None = Depends(oauth2)) -> Principal:
    token = token or request.query_params.get("token")
    if not token:
        raise HTTPException(401, "Not authenticated", headers={"WWW-Authenticate": "Bearer"})
    data = decode(token)
    with SessionLocal() as db:
        u = db.query(User).filter_by(username=data["sub"]).first()
        if not u or not u.active:
            raise HTTPException(401, "User disabled")
        return Principal(u.username, u.role)


def require(role: str):
    def dep(p: Principal = Depends(current_user)) -> Principal:
        if not p.can(role):
            raise HTTPException(403, f"Requires role '{role}'")
        return p
    return dep
