import asyncio

from sqlalchemy import update

from nexus.api.missions import sse
from nexus.models import Role, Task, User, uid
from nexus.security import workspace_file
from tests.double import finish, plan, task
from tests.test_api import signup
from tests.test_engine import rows


def test_deliverables_outside_the_workspace_do_not_count(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (tmp_path / "secret").write_text("x")
    (ws / "a.md").write_text("x")
    (ws / "link").symlink_to(tmp_path / "secret")
    assert workspace_file(ws, "a.md")
    for bad in ("../secret", str(tmp_path / "secret"), "link", "missing", ""):
        assert workspace_file(ws, bad) is None


async def test_demo_button_never_opens_an_admin_session(client, db, app):
    async with db.session() as s:
        email = app.state.services.settings.demo_email
        await s.execute(update(User).where(User.email == email).values(role=Role.ADMIN))
        await s.commit()
    async with client() as c:
        assert (await c.post("/api/auth/demo")).status_code == 403


async def test_stream_ends_when_an_admin_is_demoted(client, app, db):
    class Connected:
        async def is_disconnected(self):
            return False

    async with client() as c:
        me = await signup(c)
        token = c.cookies["nexus_session"]
        await c.get("/api/auth/me")

    async def role(r):
        async with db.session() as s:
            await s.execute(update(User).where(User.id == me["id"]).values(role=r))
            await s.commit()

    await role(Role.ADMIN)
    sv = app.state.services
    body = sse(sv, token, uid(), "someone-else", 0, Connected()).body_iterator
    assert "retry" in await anext(body)
    waiting = asyncio.create_task(anext(body))
    await asyncio.sleep(0.2)
    assert not waiting.done()
    waiting.cancel()
    await role(Role.OPERATOR)
    body = sse(sv, token, uid(), "someone-else", 0, Connected()).body_iterator
    await anext(body)
    assert "signed_out" in await anext(body)


async def test_parallel_replacements_get_different_keys(db, provider, start, sv):
    def step(m):
        return finish("short") if "doomed" in m[1]["content"].split("YOUR TASK")[1] else finish()

    provider.handlers.update(
        plan=plan(
            task("T1", "strategy", description="This one is doomed to fail"),
            task("T2", "strategy", description="This one is doomed as well"),
            task("T3", "analysis", ["T1", "T2"]),
        ),
        step=step,
        replan={
            "reason": "r",
            "decision": "replace",
            "title": "Simpler version",
            "description": "A simpler way to do it",
            "acceptance_criteria": ["Works"],
        },
    )
    all_tasks = await rows(db, Task, await start())
    keys = [t.key for t in all_tasks]
    assert len(keys) == len(set(keys))
    new = {t.key for t in all_tasks if t.replaces}
    assert len(new) == 2 and new == set(next(t for t in all_tasks if t.key == "T3").depends_on)
