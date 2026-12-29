"""Sign in with Google: OpenID Connect authorization code flow with PKCE.

The ID token arrives straight from Google's token endpoint over TLS, so OpenID Connect Core 3.1.3.7
lets the issuer, audience, expiry and nonce checks stand without a separate signature check.
"""

import base64
import hashlib
import json
import logging
import secrets
import time
from urllib.parse import parse_qs, urlencode

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from nexus.api.auth import limit, open_session
from nexus.api.deps import CurrentUser, Db, audit, current_user
from nexus.config import Settings
from nexus.models import Role, User

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth/google", tags=["auth"])

AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"  # noqa: S105
ISSUERS = {"https://accounts.google.com", "accounts.google.com"}
FLOW_COOKIE = "nexus_google"
FLOW_PATH = "/api/auth/google"
FLOW_SECONDS = 600


class SignInError(Exception):
    """`args[0]` is a code that the interface turns into a message."""


def callback_url(st: Settings) -> str:
    return f"{(st.public_url or '').rstrip('/')}/api/auth/google/callback"


def _settings(request: Request) -> Settings:
    st: Settings = request.app.state.services.settings
    if not st.google_enabled:
        raise HTTPException(404, "Google sign-in is not configured")
    return st


def _begin(request: Request, back: str, link_user: str = "") -> RedirectResponse:
    st = _settings(request)
    limit(request, "google")
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = {
        "client_id": st.google_client_id,
        "redirect_uri": callback_url(st),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    r = RedirectResponse(f"{AUTHORIZE}?{urlencode(query)}", 303)
    flow = {"state": state, "nonce": nonce, "verifier": verifier, "back": back, "link": link_user}
    r.set_cookie(
        FLOW_COOKIE,
        urlencode(flow),
        max_age=FLOW_SECONDS,
        httponly=True,
        secure=st.cookie_secure,
        samesite="lax",
        path=FLOW_PATH,
    )
    return r


@router.get("/start")
async def start(request: Request, next: str = "/app"):
    return _begin(request, next if next == "/app" or next.startswith(("/app/", "/app?")) else "/app")


@router.get("/link")
async def link(request: Request, user: CurrentUser):
    if user.email == request.app.state.services.settings.demo_email:
        raise HTTPException(403, "The shared demo account cannot be connected to Google")
    return _begin(request, "/app/settings", user.id)


async def _claims(st: Settings, code: str, verifier: str, nonce: str) -> dict:
    assert st.google_client_secret
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "code_verifier": verifier,
        "redirect_uri": callback_url(st),
        "client_id": st.google_client_id,
        "client_secret": st.google_client_secret.get_secret_value(),
    }
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.post(TOKEN, data=form)
        if r.status_code != 200:
            log.warning("google token exchange failed with status %s", r.status_code)
            raise SignInError("failed")
        body = r.json()["id_token"].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except (httpx.HTTPError, ValueError, KeyError, IndexError) as e:
        raise SignInError("failed") from e
    if (
        claims.get("iss") not in ISSUERS
        or claims.get("aud") != st.google_client_id
        or claims.get("exp", 0) < time.time()
        or not secrets.compare_digest(str(claims.get("nonce", "")), nonce)
        or not claims.get("sub")
    ):
        raise SignInError("failed")
    if claims.get("email_verified") is not True or not claims.get("email"):
        raise SignInError("unverified")
    return claims


async def _account(request: Request, s, st: Settings, claims: dict, link_user: str) -> User:
    sub, email = claims["sub"], claims["email"].strip().lower()
    known = (await s.execute(select(User).where(User.google_sub == sub))).scalar_one_or_none()
    if link_user:
        me = await current_user(request, s)
        if me.id != link_user:
            raise SignInError("failed")
        if known and known.id != me.id:
            raise SignInError("in_use")
        me.google_sub = sub
        audit(s, request, me.id, "auth.google_linked")
        return me
    if known:
        audit(s, request, known.id, "auth.google_login")
        return known
    # Email addresses of password accounts are not verified here, so joining the two by email alone would let
    # someone register a victim's address first and share the account later. The owner links it from Settings.
    if (await s.execute(select(User.id).where(User.email == email))).first():
        raise SignInError("exists")
    if not st.allow_registration:
        raise SignInError("closed")
    name = str(claims.get("name") or email.split("@")[0]).strip()[:80]
    u = User(email=email, name=name, google_sub=sub, role=Role.OPERATOR)
    s.add(u)
    await s.flush()
    audit(s, request, u.id, "auth.google_register")
    return u


@router.get("/callback")
async def callback(request: Request, s: Db, code: str = "", state: str = "", error: str = ""):
    st = _settings(request)
    flow = {k: v[0] for k, v in parse_qs(request.cookies.get(FLOW_COOKIE, "")).items()}
    link_user = flow.get("link", "")
    try:
        if not flow.get("state") or not secrets.compare_digest(flow["state"].encode(), state.encode()):
            raise SignInError("expired")
        if error or not code:
            raise SignInError("cancelled" if error == "access_denied" else "failed")
        claims = await _claims(st, code, flow["verifier"], flow["nonce"])
        user = await _account(request, s, st, claims, link_user)
        r = RedirectResponse(flow["back"], 303)
        if link_user:
            await s.commit()
        else:
            await open_session(s, request, r, user)
    except (SignInError, HTTPException) as e:
        await s.rollback()
        reason = e.args[0] if isinstance(e, SignInError) else "failed"
        r = RedirectResponse(f"{'/app/settings' if link_user else '/login'}?google={reason}", 303)
    r.delete_cookie(FLOW_COOKIE, path=FLOW_PATH)
    return r
