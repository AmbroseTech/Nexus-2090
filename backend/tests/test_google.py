import base64
import hashlib
import json
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from nexus.api import google
from nexus.api.deps import COOKIE
from nexus.models import User
from tests.test_api import PW, signup


class Idp:
    """Google's token endpoint. `claims` overrides parts of the ID token it returns."""

    def __init__(self):
        self.claims, self.form, self.nonce = {}, {}, ""

    def reply(self, request: httpx.Request):
        assert str(request.url) == google.TOKEN
        self.form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        c = {
            "iss": "https://accounts.google.com",
            "aud": "cid",
            "exp": time.time() + 60,
            "nonce": self.nonce,
            "sub": "g-1",
            "email": "Ada@Example.com",
            "email_verified": True,
            "name": "Ada",
        } | self.claims
        body = base64.urlsafe_b64encode(json.dumps(c).encode()).rstrip(b"=").decode()
        return httpx.Response(200, json={"id_token": f"h.{body}.s"})


@pytest.fixture
def idp(app, monkeypatch):
    st = app.state.services.settings
    st.public_url, st.google_client_id, st.google_client_secret = "http://test", "cid", SecretStr("shh")
    st.login_rate_per_minute = 1000
    p, real = Idp(), httpx.AsyncClient
    monkeypatch.setattr(
        google.httpx, "AsyncClient", lambda **k: real(**({"transport": httpx.MockTransport(p.reply)} | k))
    )
    return p


async def sign_in(c, idp, path="start", state=None):
    r = await c.get(f"/api/auth/google/{path}")
    q = {k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()}
    idp.nonce = q["nonce"]
    r = await c.get("/api/auth/google/callback", params={"code": "abc", "state": state or q["state"]})
    return q, r.headers["location"]


async def test_creates_an_account_once_and_signs_in(client, db, idp):
    async with client() as c:
        q, to = await sign_in(c, idp)
        assert to == "/app"
        assert q["redirect_uri"] == "http://test/api/auth/google/callback" and q["code_challenge_method"] == "S256"
        digest = hashlib.sha256(idp.form["code_verifier"].encode()).digest()
        assert base64.urlsafe_b64encode(digest).rstrip(b"=").decode() == q["code_challenge"]
        me = (await c.get("/api/auth/me")).json()
        assert (me["email"], me["role"], me["google"]) == ("ada@example.com", "operator", True)
    async with client() as c:
        await sign_in(c, idp)
        assert (await c.get("/api/auth/me")).json()["id"] == me["id"]
        r = await c.post("/api/auth/login", json={"email": "ada@example.com", "password": ""})
        assert r.status_code == 401
    async with db.session() as s:
        assert len((await s.execute(select(User).where(User.google_sub == "g-1"))).scalars().all()) == 1


@pytest.mark.parametrize(
    "claims, reason",
    [
        ({"aud": "other"}, "failed"),
        ({"iss": "https://evil.example"}, "failed"),
        ({"exp": 1}, "failed"),
        ({"nonce": "replayed"}, "failed"),
        ({"email_verified": False}, "unverified"),
    ],
)
async def test_rejects_bad_tokens(client, idp, claims, reason):
    idp.claims = claims
    async with client() as c:
        assert (await sign_in(c, idp))[1] == f"/login?google={reason}"
        assert COOKIE not in c.cookies


async def test_rejects_a_forged_state_and_foreign_redirects(client, idp):
    async with client() as c:
        assert (await sign_in(c, idp, state="forged"))[1] == "/login?google=expired"
        assert not idp.form
        for bad in ("https://evil.example", "//evil.example", "/apple", "/app\\@evil"):
            assert (await sign_in(c, idp, f"start?next={bad}"))[1] == "/app"
        assert (await sign_in(c, idp, "start?next=/app/tools"))[1] == "/app/tools"


async def test_password_accounts_are_linked_only_by_their_owner(client, idp):
    async with client() as c:
        me = await signup(c, "ada@example.com")
        async with client() as other:
            assert (await sign_in(other, idp))[1] == "/login?google=exists"
        assert (await sign_in(c, idp, "link"))[1] == "/app/settings"
        async with client() as other:
            await sign_in(other, idp)
            assert (await other.get("/api/auth/me")).json()["id"] == me["id"]
        r = await c.post("/api/auth/login", json={"email": "ada@example.com", "password": PW})
        assert r.status_code == 200
    async with client() as c:
        await signup(c, "bob@example.com")
        assert (await sign_in(c, idp, "link"))[1] == "/app/settings?google=in_use"


async def test_limits(client, app, idp):
    st = app.state.services.settings
    st.allow_registration = False
    async with client() as c:
        assert (await sign_in(c, idp))[1] == "/login?google=closed"
        await c.post("/api/auth/demo")
        assert (await c.get("/api/auth/google/link")).status_code == 403
        st.google_client_id = None
        assert (await c.get("/api/auth/google/start")).status_code == 404
        assert (await c.get("/api/auth/options")).json()["google"] is False
