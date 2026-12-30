import asyncio
import csv
import hashlib
import io
import json
import re
import statistics
from collections import Counter
from pathlib import Path
from typing import Any, Literal

from pydantic import Field
from sqlalchemy import func, select

from nexus.errors import ToolFailure
from nexus.models import Artifact
from nexus.security import safe_path
from nexus.tools.base import In, Out, ToolContext

KINDS = {
    ".md": "document",
    ".html": "prototype",
    ".py": "code",
    ".js": "code",
    ".ts": "code",
    ".css": "code",
    ".json": "data",
    ".csv": "data",
    ".sql": "code",
}
MAX_FILE = 200_000


async def record_artifact(ctx: ToolContext, rel: str, content: str) -> None:
    async with ctx.db.session() as s:
        n = (
            await s.execute(
                select(func.max(Artifact.version)).where(Artifact.mission_id == ctx.mission_id, Artifact.path == rel)
            )
        ).scalar()
        s.add(
            Artifact(
                mission_id=ctx.mission_id,
                task_id=ctx.task_id,
                path=rel,
                kind=KINDS.get(Path(rel).suffix, "file"),
                content=content.replace("\x00", ""),
                sha256=hashlib.sha256(content.encode()).hexdigest(),
                version=(n or 0) + 1,
            )
        )
        await s.commit()


class WriteIn(In):
    path: str = Field(max_length=200, description="Relative path such as app/scoring.py")
    content: str = Field(max_length=MAX_FILE)


class WriteOut(Out):
    path: str
    bytes: int
    warning: str | None = None


async def file_write(ctx: ToolContext, a: WriteIn) -> WriteOut:
    p = safe_path(ctx.workspace, a.path)
    if p.is_dir():
        raise ToolFailure(f"{a.path} is a directory")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(a.content)
    rel = p.relative_to(ctx.workspace.resolve()).as_posix()
    await record_artifact(ctx, rel, a.content)
    warning = None
    if p.suffix == ".py":
        try:
            compile(a.content, rel, "exec", dont_inherit=True)
        except (SyntaxError, ValueError) as e:
            warning = f"Python syntax error: {e}"
    return WriteOut(path=rel, bytes=len(a.content.encode()), warning=warning)


class PathIn(In):
    path: str = Field(max_length=200)


class ReadOut(Out):
    path: str
    content: str
    truncated: bool


async def file_read(ctx: ToolContext, a: PathIn) -> ReadOut:
    p = safe_path(ctx.workspace, a.path)
    if not p.is_file():
        raise ToolFailure(f"No such file: {a.path}")
    text = p.read_text("utf-8", "replace")
    return ReadOut(path=a.path, content=text[:8000], truncated=len(text) > 8000)


class NoIn(In):
    pass


class ListOut(Out):
    files: list[dict[str, Any]]


def workspace_files(root: Path) -> list[str]:
    if not root.exists():
        return []
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and not p.is_symlink())


async def file_list(ctx: ToolContext, a: NoIn) -> ListOut:
    return ListOut(
        files=[{"path": f, "bytes": (ctx.workspace / f).stat().st_size} for f in workspace_files(ctx.workspace)[:200]]
    )


class DeleteOut(Out):
    deleted: str


async def file_delete(ctx: ToolContext, a: PathIn) -> DeleteOut:
    p = safe_path(ctx.workspace, a.path)
    if not p.is_file():
        raise ToolFailure(f"No such file: {a.path}")
    p.unlink()
    return DeleteOut(deleted=a.path)


class RunIn(In):
    path: str = Field(max_length=200, description="Python file in the workspace")


class RunOut(Out):
    exit_code: int
    timed_out: bool
    output: str
    files_written: list[str] = []
    duration_ms: int


async def _sync(ctx: ToolContext, res: dict) -> None:
    for rel in res["files_written"]:
        f = ctx.workspace / rel
        try:
            await record_artifact(ctx, rel, f.read_text())
        except UnicodeDecodeError:
            continue


async def python_run(ctx: ToolContext, a: RunIn) -> RunOut:
    if not safe_path(ctx.workspace, a.path).is_file():
        raise ToolFailure(f"No such file: {a.path}")
    r = await ctx.services.sandbox.run(ctx.workspace, "python", {"path": a.path}, 45)
    await _sync(ctx, r)
    return RunOut(**{**r, "output": r["output"][-4000:]})


class TestOut(Out):
    passed: bool
    tests_passed: int
    tests_failed: int
    coverage: dict[str, tuple[int, int]] = Field(default={}, description="Lines run and total lines, per non-test file")
    exit_code: int
    output: str


