import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import BaseModel, ValidationError

from nexus.errors import ApprovalRequired, NexusError, PermissionDenied, ToolFailure, ToolTimeout
from nexus.models import ToolCall
from nexus.security import redact
from nexus.tools import web
from nexus.tools import workspace as ws
from nexus.tools.base import Tool, ToolContext

TOOLS: dict[str, Tool] = {
    t.name: t
    for t in [
        Tool(
            "web_search",
            "Search the public web. Returns sources with refs like S1 to cite.",
            web.SearchIn,
            web.SearchOut,
            "net.read",
            web.web_search,
            40,
            external=True,
        ),
        Tool(
            "http_get",
            "Read one public web page. Returns a citable source.",
            web.FetchIn,
            web.FetchOut,
            "net.read",
            web.http_get,
            30,
            external=True,
        ),
        Tool(
            "http_post",
            "Send JSON to an external service.",
            web.PostIn,
            web.PostOut,
            "net.write",
            web.http_post,
            30,
            needs_approval=True,
            external=True,
        ),
        Tool(
            "file_write",
            "Create or overwrite a file in the mission workspace.",
            ws.WriteIn,
            ws.WriteOut,
            "fs.write",
            ws.file_write,
            10,
        ),
        Tool("file_read", "Read a workspace file.", ws.PathIn, ws.ReadOut, "fs.read", ws.file_read, 10),
        Tool("file_list", "List workspace files.", ws.NoIn, ws.ListOut, "fs.read", ws.file_list, 10),
        Tool(
            "file_delete",
            "Delete a workspace file.",
            ws.PathIn,
            ws.DeleteOut,
            "fs.delete",
            ws.file_delete,
            10,
            needs_approval=True,
        ),
        Tool(
            "python_run",
            "Run a workspace Python file in the sandbox (no network).",
            ws.RunIn,
            ws.RunOut,
            "code.execute",
            ws.python_run,
            60,
        ),
        Tool(
            "run_tests", "Run all pytest tests in the sandbox.", ws.NoIn, ws.TestOut, "code.execute", ws.run_tests, 90
        ),
        Tool(
            "db_query",
            "Run one SQL statement on the mission's own SQLite database.",
            ws.QueryIn,
            ws.QueryOut,
            "code.execute",
            ws.db_query,
            40,
        ),
        Tool(
            "data_analysis",
            "Compute statistics for a CSV or JSON file.",
            ws.AnalyseIn,
            ws.AnalyseOut,
            "fs.read",
            ws.data_analysis,
            20,
        ),
        Tool(
            "report_build",
            "Write a structured Markdown report from sections.",
            ws.ReportIn,
            ws.WriteOut,
            "fs.write",
            ws.report_build,
            10,
        ),
        Tool(
            "security_scan",
            "Scan workspace code with Bandit and web rules.",
            ws.NoIn,
            ws.ScanOut,
            "code.execute",
            ws.security_scan,
            90,
        ),
        Tool(
            "git_commit",
            "Commit the workspace to the mission repository.",
            ws.CommitIn,
            ws.CommitOut,
            "fs.write",
            ws.git_commit,
            20,
        ),
        Tool("git_log", "Show the mission repository history.", ws.NoIn, ws.LogOut, "fs.read", ws.git_log, 20),
        Tool(
            "memory_search",
            "Recall lessons and knowledge from earlier missions.",
            ws.RecallIn,
            ws.RecallOut,
            "memory.read",
            ws.memory_search,
            20,
        ),
    ]
}

Gate = Callable[[Tool, dict[str, Any]], Awaitable[None]]


async def execute(
    ctx: ToolContext,
    allowed: list[str],
    name: str,
    args: dict[str, Any],
    *,
    gate: Gate | None = None,
    before: Callable[[Tool], Awaitable[None]] | None = None,
) -> tuple[ToolCall, BaseModel]:
    """Validate, authorise, run and record one tool call. Every attempt is stored, including refusals."""
    t0 = time.monotonic()
    status, error = "error", None
    out: BaseModel | None = None
    record = True
    call = ToolCall(
        mission_id=ctx.mission_id,
        task_id=ctx.task_id,
        agent=ctx.agent,
        tool=name[:40],
        args=redact(args),
        status=status,
    )
    try:
        tool = TOOLS.get(name)
        if tool is None:
            raise ToolFailure(f"Unknown tool '{name}'")
        if name not in allowed:
            status = "denied"
            raise PermissionDenied(f"{ctx.agent} is not permitted to use {name}")
        try:
            parsed = tool.input.model_validate(args)
        except ValidationError as e:
            raise ToolFailure(
                "Invalid arguments: " + "; ".join(f"{'.'.join(map(str, i['loc']))}: {i['msg']}" for i in e.errors()[:4])
            ) from e
        if tool.needs_approval:
            if gate is None:
                status = "denied"
                raise PermissionDenied(f"{name} needs human approval, which is not available here")
            await gate(tool, args)
        ctx.workspace.mkdir(parents=True, exist_ok=True)
        try:
            async with asyncio.timeout(tool.timeout_s):
                if before:
                    await before(tool)
                out = await tool.handler(ctx, parsed)
        except TimeoutError as e:
            raise ToolTimeout(f"{name} exceeded {tool.timeout_s:.0f}s") from e
        status = "ok"
        return call, out
    except ApprovalRequired:
        record = False
        raise
    except PermissionDenied as e:
        status, error = "denied", str(e)
        raise
    except NexusError as e:
        error = str(e)
        raise
    except Exception as e:
        error = f"{type(e).__name__}: {e}"[:500]
        raise ToolFailure(error) from e
    finally:
        if record:
            call.status, call.error = status, error
            call.output = redact(_clip(out.model_dump(mode="json"))) if out else {}
            call.duration_ms = int((time.monotonic() - t0) * 1000)
            async with ctx.db.session() as s:
                s.add(call)
                await s.commit()


def _clip(v: Any, n: int = 6000) -> Any:
    if isinstance(v, str):
        v = v.replace("\x00", "")
        return v if len(v) <= n else v[:n] + f"... [{len(v) - n} more characters]"
    if isinstance(v, dict):
        return {k: _clip(x, n) for k, x in v.items()}
    if isinstance(v, list):
        return [_clip(x, n) for x in v[:200]]
    return v
