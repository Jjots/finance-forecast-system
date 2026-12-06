import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error
from fastapi import Depends, Header

from . import config
from .errors import ApiError
from .infra import db

hasher = PasswordHasher()

ANALYST = {"companies.read", "forecasts.read", "compare.run", "forecasts.create", "reports.export",
           "analytics.recommendations", "analytics.quality.read"}
PERMISSIONS = {
    "investor": {"companies.read", "forecasts.read", "compare.run", "favorites.manage",
                 "analytics.recommendations", "analytics.quality.read"},
    "analyst": ANALYST,
    "risk_manager": ANALYST | {"risk.view", "models.view", "forecasts.review"},
    "admin": ANALYST | {"risk.view", "models.view", "users.manage", "data.upload", "data.batches.view",
                        "models.retrain", "system.view"},
    # Service account for Airflow: imports data and starts retraining, nothing else.
    "scheduler": {"data.upload", "data.batches.view", "models.retrain", "models.view"},
}


def verify_password(hashed: str, password: str) -> bool:
    try:
        return hasher.verify(hashed, password)
    except Argon2Error:
        return False


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def new_session(user_id: int, *, is_mobile: bool = False) -> tuple[str, str]:
    """Returns (access_jwt, refresh_token)."""
    sid, refresh = str(uuid.uuid4()), secrets.token_urlsafe(48)
    now = datetime.now(UTC)
    await db.rows(db.main, """INSERT INTO refresh_sessions(session_id,user_id,token_hash,expires_at,is_mobile)
        VALUES(:s,:u,:h,:e,:mobile)""", s=sid, u=user_id, h=token_hash(refresh), e=now + timedelta(days=7), mobile=is_mobile)
    access = jwt.encode({"sub": str(user_id), "sid": sid, "exp": now + timedelta(minutes=15)}, config.JWT_SECRET, "HS256")
    return access, refresh


async def current_user(authorization: str = Header("")) -> dict:
    try:
        claims = jwt.decode(authorization.removeprefix("Bearer "), config.JWT_SECRET, ["HS256"])
    except jwt.PyJWTError:
        raise ApiError(401, "UNAUTHORIZED", "Требуется вход в систему")
    user = await db.one(db.main, """SELECT u.user_id, u.email, u.role_code, s.is_mobile FROM users u JOIN refresh_sessions s USING(user_id)
        WHERE u.user_id=:u AND s.session_id=:s AND s.revoked_at IS NULL AND u.is_active""",
                        u=int(claims["sub"]), s=claims["sid"])
    if not user:
        raise ApiError(401, "UNAUTHORIZED", "Сессия завершена")
    perms = await db.rows(db.main, "SELECT permission_code FROM role_permissions WHERE role_code=:r", r=user["role_code"])
    return {**user, "sid": claims["sid"], "permissions": sorted(p["permission_code"] for p in perms)}


def require(permission: str):
    async def dep(user: dict = Depends(current_user)) -> dict:
        if permission not in user["permissions"]:
            raise ApiError(403, "FORBIDDEN", "Недостаточно прав")
        return user
    return dep
