import time
from collections import OrderedDict, defaultdict

from fastapi import APIRouter, Cookie, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.concurrency import run_in_threadpool

from .. import config
from ..errors import ApiError
from ..infra import db
from ..security import hasher, current_user, new_session, token_hash, verify_password

router = APIRouter(prefix="/auth", tags=["Аутентификация"])
_attempts: dict[str, list[float]] = defaultdict(list)


class Login(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


class Registration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    password: str = Field(min_length=8, max_length=200)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value):
        return value.strip().lower() if isinstance(value, str) else value


_registration_attempts: OrderedDict[str, list[float]] = OrderedDict()


@router.post("/register", status_code=201)
async def register(body: Registration, request: Request):
    key = request.headers.get("x-real-ip") or (request.client.host if request.client else "unknown")
    now = time.monotonic()
    recent = [attempt for attempt in _registration_attempts.get(key, ()) if now - attempt < 60]
    if len(recent) >= 5:
        raise ApiError(429, "TOO_MANY_ATTEMPTS", "Слишком много попыток регистрации. Повторите через минуту")
    _registration_attempts[key] = [*recent, now]
    _registration_attempts.move_to_end(key)
    if len(_registration_attempts) > 4096:
        _registration_attempts.popitem(last=False)

    hashed = await run_in_threadpool(hasher.hash, body.password)
    user = await db.one(db.main, """INSERT INTO users(email,password_hash,role_code)
        VALUES(:email,:password,'investor') ON CONFLICT DO NOTHING RETURNING user_id""",
                        email=body.email, password=hashed)
    if user is None:
        raise ApiError(409, "EMAIL_EXISTS", "Этот email уже зарегистрирован")
    return {"status": "registered"}


class MobileRefresh(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=200)


def _set_cookie(resp: Response, token: str) -> None:
    resp.set_cookie("refresh", token, max_age=7 * 86400, httponly=True, secure=config.COOKIE_SECURE,
                    samesite="strict", path="/api/v1/auth")


async def authenticate(body: Login, request: Request) -> dict:
    key = f"{request.headers.get('x-real-ip') or request.client.host}:{body.email.lower()}"
    now = time.monotonic()
    _attempts[key] = [t for t in _attempts[key] if now - t < 60]
    if len(_attempts[key]) >= 5:
        raise ApiError(429, "TOO_MANY_ATTEMPTS", "Слишком много попыток входа. Повторите через минуту")
    user = await db.one(db.main, "SELECT * FROM users WHERE lower(email)=lower(:e)", e=body.email)
    if not user or not user["is_active"] or not verify_password(user["password_hash"], body.password):
        _attempts[key].append(now)
        raise ApiError(401, "BAD_CREDENTIALS", "Неверный email или пароль")
    return user


@router.post("/login")
async def login(body: Login, request: Request, response: Response):
    user = await authenticate(body, request)
    access, refresh = await new_session(user["user_id"])
    _set_cookie(response, refresh)
    return {"access_token": access}


async def rotate_refresh(refresh: str | None, *, is_mobile: bool = False) -> tuple[str, str]:
    # single UPDATE makes rotation atomic: a token can be used only once
    s = refresh and await db.one(db.main, """UPDATE refresh_sessions s SET revoked_at=now() FROM users u
        WHERE s.token_hash=:h AND s.revoked_at IS NULL AND s.expires_at>now() AND u.user_id=s.user_id AND u.is_active
        AND s.is_mobile=:mobile AND (NOT :mobile OR u.role_code='investor') RETURNING s.user_id""",
                       h=token_hash(refresh), mobile=is_mobile)
    if not s:
        raise ApiError(401, "UNAUTHORIZED", "Требуется вход в систему")
    return await new_session(s["user_id"], is_mobile=is_mobile)


@router.post("/refresh")
async def refresh(response: Response, refresh: str | None = Cookie(None)):
    access, new = await rotate_refresh(refresh)
    _set_cookie(response, new)
    return {"access_token": access}


@router.post("/mobile/login")
async def mobile_login(body: Login, request: Request):
    user = await authenticate(body, request)
    if user["role_code"] != "investor":
        raise ApiError(403, "MOBILE_INVESTOR_ONLY", "Мобильный клиент доступен инвестору")
    access, refresh = await new_session(user["user_id"], is_mobile=True)
    return {"access_token": access, "refresh_token": refresh, "email": user["email"], "user_id": user["user_id"],
            "data_mode": config.DATA_MODE}


@router.post("/mobile/refresh")
async def mobile_refresh(body: MobileRefresh):
    access, refresh = await rotate_refresh(body.refresh_token, is_mobile=True)
    return {"access_token": access, "refresh_token": refresh}


@router.post("/mobile/logout", status_code=204)
async def mobile_logout(body: MobileRefresh):
    await db.rows(db.main, """UPDATE refresh_sessions SET revoked_at=now()
        WHERE token_hash=:h AND revoked_at IS NULL AND is_mobile""", h=token_hash(body.refresh_token))


@router.post("/logout", status_code=204)
async def logout(response: Response, user: dict = Depends(current_user)):
    await db.rows(db.main, "UPDATE refresh_sessions SET revoked_at=now() WHERE session_id=:s", s=user["sid"])
    response.delete_cookie("refresh", path="/api/v1/auth")


@router.get("/me")
async def me(user: dict = Depends(current_user)):
    return {**{k: user[k] for k in ("user_id", "email", "role_code", "permissions")}, "data_mode": config.DATA_MODE}
