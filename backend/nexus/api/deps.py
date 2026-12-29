from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nexus.models import AuditLog, AuthSession, Mission, Role, User, now
from nexus.security import hash_token

COOKIE = "nexus_session"


async def db_session(request: Request):
    async with request.app.state.services.db.session() as s:
        yield s


Db = Annotated[AsyncSession, Depends(db_session)]


async def current_user(request: Request, s: Db) -> User:
    token = request.cookies.get(COOKIE)
    if token:
        row = (
            await s.execute(
                select(User, AuthSession)
                .join(AuthSession, AuthSession.user_id == User.id)
                .where(AuthSession.token_hash == hash_token(token), AuthSession.expires_at > now())
            )
        ).first()
        if row:
            user: User = row[0]
            limit = request.app.state.services.settings.api_rate_per_minute
            if not request.app.state.limiter.allow(f"api:{user.id}", limit):
                raise HTTPException(429, "Too many requests. Wait a minute and try again.")
            return user
    raise HTTPException(401, "Sign in to continue")


CurrentUser = Annotated[User, Depends(current_user)]


async def operator(user: CurrentUser) -> User:
    if user.role not in (Role.ADMIN, Role.OPERATOR):
        raise HTTPException(403, "Your role can view missions but not change them")
    return user


Operator = Annotated[User, Depends(operator)]


async def admin(user: CurrentUser) -> User:
    if user.role != Role.ADMIN:
        raise HTTPException(403, "Administrators only")
    return user


Admin = Annotated[User, Depends(admin)]


async def owned_mission(mission_id: str, user: CurrentUser, s: Db) -> Mission:
    m = await s.get(Mission, mission_id)
    # Same answer for missing and foreign missions, so ids cannot be probed.
    if not m or (m.owner_id != user.id and user.role != Role.ADMIN):
        raise HTTPException(404, "Mission not found")
    return m


OwnedMission = Annotated[Mission, Depends(owned_mission)]


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def audit(s: AsyncSession, request: Request, user_id: str | None, action: str, target: str | None = None, **detail):
    s.add(AuditLog(user_id=user_id, action=action, target=target, detail=detail, ip=client_ip(request)))