def parse_coverage(raw: bytes) -> dict[str, tuple[int, int]]:
    try:
        files = json.loads(raw)["files"].items()
        return {f: (int(d["summary"]["covered_lines"]), int(d["summary"]["num_statements"])) for f, d in files}
    except (ValueError, KeyError, TypeError, AttributeError):
        return {}


def parse_pytest(res: dict) -> TestOut:
    out = res["output"]
    last = [ln for ln in out.splitlines() if re.search(r"\d+ (passed|failed|error)", ln)]
    line = last[-1] if last else ""

    def count(w: str) -> int:
        m = re.search(rf"(\d+) {w}", line)
        return int(m.group(1)) if m else 0

    ok, bad = count("passed"), count("failed") + count("errors?")
    return TestOut(
        passed=res["exit_code"] == 0 and ok > 0,
        tests_passed=ok,
        tests_failed=bad,
        coverage=parse_coverage(res["coverage"]),
        exit_code=res["exit_code"],
        output=out[-3500:],
    )


async def run_tests(ctx: ToolContext, a: NoIn) -> TestOut:
    if not any(Path(f).name.startswith("test_") for f in workspace_files(ctx.workspace)):
        raise ToolFailure("No test files. Write test_*.py files with pytest functions first.")
    return parse_pytest(await ctx.services.sandbox.run(ctx.workspace, "pytest", {}, 60, sync_back=False))


class QueryIn(In):
    sql: str = Field(max_length=4000, description="One SQLite statement")
    database: str = Field(default="mission.db", max_length=100)


class QueryOut(Out):
    columns: list[str]
    rows: list[list[Any]]
    rowcount: int


async def db_query(ctx: ToolContext, a: QueryIn) -> QueryOut:
    safe_path(ctx.workspace, a.database)
    ctx.workspace.mkdir(parents=True, exist_ok=True)
    r = await ctx.services.sandbox.run(ctx.workspace, "sqlite", {"path": a.database, "sql": a.sql}, 20)
    if r["exit_code"] != 0:
        raise ToolFailure("SQL failed: " + (r["output"].strip().splitlines() or ["unknown error"])[-1])
    return QueryOut(**json.loads(r["output"]))


class AnalyseIn(In):
    path: str = Field(max_length=200, description="CSV or JSON (list of objects) file in the workspace")


class AnalyseOut(Out):
    rows: int
    columns: dict[str, dict[str, Any]]


async def data_analysis(ctx: ToolContext, a: AnalyseIn) -> AnalyseOut:
    p = safe_path(ctx.workspace, a.path)
    if not p.is_file():
        raise ToolFailure(f"No such file: {a.path}")
    raw = p.read_text()
    try:
        rows = list(csv.DictReader(io.StringIO(raw))) if p.suffix == ".csv" else json.loads(raw)
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise ValueError("expected a list of objects")
    except ValueError as e:
        raise ToolFailure(f"Could not parse {a.path}: {e}") from e
    cols: dict[str, dict[str, Any]] = {}
    for c in dict.fromkeys(k for r in rows for k in r if k):
        vals = [r.get(c) for r in rows if r.get(c) not in (None, "")]
        try:
            nums = [float(v) for v in vals]
        except (TypeError, ValueError):
            nums = []
        if nums:
            cols[c] = {
                "type": "number",
                "count": len(nums),
                "min": min(nums),
                "max": max(nums),
                "mean": round(statistics.fmean(nums), 4),
                "median": statistics.median(nums),
                "stdev": round(statistics.stdev(nums), 4) if len(nums) > 1 else 0,
            }
        else:
            cols[c] = {
                "type": "text",
                "count": len(vals),
                "distinct": len({str(v) for v in vals}),
                "top": Counter(map(str, vals)).most_common(5),
            }
    return AnalyseOut(rows=len(rows), columns=cols)


class Section(In):
    heading: str = Field(max_length=120)
    body: str = Field(max_length=12_000)


class ReportIn(In):
    path: str = Field(max_length=200, pattern=r"\.md$")
    title: str = Field(max_length=160)
    sections: list[Section] = Field(min_length=1, max_length=14)


async def report_build(ctx: ToolContext, a: ReportIn) -> WriteOut:
    md = f"# {a.title}\n\n" + "\n\n".join(f"## {s.heading}\n\n{s.body.strip()}" for s in a.sections) + "\n"
    return await file_write(ctx, WriteIn(path=a.path, content=md))


# -- security scanning -------------------------------------------------------------------------

WEB_RULES: list[tuple[str, str, str]] = [
    (r"\beval\s*\(", "HIGH", "eval() executes arbitrary code"),
    (r"new Function\s*\(", "HIGH", "Function constructor executes arbitrary code"),
    (r"\.innerHTML\s*\+?=(?!\s*(''|\"\"|``))", "MEDIUM", "innerHTML assignment can allow script injection"),
    (r"document\.write\s*\(", "MEDIUM", "document.write can allow script injection"),
    (r"<script[^>]+src=[\"']http://", "HIGH", "Script loaded over plain HTTP"),
    (r"(?i)(api[_-]?key|secret|password)\s*[:=]\s*[\"'][^\"']{8,}[\"']", "HIGH", "Possible hardcoded credential"),
]


