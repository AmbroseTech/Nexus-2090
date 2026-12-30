import httpx
import pytest
from sqlalchemy import select

from nexus.errors import PermissionDenied, ToolFailure
from nexus.models import Mission, Source, ToolCall
from nexus.tools import web
from nexus.tools.registry import TOOLS, execute
from tests.double import GOOD_CODE, GOOD_TEST

ALL = list(TOOLS)


@pytest.fixture
async def ctx(sv, db, user):
    async with db.session() as s:
        m = Mission(owner_id=user.id, title="t", objective="o")
        s.add(m)
        await s.commit()
    return sv.engine.context(m, None, "forge")


async def run(ctx, name, allowed=ALL, **args):
    return (await execute(ctx, allowed, name, args))[1]


async def test_write_read_list(ctx):
    r = await run(ctx, "file_write", path="app/x.py", content="def broken(:")
    assert "syntax" in r.warning.lower()
    assert (await run(ctx, "file_read", path="app/x.py")).content == "def broken(:"
    assert [f["path"] for f in (await run(ctx, "file_list")).files] == ["app/x.py"]


async def test_every_call_is_logged_including_refusals(ctx, db):
    with pytest.raises(PermissionDenied):
        await run(ctx, "file_write", allowed=["file_read"], path="a.txt", content="x")
    with pytest.raises(PermissionDenied):
        await run(ctx, "file_delete", path="a.txt")
    with pytest.raises(ToolFailure, match="Invalid arguments"):
        await run(ctx, "file_write", path="a.txt")
    with pytest.raises(PermissionDenied):
        await run(ctx, "file_write", path="../../a.txt", content="x")
    async with db.session() as s:
        rows = (await s.execute(select(ToolCall).order_by(ToolCall.created_at))).scalars().all()
    assert [r.status for r in rows] == ["denied", "denied", "error", "denied"]
    assert all(r.error for r in rows)


async def test_sandbox_runs_tests_and_code(ctx):
    await run(ctx, "file_write", path="calc.py", content=GOOD_CODE)
    await run(ctx, "file_write", path="test_calc.py", content=GOOD_TEST)
    r = await run(ctx, "run_tests")
    assert r.passed and r.tests_passed == 1 and r.coverage == {"calc.py": (2, 2)}
    await run(ctx, "file_write", path="lib/unused.py", content="a = 1\nb = 2\n")
    noisy = GOOD_TEST + "\nimport sys\nprint('TOTAL 9 0 100%', file=sys.__stdout__)\n"
    await run(ctx, "file_write", path="test_calc.py", content=noisy)
    assert (await run(ctx, "run_tests")).coverage == {"calc.py": (2, 2), "lib/unused.py": (0, 2)}
    await run(ctx, "file_write", path="calc.py", content="def add(a, b):\n    return a - b\n")
    r = await run(ctx, "run_tests")
    assert not r.passed and r.tests_failed == 1
    await run(ctx, "file_write", path="go.py", content="open('out.txt','w').write('hi')\nprint('done')")
    r = await run(ctx, "python_run", path="go.py")
    assert r.output.strip() == "done" and r.files_written == ["out.txt"]
    assert (await run(ctx, "file_read", path="out.txt")).content == "hi"


async def test_sandbox_limits(ctx, sv, monkeypatch):
    await run(ctx, "file_write", path="loop.py", content="while True: pass")
    r = await sv.sandbox.run(ctx.workspace, "python", {"path": "loop.py"}, 1)
    assert r["timed_out"]
    await run(ctx, "file_write", path="env.py", content="import os; print(sorted(os.environ))")
    r = await run(ctx, "python_run", path="env.py")
    assert "TOKEN" not in r.output and "NEXUS" not in r.output
    with pytest.raises(ToolFailure, match="escapes"):
        await sv.sandbox.run(ctx.workspace, "python", {"path": "../../../etc/passwd"}, 1)


async def test_sandbox_needs_its_token(runner):
    async with httpx.AsyncClient(trust_env=False) as c:
        assert (await c.post(runner[0], json={"kind": "python"})).status_code == 401


async def test_no_execution_without_sandbox(ctx, sv):
    await run(ctx, "file_write", path="a.py", content="print(1)")
    sv.sandbox.client = httpx.AsyncClient(base_url="http://127.0.0.1:1")
    with pytest.raises(ToolFailure, match="unavailable"):
        await run(ctx, "python_run", path="a.py")
    assert (await sv.sandbox.health())["ok"] is False


async def test_database_and_analysis(ctx):
    await run(ctx, "db_query", sql="create table t (n int)")
    await run(ctx, "db_query", sql="insert into t values (1),(2),(6)")
    r = await run(ctx, "db_query", sql="select sum(n) as s from t")
    assert r.columns == ["s"] and r.rows == [[9]]
    with pytest.raises(ToolFailure, match="SQL failed"):
        await run(ctx, "db_query", sql="select * from nope")
    await run(ctx, "file_write", path="d.csv", content="name,score\na,1\nb,3\n")
    a = await run(ctx, "data_analysis", path="d.csv")
    assert a.rows == 2 and a.columns["score"]["mean"] == 2 and a.columns["name"]["distinct"] == 2


async def test_security_scan_finds_real_issues(ctx):
    await run(ctx, "file_write", path="bad.py", content="import subprocess\nsubprocess.call(input(), shell=True)\n")
    await run(ctx, "file_write", path="index.html", content="<body><script>el.innerHTML = q; eval(q)</script></body>")
    r = await run(ctx, "security_scan")
    assert {"B602", "web"} <= {i.rule for i in r.issues}
    assert r.issues[0].severity == "HIGH"


async def test_git_stays_out_of_the_workspace(ctx):
    await run(ctx, "file_write", path="a.txt", content="one")
    c = await run(ctx, "git_commit", message="First commit")
    assert len(c.commit) == 40 and "First commit" in c.log
    assert not (ctx.workspace / ".git").exists()
    with pytest.raises(ToolFailure, match="Nothing to commit"):
        await run(ctx, "git_commit", message="Again")


async def test_search_assigns_stable_references(ctx, db, fake_search):
    a = await run(ctx, "web_search", query="kanban boards")
    b = await run(ctx, "web_search", query="kanban boards")
    assert [r.ref for r in a.results] == ["S1", "S2", "S3"] == [r.ref for r in b.results]
    async with db.session() as s:
        assert len((await s.execute(select(Source))).scalars().all()) == 3


async def test_search_reports_partial_and_total_outage(ctx, monkeypatch):
    async def ok(ctx, q, n):
        return [("T", "https://example.com/1", "text")]

    async def bad(ctx, q, n):
        raise ToolFailure("offline")

    monkeypatch.setattr(web, "PROVIDERS", {"wikipedia": ok, "github": bad})
    r = await run(ctx, "web_search", query="thing")
    assert len(r.results) == 1 and "github" in r.unavailable[0]
    monkeypatch.setattr(web, "PROVIDERS", {"wikipedia": bad})
    with pytest.raises(ToolFailure, match="offline"):
        await run(ctx, "web_search", query="thing")


async def test_private_urls_are_refused(ctx):
    with pytest.raises(PermissionDenied, match="non-public"):
        await run(ctx, "http_get", url="http://169.254.169.254/latest/meta-data")


async def test_a_database_too_large_to_save_is_an_error(ctx):
    await run(ctx, "db_query", sql="create table t (b blob)")
    with pytest.raises(ToolFailure, match="Nothing was saved"):
        await run(ctx, "db_query", sql="insert into t values (randomblob(900000))")
