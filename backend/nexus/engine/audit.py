from typing import Any

from sqlalchemy import select

from nexus.db import Database
from nexus.models import Event, Mission, ModelCall, Source, Task, ToolCall, Verification


async def build_audit(db: Database, m: Mission) -> dict[str, Any]:
    """The mission's own quality report, computed from stored records and never written by a model."""
    async with db.session() as s:

        async def rows(model, order):
            return list((await s.execute(select(model).where(model.mission_id == m.id).order_by(order))).scalars())

        tasks: list[Task] = await rows(Task, Task.created_at)
        checks: list[Verification] = await rows(Verification, Verification.created_at)
        tools: list[ToolCall] = await rows(ToolCall, ToolCall.created_at)
        models: list[ModelCall] = await rows(ModelCall, ModelCall.created_at)
        sources: list[Source] = await rows(Source, Source.created_at)
        events: list[Event] = await rows(Event, Event.id)
    latest = {v.task_id: v for v in checks}
    ref = lambda t: {"key": t.key, "title": t.title, "agent": t.agent}  # noqa: E731
    claims, seen = [], set()
    for t in tasks:
        v = latest.get(t.id)
        for c in v.checks if v else []:
            if c["name"] == "claim_supported" and c["detail"] not in seen:
                seen.add(c["detail"])
                claims.append(
                    {
                        "claim": c["detail"],
                        "status": c["status"],
                        "quote": c.get("quote", ""),
                        "sources": c.get("sources", []),
                        "task": t.key,
                    }
                )
    return {
        "requested": m.objective,
        "objectives": m.plan.get("objectives", []),
        "completed": [
            ref(t) | {"score": latest[t.id].score if t.id in latest else None} for t in tasks if t.status == "COMPLETED"
        ],
        "failed": [ref(t) | {"error": t.error, "gap_accepted": t.gap_accepted} for t in tasks if t.dead_letter],
        "retried": [ref(t) | {"attempts": t.attempts} for t in tasks if t.attempts > 1],
        "incomplete": [
            ref(t) | {"status": t.status}
            for t in tasks
            if t.status not in ("COMPLETED", "CANCELLED") and not t.dead_letter
        ],
        "verified": [
            {
                "task": t.key,
                "verdict": latest[t.id].verdict,
                "passed": sum(c["status"] == "pass" for c in latest[t.id].checks),
                "total": len(latest[t.id].checks),
            }
            for t in tasks
            if t.id in latest
        ],
        "claims": claims,
        "limitations": [{"task": t.key, "text": x} for t in tasks for x in t.output.get("limitations", [])],
        "sources": [{"ref": x.ref, "title": x.title, "url": x.url, "provider": x.provider} for x in sources],
        "models": sorted({f"{c.provider}/{c.model}" for c in models if c.ok}),
        "totals": {
            "tokens": sum((c.prompt_tokens or 0) + (c.completion_tokens or 0) for c in models),
            "model_calls": len(models),
            "model_errors": sum(not c.ok for c in models),
            "tool_calls": len(tools),
            "tool_errors": sum(c.status != "ok" for c in tools),
            "recoveries": sum(e.type in ("recovery.decided", "tool.retry") for e in events),
            "faults_injected": sum(e.type == "fault.injected" for e in events),
            "rejections": sum(v.verdict == "REJECTED" for v in checks),
            "events": len(events),
        },
    }


def final_report(m: Mission, tasks: list[Task], audit: dict[str, Any], status: str) -> str:
    main = [t for t in tasks if t.status == "COMPLETED" and t.capability == "synthesis"]
    done = [t for t in tasks if t.status == "COMPLETED"]
    body = (
        main[-1].output.get("report", "")
        if main
        else "\n\n".join(f"## {t.title}\n\n{t.output.get('report', '')}" for t in done)
        or "No task produced a verified result."
    )
    line = lambda x: f"- {x}"  # noqa: E731
    tot = audit["totals"]
    parts = [
        f"# {m.title}",
        f"**Mission status: {status}**",
        body,
        "---",
        "# Verification record",
        "This part is computed from stored execution records, not written by a model.",
        "## Requested",
        audit["requested"],
        "## Completed and verified",
        "\n".join(line(f"{t['key']} {t['title']} ({t['agent']})") for t in audit["completed"]) or "None",
        "## Failed",
        "\n".join(line(f"{t['key']} {t['title']}: {(t['error'] or '')[:300]}") for t in audit["failed"]) or "None",
        "## Retried",
        "\n".join(line(f"{t['key']} {t['title']}: {t['attempts']} attempts") for t in audit["retried"]) or "None",
        "## Not finished",
        "\n".join(line(f"{t['key']} {t['title']}: {t['status']}") for t in audit["incomplete"]) or "None",
        "## Claims checked against sources",
        "\n".join(
            line(
                f"[{ {'pass': 'supported', 'fail': 'NOT supported'}.get(c['status'], 'unverified') }] {c['claim']} "
                f"({', '.join(s['ref'] for s in c['sources'])})"
            )
            for c in audit["claims"]
        )
        or "No sourced claims",
        "## Limitations",
        "\n".join(line(f"{x['task']}: {x['text']}") for x in audit["limitations"]) or "None stated",
        "## Sources",
        "\n".join(line(f"{s['ref']}: [{s['title']}]({s['url']})") for s in audit["sources"]) or "None",
        "## Execution",
        f"{tot['model_calls']} model calls ({tot['tokens']} tokens) on {', '.join(audit['models']) or 'no model'}; "
        f"{tot['tool_calls']} tool calls; {tot['recoveries']} recovery actions; {tot['faults_injected']} injected faults; "
        f"{tot['rejections']} rejected deliverables.",
    ]
    return "\n\n".join(parts) + "\n"