class Issue(Out):
    path: str
    line: int
    severity: Literal["LOW", "MEDIUM", "HIGH"]
    rule: str
    detail: str


class ScanOut(Out):
    files_scanned: int
    issues: list[Issue]
    scanner: str


async def security_scan(ctx: ToolContext, a: NoIn) -> ScanOut:
    files = [f for f in workspace_files(ctx.workspace) if Path(f).suffix in (".py", ".js", ".ts", ".html")]
    if not files:
        raise ToolFailure("There is no source code in the workspace to scan")
    issues: list[Issue] = []
    for f in files:
        if f.endswith(".py"):
            continue
        for i, line in enumerate((ctx.workspace / f).read_text("utf-8", "replace").splitlines(), 1):
            for rx, sev, why in WEB_RULES:
                if re.search(rx, line):
                    issues.append(Issue(path=f, line=i, severity=sev, rule="web", detail=why))  # type: ignore[arg-type]
    scanner = "web-rules"
    if any(f.endswith(".py") for f in files):
        r = await ctx.services.sandbox.run(ctx.workspace, "bandit", {}, 60, sync_back=False)
        try:
            found = json.loads(r["output"][r["output"].index("{") :])["results"]
        except (ValueError, KeyError) as e:
            raise ToolFailure("Bandit did not return a readable report") from e
        for x in found:
            path = x["filename"].removeprefix("./")
            if x["test_id"] == "B101" and Path(path).name.startswith("test_"):
                continue
            sev = x["issue_severity"] if x["issue_severity"] in ("LOW", "MEDIUM", "HIGH") else "LOW"
            issues.append(
                Issue(path=path, line=x["line_number"], severity=sev, rule=x["test_id"], detail=x["issue_text"])
            )
        scanner = "bandit + web-rules"
    order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    issues.sort(key=lambda i: order[i.severity])
    return ScanOut(files_scanned=len(files), issues=issues[:60], scanner=scanner)


# -- git ---------------------------------------------------------------------------------------


async def _git(ctx: ToolContext, *args: str) -> str:
    """The git directory is outside the workspace, so agent-written files can never become hooks or config."""
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "GIT_DIR": str(ctx.git_dir.resolve()),
        "GIT_WORK_TREE": str(ctx.workspace.resolve()),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
        "HOME": "/nonexistent",
    }
    p = await asyncio.create_subprocess_exec(
        "git",
        "-c",
        "core.hooksPath=/dev/null",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "user.name=NEXUS Forge",
        "-c",
        "user.email=forge@nexus.invalid",
        *args,
        env=env,
        cwd=ctx.workspace,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    out, _ = await p.communicate()
    if p.returncode:
        raise ToolFailure(f"git {args[0]} failed: {out.decode()[-400:]}")
    return out.decode()


class CommitIn(In):
    message: str = Field(min_length=3, max_length=200)


class CommitOut(Out):
    commit: str
    log: str


async def git_commit(ctx: ToolContext, a: CommitIn) -> CommitOut:
    ctx.workspace.mkdir(parents=True, exist_ok=True)
    if not ctx.git_dir.exists():
        ctx.git_dir.parent.mkdir(parents=True, exist_ok=True)
        await _git(ctx, "init", "-q", "-b", "main")
    await _git(ctx, "add", "-A")
    if not (await _git(ctx, "status", "--porcelain")).strip():
        raise ToolFailure("Nothing to commit")
    await _git(ctx, "commit", "-q", "-m", a.message)
    return CommitOut(
        commit=(await _git(ctx, "rev-parse", "HEAD")).strip(), log=await _git(ctx, "log", "--oneline", "-10")
    )


class LogOut(Out):
    log: str


async def git_log(ctx: ToolContext, a: NoIn) -> LogOut:
    if not ctx.git_dir.exists():
        return LogOut(log="No commits yet")
    return LogOut(log=await _git(ctx, "log", "--stat", "--oneline", "-10"))


# -- memory ------------------------------------------------------------------------------------


class RecallIn(In):
    query: str = Field(min_length=2, max_length=300)


class RecallOut(Out):
    memories: list[dict[str, Any]]
    method: str


async def memory_search(ctx: ToolContext, a: RecallIn) -> RecallOut:
    rows, method = await ctx.services.memory.recall(ctx.owner_id, a.query, agent=ctx.agent, limit=5)
    return RecallOut(memories=rows, method=method)
