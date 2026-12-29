import asyncio
import io
import json
import zipfile

from sqlalchemy import select, update

from nexus.api.deps import COOKIE
from nexus.models import AuditLog, Mission, User
from tests.conftest import until
from tests.double import finish, plan, task

PW = "correct horse battery"


async def signup(c, email="u@example.com"):
    r = await c.post("/api/auth/register", json={"email": email, "name": "U", "password": PW})
    assert r.status_code == 201, r.text
    return r.json()


async def finished(c, mid):
    async def done():
        m = (await c.get(f"/api/missions/{mid}")).json()
        return m if m["status"] in ("COMPLETED", "PARTIAL", "FAILED", "CANCELLED") else None

    return await until(done)


async def test_auth_flow(client, db):
    async with client() as c:
        assert (await c.get("/api/missions")).status_code == 401
        await signup(c)
        jar = c.cookies.jar
        assert all(k.has_nonstandard_attr("HttpOnly") for k in jar if k.name == COOKIE)
        assert (await c.get("/api/auth/me")).json()["role"] == "operator"
        assert (await c.post("/api/auth/logout")).status_code == 204
        assert (await c.get("/api/auth/me")).status_code == 401
        assert (
            await c.post("/api/auth/login", json={"email": "u@example.com", "password": "wrong"})
        ).status_code == 401
        assert (await c.post("/api/auth/login", json={"email": "U@example.com", "password": PW})).status_code == 200
        assert (
            await c.post("/api/auth/register", json={"email": "u@example.com", "name": "U", "password": PW})
        ).status_code == 409
        assert (
            await c.post("/api/auth/register", json={"email": "x@example.com", "name": "U", "password": "short"})
        ).status_code == 422
    async with db.session() as s:
        assert "auth.login_failed" in (await s.execute(select(AuditLog.action))).scalars().all()
        assert PW not in (await s.execute(select(User.password_hash))).scalars().first()


async def test_login_is_rate_limited(client, app):
    app.state.services.settings.login_rate_per_minute = 3
    async with client() as c:
        codes = [
            (await c.post("/api/auth/login", json={"email": "z@example.com", "password": "x"})).status_code
            for _ in range(5)
        ]
    assert codes == [401, 401, 401, 429, 429]


async def test_cross_site_writes_are_refused(client):
    async with client() as c:
        await signup(c)
        del c.headers["X-Nexus-Client"]
        assert (await c.post("/api/auth/logout")).status_code == 403
        r = await c.options(
            "/api/missions", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"}
        )
        assert "access-control-allow-origin" not in r.headers


async def test_mission_lifecycle_over_http(client, provider):
    provider.handlers.update(plan=plan(task("T1", "strategy")), step=finish())
    async with client() as c:
        await c.post("/api/auth/demo")
        assert (await c.post("/api/missions", json={"objective": "short"})).status_code == 422
        r = await c.post("/api/missions", json={"objective": "Write a plan for a small shop"})
        assert r.status_code == 201
        mid = r.json()["id"]
        m = await finished(c, mid)
        assert m["status"] == "COMPLETED" and m["audit"]["completed"] and "checkpoint" not in m["tasks"][0]
        assert (await c.get("/api/missions?q=Test")).json()[0]["tasks_done"] == 1
        ev = (await c.get(f"/api/missions/{mid}/events")).json()
        assert ev[0]["type"] == "mission.created" and ev[-1]["type"] == "mission.completed"
        trace = (await c.get(f"/api/missions/{mid}/trace")).json()
        assert trace["model_calls"][0]["provider"] == "test-double"
        art = m["artifacts"][-1]
        assert "Verification record" in (await c.get(f"/api/missions/{mid}/artifacts/{art['id']}")).json()["content"]
        z = zipfile.ZipFile(io.BytesIO((await c.get(f"/api/missions/{mid}/export")).content))
        assert {"FINAL_REPORT.md", "trace/events.jsonl", "trace/audit.json"} <= set(z.namelist())
        for path in (
            "overview",
            "agents",
            "tools",
            "memory",
            "observatory",
            "verifications",
            "system",
            "marketplace",
            "agents/atlas/history",
            "missions/templates",
        ):
            assert (await c.get(f"/api/{path}")).status_code == 200, path
        assert (await c.get("/api/memory?q=mission strategy atlas")).json()["method"] == "vector"
        assert (await c.post(f"/api/missions/{mid}/pause")).status_code == 409
        assert (await c.delete(f"/api/missions/{mid}")).status_code == 204
        assert (await c.get(f"/api/missions/{mid}")).status_code == 404


async def test_users_cannot_see_each_other(client, provider):
    provider.handlers.update(plan=plan(task("T1", "strategy")), step=finish())
    async with client() as a, client() as b:
        await signup(a, "a1@example.com")
        await signup(b, "b1@example.com")
        mid = (await a.post("/api/missions", json={"objective": "A private objective"})).json()["id"]
        await finished(a, mid)
        for path in ("", "/events", "/trace", "/export", "/stream"):
            assert (await b.get(f"/api/missions/{mid}{path}")).status_code == 404
        assert (await b.post(f"/api/missions/{mid}/cancel")).status_code == 404
        assert (await b.get("/api/missions")).json() == [] and (await b.get("/api/memory")).json()["items"] == []
        assert (await b.get("/api/overview")).json()["events"] == []


