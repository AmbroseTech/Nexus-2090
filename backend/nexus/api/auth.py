import re
from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select

from nexus.api.deps import COOKIE, Admin, CurrentUser, Db, audit, client_ip
from nexus.models import AuditLog, AuthSession, Role, User, now
from nexus.security import hash_password, hash_token, new_token, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if not EMAIL.match(v):
            raise ValueError("Enter a valid email address")
        return v


class Registration(Credentials):
    name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=10, max_length=200)


def view(u: User) -> dict:
    return {
        "id": u.id,
        "email": u.email,
        "name": u.name,
        "role": u.role,
        "preferences": u.preferences,
        "google": bool(u.google_sub),
    }


async def open_session(s, request: Request, response: Response, user: User) -> dict:
    settings = request.app.state.services.settings
    token, digest = new_token()
    s.add(AuthSession(token_hash=digest, user_id=user.id, expires_at=now() + timedelta(hours=settings.session_hours)))
    await s.execute(delete(AuthSession).where(AuthSession.expires_at < now()))
    await s.commit()
    response.set_cookie(
        COOKIE,
        token,
        max_age=settings.session_hours * 3600,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    return view(user)


def limit(request: Request, key: str) -> None:
    n = request.app.state.services.settings.login_rate_per_minute
    if not request.app.state.limiter.allow(f"auth:{client_ip(request)}:{key}", n):
        raise HTTPException(429, "Too many attempts. Wait a minute and try again.")


@router.get("/options")
async def options(request: Request):
    st = request.app.state.services.settings
    return {"registration": st.allow_registration, "demo": st.demo_enabled, "google": st.google_enabled}


@router.post("/register", status_code=201)
async def register(body: Registration, request: Request, response: Response, s: Db):
    if not request.app.state.services.settings.allow_registration:
        raise HTTPException(403, "Registration is closed")
    limit(request, "register")
    if (await s.execute(select(User.id).where(User.email == body.email))).first():
        raise HTTPException(409, "An account with this email already exists")
    u = User(email=body.email, name=body.name.strip(), password_hash=hash_password(body.password), role=Role.OPERATOR)
    s.add(u)
    await s.flush()
    audit(s, request, u.id, "auth.register")
    return await open_session(s, request, response, u)


@router.post("/login")
async def login(body: Credentials, request: Request, response: Response, s: Db):
    limit(request, body.email)
    u = (await s.execute(select(User).where(User.email == body.email))).scalar_one_or_none()
    if not verify_password(u.password_hash if u else None, body.password) or not u:
        audit(s, request, u.id if u else None, "auth.login_failed")
        await s.commit()
        raise HTTPException(401, "Email or password is incorrect")
    audit(s, request, u.id, "auth.login")
    return await open_session(s, request, response, u)


@router.post("/demo")
async def demo(request: Request, response: Response, s: Db):
    """One-click demo account. Exists only when the operator enables it."""
    st = request.app.state.services.settings
    if not st.demo_enabled:
        raise HTTPException(404, "The demo account is not enabled")
    limit(request, "demo")
    u = (await s.execute(select(User).where(User.email == st.demo_email))).scalar_one()
    if u.role == Role.ADMIN:
        raise HTTPException(403, "The demo account cannot be an administrator")
    audit(s, request, u.id, "auth.demo_login")
    return await open_session(s, request, response, u)


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response, s: Db):
    token = request.cookies.get(COOKIE)
    if token:
        await s.execute(delete(AuthSession).where(AuthSession.token_hash == hash_token(token)))
        await s.commit()
    response.delete_cookie(COOKIE, path="/")


@router.get("/me")
async def me(user: CurrentUser):
    return view(user)


class Profile(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    notes: str = Field(default="", max_length=800)


@router.put("/me")
async def update_me(body: Profile, user: CurrentUser, s: Db):
    u = await s.get(User, user.id)
    assert u
    u.name, u.preferences = body.name.strip(), {**u.preferences, "notes": body.notes}
    await s.commit()
    return view(u)


@router.get("/users")
async def users(_: Admin, s: Db):
    rows = (await s.execute(select(User).order_by(User.created_at))).scalars()
    return [{**view(u), "created_at": u.created_at} for u in rows]


class RoleChange(BaseModel):
    role: Role


@router.put("/users/{user_id}/role")
async def set_role(user_id: str, body: RoleChange, request: Request, me: Admin, s: Db):
    u = await s.get(User, user_id)
    if not u:
        raise HTTPException(404, "User not found")
    if u.id == me.id:
        raise HTTPException(400, "You cannot change your own role")
    u.role = body.role
    audit(s, request, me.id, "user.role", u.id, role=body.role)
    await s.commit()
    return view(u)


@router.get("/audit")
async def audit_log(_: Admin, s: Db, limit: int = 100):
    rows = (await s.execute(select(AuditLog).order_by(AuditLog.id.desc()).limit(min(limit, 500)))).scalars()
    return [
        {
            "id": r.id,
            "user_id": r.user_id,
            "action": r.action,
            "target": r.target,
            "detail": r.detail,
            "at": r.created_at,
        }
        for r in rows
    ]
