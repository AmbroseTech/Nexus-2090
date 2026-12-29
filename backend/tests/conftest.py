import asyncio
import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import text

from nexus.config import Settings
from nexus.db import Database
from nexus.llm.gateway import Gateway
from nexus.main import build_services, create_app
from nexus.models import Base, Mission, User
from nexus.tools import web
from tests.double import ScriptedProvider

DB_URL = os.environ.get("NEXUS_TEST_DATABASE_URL", "postgresql+asyncpg://nexus:nexus@localhost:5432/nexus_test")
RUNNER = Path(__file__).parents[2] / "sandbox" / "runner.py"


@pytest.fixture(scope="session")
def runner():
    """The real sandbox runner as a local process. Container hardening is tested in the Compose job."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    token = secrets.token_hex(8)
    p = subprocess.Popen(
        [sys.executable, str(RUNNER)],
        env={**os.environ, "SANDBOX_TOKEN": token, "SANDBOX_PORT": str(port), "SANDBOX_HOST": "127.0.0.1"},
    )
    for _ in range(100):
        try:
            httpx.get(f"http://127.0.0.1:{port}/", trust_env=False)
            break
        except httpx.HTTPError:
            time.sleep(0.05)
    yield f"http://127.0.0.1:{port}", token
    p.kill()


@pytest.fixture
def settings(tmp_path, runner):
    return Settings(
        _env_file=None,
        env="test",
        database_url=DB_URL,
        data_dir=tmp_path,
        sandbox_url=runner[0],
        sandbox_token=SecretStr(runner[1]),
        backoff_base_s=0.01,
        backoff_max_s=0.05,
        model_concurrency=8,
        demo_enabled=True,
        login_rate_per_minute=1000,
        openai_compatible_url=None,
    )


@pytest.fixture
async def db(settings):
    d = Database(settings.database_url)
    async with d.engine.begin() as c:
        await c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await c.run_sync(Base.metadata.drop_all)
        await c.run_sync(Base.metadata.create_all)
    yield d
    await d.close()


@pytest.fixture
def provider():
    return ScriptedProvider()


@pytest.fixture
async def sv(settings, db, provider):
    s = build_services(settings, db=db, gateway=Gateway(settings, db, {"test-double": provider}))
    yield s
    await s.engine.stop()


@pytest.fixture
async def user(db):
    async with db.session() as s:
        u = User(email="a@example.com", name="A", password_hash="x")
        s.add(u)
        await s.commit()
    return u


@pytest.fixture
def start(sv, db, user):
    async def _start(objective="Investigate the subject and report on it", wait=True, **options):
        async with db.session() as s:
            m = Mission(owner_id=user.id, title="t", objective=objective, options=options)
            s.add(m)
            await s.commit()
        sv.engine.launch(m.id)
        if wait:
            await settle(sv, m.id)
        return m.id

    return _start


async def settle(sv, mission_id, timeout=30):
    async with asyncio.timeout(timeout):
        while mission_id in sv.engine.runners:
            await asyncio.sleep(0.01)
    return await sv.engine.mission(mission_id)


async def until(fn, timeout=15):
    async with asyncio.timeout(timeout):
        while True:
            r = await fn()
            if r:
                return r
            await asyncio.sleep(0.01)


@pytest.fixture
def fake_search(monkeypatch):
    async def search(ctx, q, n):
        return [
            (
                f"Doc {i} on {q}",
                f"https://example.com/{q.replace(' ', '-')}/{i}",
                f"Teams of {i + 10} people report that {q} saves them time every week.",
            )
            for i in range(3)
        ]

    monkeypatch.setattr(web, "PROVIDERS", {"wikipedia": search})


@pytest.fixture
async def app(settings, db, sv):
    a = create_app(settings, db=db, gateway=sv.gateway)
    async with a.router.lifespan_context(a):
        yield a


@pytest.fixture
def client(app):
    def make():
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test", headers={"X-Nexus-Client": "test"}
        )

    return make