async def test_roles(client, db):
    async with client() as c:
        u = await signup(c)
        assert (await c.get("/api/auth/users")).status_code == 403
        async with db.session() as s:
            await s.execute(update(User).where(User.id == u["id"]).values(role="viewer"))
            await s.commit()
        assert (await c.post("/api/missions", json={"objective": "Something to do"})).status_code == 403
        assert (await c.get("/api/missions")).status_code == 200
        async with db.session() as s:
            await s.execute(update(User).where(User.id == u["id"]).values(role="admin"))
            await s.commit()
        assert (await c.get("/api/auth/users")).status_code == 200 and (
            await c.get("/api/auth/audit")
        ).status_code == 200
        assert (await c.put(f"/api/auth/users/{u['id']}/role", json={"role": "viewer"})).status_code == 400


async def test_plan_editing(client, provider):
    provider.handlers.update(plan=plan(task("T1", "strategy"), task("T2", "analysis", ["T1"])), step=finish())
    async with client() as c:
        await signup(c)
        mid = (await c.post("/api/missions", json={"objective": "Plan it with me", "approve_plan": True})).json()["id"]

        async def waiting():
            m = (await c.get(f"/api/missions/{mid}")).json()
            return m if m["status"] == "AWAITING_APPROVAL" and m["approvals"] else None

        m = await until(waiting)
        t = {k: v for k, v in task("T1", "strategy").items()}
        bad = [t, {**task("T2", "analysis", ["T9"])}]
        assert (await c.put(f"/api/missions/{mid}/plan", json={"tasks": bad})).status_code == 422
        assert (
            await c.put(f"/api/missions/{mid}/plan", json={"tasks": [{**t, "agent": "veritas"}]})
        ).status_code == 422
        r = await c.put(
            f"/api/missions/{mid}/plan", json={"tasks": [{**t, "title": "Renamed task", "agent": "oracle"}]}
        )
        assert r.status_code == 200
        assert (await c.put(f"/api/missions/{mid}/context", json={"text": "Budget is small"})).status_code == 200
        await c.put(f"/api/missions/{mid}/approvals/{m['approvals'][0]['id']}", json={"approve": True})
        m = await finished(c, mid)
        assert [(x["title"], x["agent"]) for x in m["tasks"]] == [("Renamed task", "oracle")]
        assert any("Budget is small" in x["messages"][1]["content"] for x in provider.calls if x["purpose"] == "step")


async def test_custom_agent_must_pass_a_real_test(client, provider):
    provider.handlers.update(step=finish())
    body = {
        "name": "Pricing Expert",
        "role": "Sets prices for products",
        "instructions": "Give a clear price and explain why.",
        "capabilities": ["strategy"],
        "tools": ["file_read"],
    }
    async with client() as c, client() as other:
        await signup(c)
        await signup(other, "o@example.com")
        assert (await c.post("/api/marketplace", json={**body, "tools": ["rm_rf"]})).status_code == 422
        a = (await c.post("/api/marketplace", json=body)).json()
        pub = f"/api/marketplace/{a['id']}/publish"
        assert (await c.put(pub, json={"enabled": True})).status_code == 409
        m = (await c.post(f"/api/marketplace/{a['id']}/test", json={"prompt": "Price a small notebook app"})).json()
        m = await finished(c, m["id"])
        assert m["tasks"][0]["agent"] == a["id"] and m["verifications"][0]["verdict"] == "ACCEPTED"
        assert (await c.put(pub, json={"enabled": True, "shared": True})).status_code == 200
        assert a["id"] in [x["id"] for x in (await other.get("/api/agents")).json()]
        assert (await other.delete(f"/api/marketplace/{a['id']}")).status_code == 404


async def test_upload_validation(client, provider, db):
    provider.handlers.update(plan=plan(task("T1", "strategy")), step=finish())
    async with client() as c:
        u = await signup(c)
        async with db.session() as s:
            m = Mission(owner_id=u["id"], title="t", objective="o", status="PAUSED")
            s.add(m)
            await s.commit()
        url = f"/api/missions/{m.id}/files"
        assert (await c.put(url, files={"file": ("a.exe", b"x")})).status_code == 415
        assert (await c.put(url, files={"file": ("a.csv", b"\xff\xfe\x00")})).status_code == 415
        assert (await c.put(url, files={"file": ("a.csv", b"1" * 500_001)})).status_code == 413
        assert (await c.put(url, files={"file": ("../../a b.csv", b"n\n1\n")})).json()["path"].startswith("uploads/")


async def test_live_stream_replays_and_continues(app, provider, settings):
    """Uses a real server: the in-process transport buffers streaming responses."""
    import uvicorn

    provider.handlers.update(plan=plan(task("T1", "strategy")), step=finish())
    provider.delay = 0.05
    server = uvicorn.Server(uvicorn.Config(app, port=0, lifespan="off", log_level="error"))
    run = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    import httpx

    async with httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{port}", headers={"X-Nexus-Client": "t"}, trust_env=False
    ) as c:
        await signup(c)
        mid = (await c.post("/api/missions", json={"objective": "Stream this mission"})).json()["id"]

        async def read(after=None):
            got = []
            async with c.stream(
                "GET", f"/api/missions/{mid}/stream", headers={"Last-Event-ID": str(after)} if after else {}
            ) as r:
                async for line in r.aiter_lines():
                    if line.startswith("data: "):
                        got.append(json.loads(line[6:]))
                        if got[-1]["type"] == "mission.completed":
                            return got

        async with asyncio.timeout(15):
            live = await read()
            tail = await read(after=live[3]["id"])
    assert live[0]["type"] == "mission.created"
    assert [e["id"] for e in tail] == [e["id"] for e in live[4:]]
    server.should_exit = True
    await run


async def test_health_is_honest(client, provider):
    async with client() as c:
        assert (await c.get("/api/health")).json()["status"] == "ok"
        provider.down = True
        await asyncio.sleep(0)
        c._transport.app.state.services.gateway._health = None
        r = (await c.get("/api/health")).json()
        assert r["status"] == "degraded" and r["models"] is False
