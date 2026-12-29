import re
import secrets
from datetime import timedelta
from typing import Any

import psutil
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import case, delete, func, or_, select

from nexus.agents.specs import CAPABILITIES, GRANTABLE_TOOLS, AgentSpec
from nexus.api.deps import CurrentUser, Db, Operator, audit
from nexus.api.missions import mission_view, row, sse, test_plan
from nexus.engine.contracts import Capability
from nexus.engine.memory import LAYERS
from nexus.models import (
    CustomAgent,
    Event,
    Memory,
    Mission,
    ModelCall,
    Role,
    Task,
    ToolCall,
    User,
    Verification,
    now,
)
from nexus.models import MissionStatus as M
from nexus.models import TaskStatus as S
from nexus.tools.registry import TOOLS
from nexus.tools.web import enabled_providers

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health", tags=["health"])
async def health(request: Request, s: Db):
    """Public liveness and readiness. Reveals no hostnames or configuration."""
    sv = request.app.state.services
    await s.execute(select(1))
    models = await sv.gateway.health()
    box = await sv.sandbox.health()
    ready = any(h.ok and h.models for h in models)
    return {
        "status": "ok" if ready and box["ok"] else "degraded",
        "database": True,
        "models": ready,
        "sandbox": box["ok"],
        "version": "1.0.0",
    }


@router.get("/system")
async def system(request: Request, _: CurrentUser):
    sv = request.app.state.services
    st = sv.settings
    providers = await sv.gateway.health()
    installed = {m.name for h in providers for m in h.models}

    def has(n: str) -> bool:
        return n in installed or f"{n}:latest" in installed or "/" in n

    needed = {"default": st.default_model, "code": st.code_model, "embedding": st.embed_model}
    ollama = sv.gateway.providers.get("ollama")
    vm = psutil.virtual_memory()
    return {
        "providers": [
            {
                "provider": h.provider,
                "ok": h.ok,
                "detail": h.detail,
                "instructions": h.instructions,
                "models": [vars(m) for m in h.models],
            }
            for h in providers
        ],
        "models": [
            {"role": k, "model": v, "installed": has(v), "fix": None if has(v) else f"ollama pull {v}"}
            for k, v in needed.items()
        ],
        "loaded": await ollama.loaded() if ollama and hasattr(ollama, "loaded") else [],
        "sandbox": await sv.sandbox.health(),
        "research": enabled_providers(st),
        "resources": {
            "cpu_percent": psutil.cpu_percent(),
            "cpu_count": psutil.cpu_count(),
            "memory_percent": vm.percent,
            "memory_used": vm.used,
            "memory_total": vm.total,
        },
        "limits": {
            k: getattr(st, k)
            for k in (
                "max_parallel_tasks",
                "max_active_missions",
                "max_tasks_per_mission",
                "max_steps_per_task",
                "max_attempts",
                "max_workers_per_agent",
                "max_tokens_per_mission",
                "max_mission_seconds",
                "model_concurrency",
                "model_timeout_s",
                "verify_threshold",
            )
        },
    }


@router.get("/events/stream")
async def all_events(user: CurrentUser, request: Request, s: Db, after: int | None = None):
    start = request.headers.get("last-event-id") or after
    if start is None:
        start = (await s.execute(select(func.coalesce(func.max(Event.id), 0)))).scalar_one()
    await s.close()  # a stream can stay open for hours and must not hold a connection
    return sse(request.app.state.services, request.cookies["nexus_session"], None, user.id, int(start), request)


@router.get("/overview")
async def overview(user: CurrentUser, s: Db):
    mine = Mission.owner_id == user.id
    statuses = {
        k: v for k, v in await s.execute(select(Mission.status, func.count()).where(mine).group_by(Mission.status))
    }
    tasks = {
        k: v
        for k, v in await s.execute(
            select(Task.status, func.count())
            .join(Mission, Mission.id == Task.mission_id)
            .where(mine)
            .group_by(Task.status)
        )
    }
    ver = (
        await s.execute(
            select(func.count(), func.count().filter(Verification.verdict == "ACCEPTED"))
            .join(Mission, Mission.id == Verification.mission_id)
            .where(mine)
        )
    ).one()
    rec = (
        await s.execute(
            select(
                func.count(func.distinct(Event.task_id)),
                func.count(func.distinct(Event.task_id)).filter(Task.status == S.COMPLETED),
            )
            .join(Mission, Mission.id == Event.mission_id)
            .outerjoin(Task, Task.id == Event.task_id)
            .where(mine, Event.type.in_(["recovery.decided", "tool.retry"]))
        )
    ).one()
    events = (
        await s.execute(
            select(Event).join(Mission, Mission.id == Event.mission_id).where(mine).order_by(Event.id.desc()).limit(40)
        )
    ).scalars()
    active = (
        (
            await s.execute(
                select(Mission)
                .where(mine, Mission.status.in_([M.QUEUED, M.PLANNING, M.RUNNING, M.PAUSED, M.AWAITING_APPROVAL]))
                .order_by(Mission.created_at.desc())
                .limit(5)
            )
        )
        .scalars()
        .all()
    )
    return {
        "missions": statuses,
        "tasks": tasks,
        "verification": {"total": ver[0], "accepted": ver[1]},
        "recovery": {"disrupted": rec[0], "recovered": rec[1]},
        "events": [row(e) for e in events],
        "active": [mission_view(m) for m in active],
    }


# -- agents --------------------------------------------------------------------------------------


def spec_view(a: AgentSpec, engine) -> dict[str, Any]:
    return {
        "id": a.id,
        "name": a.name,
        "title": a.title,
        "role": a.role,
        "capabilities": a.capabilities,
        "tools": a.tools,
        "builtin": a.builtin,
        "model": engine.directory.model_for(a),
    }


async def _agent_stats(s, owner: str) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}

    def at(a: str) -> dict[str, Any]:
        return out.setdefault(
            a,
            {
                "completed": 0,
                "failed": 0,
                "accepted": 0,
                "reviewed": 0,
                "model_calls": 0,
                "tokens": 0,
                "tool_calls": 0,
                "tool_errors": 0,
                "current": None,
            },
        )

    q = (
        select(Task.agent, Task.status, func.count())
        .join(Mission)
        .where(Mission.owner_id == owner, Task.agent.is_not(None))
    )
    for a, st, n in await s.execute(q.group_by(Task.agent, Task.status)):
        if st == S.COMPLETED:
            at(a)["completed"] = n
    q2 = (
        select(Event.agent, func.count())
        .join(Mission)
        .where(Mission.owner_id == owner, Event.type == "task.failed", Event.agent.is_not(None))
        .group_by(Event.agent)
    )
    for a, n in await s.execute(q2):
        at(a)["failed"] = n
    q3 = (
        select(Verification.agent, func.count(), func.sum(case((Verification.verdict == "ACCEPTED", 1), else_=0)))
        .join(Mission)
        .where(Mission.owner_id == owner)
        .group_by(Verification.agent)
    )
    for a, n, ok in await s.execute(q3):
        at(a).update(reviewed=n, accepted=int(ok))
    q4 = (
        select(
            ModelCall.agent,
            func.count(),
            func.coalesce(func.sum(ModelCall.prompt_tokens + ModelCall.completion_tokens), 0),
        )
        .join(Mission)
        .where(Mission.owner_id == owner)
        .group_by(ModelCall.agent)
    )
    for a, n, tok in await s.execute(q4):
        at(a).update(model_calls=n, tokens=int(tok))
    q5 = (
        select(ToolCall.agent, func.count(), func.sum(case((ToolCall.status != "ok", 1), else_=0)))
        .join(Mission)
        .where(Mission.owner_id == owner)
        .group_by(ToolCall.agent)
    )
    for a, n, bad in await s.execute(q5):
        at(a).update(tool_calls=n, tool_errors=int(bad))
    q6 = (
        select(Task, Mission.title)
        .join(Mission)
        .where(Mission.owner_id == owner, Mission.status == M.RUNNING, Task.status.in_([S.RUNNING, S.VERIFYING]))
    )
    for t, title in await s.execute(q6):
        who = "veritas" if t.status == S.VERIFYING else t.agent
        at(who)["current"] = {"task": t.key, "title": t.title, "mission_id": t.mission_id, "mission": title}
    return out


@router.get("/agents")
async def agents(user: CurrentUser, request: Request, s: Db):
    engine = request.app.state.services.engine
    specs = await engine.directory.available(user.id)
    stats = await _agent_stats(s, user.id)
    perf = await engine.directory.performance(user.id)
    return [
        {
            **spec_view(a, engine),
            "stats": stats.get(a.id),
            "reliability": round(perf[a.id].reliability, 3) if a.id in perf else None,
        }
        for a in specs.values()
    ]


@router.get("/agents/{agent_id}/history")
async def agent_history(agent_id: str, user: CurrentUser, s: Db):
    mine = Mission.owner_id == user.id
    tasks = await s.execute(
        select(Task, Mission.title)
        .join(Mission)
        .where(mine, Task.agent == agent_id)
        .order_by(Task.created_at.desc())
        .limit(25)
    )
    events = (
        await s.execute(
            select(Event).join(Mission).where(mine, Event.agent == agent_id).order_by(Event.id.desc()).limit(40)
        )
    ).scalars()
    memories = (
        await s.execute(
            select(Memory)
            .where(Memory.owner_id == user.id, Memory.agent == agent_id)
            .order_by(Memory.created_at.desc())
            .limit(20)
        )
    ).scalars()
    return {
        "tasks": [
            {
                "id": t.id,
                "key": t.key,
                "title": t.title,
                "status": t.status,
                "attempts": t.attempts,
                "mission_id": t.mission_id,
                "mission": title,
                "capability": t.capability,
            }
            for t, title in tasks
        ],
        "events": [row(e) for e in events],
        "memories": [row(m, "embedding") for m in memories],
    }


class AgentIn(BaseModel):
    name: str = Field(min_length=2, max_length=40, pattern=r"^[A-Za-z][A-Za-z0-9 ]+$")
    role: str = Field(min_length=5, max_length=200)
    instructions: str = Field(min_length=20, max_length=2000)
    capabilities: list[Capability] = Field(min_length=1, max_length=4)
    tools: list[str] = Field(default_factory=list, max_length=10)
    model: str | None = Field(default=None, max_length=120, pattern=r"^[\w./:-]+$")

    @field_validator("tools")
    @classmethod
    def _tools(cls, v: list[str]) -> list[str]:
        bad = set(v) - set(GRANTABLE_TOOLS)
        if bad:
            raise ValueError(f"Unknown tools: {', '.join(sorted(bad))}")
        return list(dict.fromkeys(v))


def custom_view(a: CustomAgent, user: User) -> dict[str, Any]:
    return {**row(a, "owner_id"), "mine": a.owner_id == user.id}


async def _custom(s, agent_id: str, user: User) -> CustomAgent:
    a = await s.get(CustomAgent, agent_id, with_for_update=True)
    if not a or (a.owner_id != user.id and user.role != Role.ADMIN):
        raise HTTPException(404, "Agent not found")
    return a


@router.get("/marketplace")
async def marketplace(user: CurrentUser, s: Db):
    rows = (
        await s.execute(
            select(CustomAgent)
            .where(or_(CustomAgent.owner_id == user.id, CustomAgent.shared.is_(True)))
            .order_by(CustomAgent.created_at.desc())
        )
    ).scalars()
    return {
        "agents": [custom_view(a, user) for a in rows],
        "capabilities": CAPABILITIES,
        "tools": GRANTABLE_TOOLS,
    }


@router.post("/marketplace", status_code=201)
async def create_agent(body: AgentIn, request: Request, user: Operator, s: Db):
    if len((await s.execute(select(CustomAgent.id).where(CustomAgent.owner_id == user.id))).all()) >= 30:
        raise HTTPException(409, "You can have at most 30 custom agents")
    slug = re.sub(r"\s+", "-", body.name.strip().lower())
    a = CustomAgent(id=f"{slug}-{secrets.token_hex(3)}", owner_id=user.id, **body.model_dump())
    s.add(a)
    audit(s, request, user.id, "agent.create", a.id)
    await s.commit()
    return custom_view(a, user)


@router.put("/marketplace/{agent_id}")
async def update_agent(agent_id: str, body: AgentIn, request: Request, user: Operator, s: Db):
    a = await _custom(s, agent_id, user)
    for k, v in body.model_dump().items():
        setattr(a, k, v)
    a.enabled, a.shared, a.last_test = False, False, {}
    audit(s, request, user.id, "agent.update", a.id)
    await s.commit()
    return custom_view(a, user)


@router.delete("/marketplace/{agent_id}", status_code=204)
async def delete_agent(agent_id: str, request: Request, user: Operator, s: Db):
    a = await _custom(s, agent_id, user)
    await s.execute(delete(CustomAgent).where(CustomAgent.id == a.id))
    audit(s, request, user.id, "agent.delete", a.id)
    await s.commit()


class Trial(BaseModel):
    prompt: str = Field(min_length=10, max_length=1500)


@router.post("/marketplace/{agent_id}/test", status_code=201)
async def test_agent(agent_id: str, body: Trial, request: Request, user: Operator, s: Db):
    """A trial is a real one-task mission checked by Veritas, not a preview."""
    sv = request.app.state.services
    a = await _custom(s, agent_id, user)
    if not request.app.state.limiter.allow(f"mission:{user.id}", sv.settings.missions_per_hour, 3600):
        raise HTTPException(429, "Mission limit for this hour reached")
    m = Mission(
        owner_id=user.id,
        title=f"Test of {a.name}",
        objective=body.prompt,
        options={"agent_test": a.id},
        started_at=now(),
    )
    s.add(m)
    await s.commit()
    await sv.engine.install_plan(m.id, test_plan(a.name, a.capabilities[0], body.prompt), False, pinned=a.id)
    sv.engine.launch(m.id)
    return mission_view(m)


class Publish(BaseModel):
    enabled: bool
    shared: bool = False


@router.put("/marketplace/{agent_id}/publish")
async def publish_agent(agent_id: str, body: Publish, request: Request, user: Operator, s: Db):
    a = await _custom(s, agent_id, user)
    if body.enabled and not a.last_test.get("passed"):
        raise HTTPException(409, "Run a test that Veritas accepts before enabling this agent")
    a.enabled, a.shared = body.enabled, body.enabled and body.shared
    audit(s, request, user.id, "agent.publish", a.id, enabled=a.enabled, shared=a.shared)
    await s.commit()
    return custom_view(a, user)


# -- memory, tools, observability -----------------------------------------------------------------


@router.get("/memory")
async def memory(user: CurrentUser, request: Request, s: Db, layer: str | None = None, q: str | None = None):
    store = request.app.state.services.engine.memory
    counts = await store.counts(user.id)
    if q and len(q) > 1:
        items, method = await store.recall(user.id, q[:300], layers=[layer] if layer else None, limit=20)
        return {"counts": counts, "items": items, "method": method}
    query = select(Memory).where(Memory.owner_id == user.id)
    if layer:
        query = query.where(Memory.layer == layer)
    rows = (await s.execute(query.order_by(Memory.created_at.desc()).limit(100))).scalars()
    return {"counts": counts, "items": [row(m, "embedding", "owner_id") for m in rows], "method": None}


class MemoryIn(BaseModel):
    layer: str
    content: str = Field(min_length=5, max_length=2000)

    @field_validator("layer")
    @classmethod
    def _layer(cls, v: str) -> str:
        if v not in LAYERS:
            raise ValueError("Unknown layer")
        return v


@router.post("/memory", status_code=201)
async def add_memory(body: MemoryIn, user: Operator, request: Request):
    m = await request.app.state.services.engine.memory.remember(
        user.id, body.layer, body.content.strip(), evidence={"added_by": "user"}
    )
    return row(m, "embedding", "owner_id")


@router.delete("/memory/{memory_id}", status_code=204)
async def forget(memory_id: str, user: Operator, request: Request):
    if not await request.app.state.services.engine.memory.forget(user.id, memory_id):
        raise HTTPException(404, "Memory not found")


@router.get("/tools")
async def tools(user: CurrentUser, request: Request, s: Db):
    q = (
        select(
            ToolCall.tool,
            func.count(),
            func.count().filter(ToolCall.status == "ok"),
            func.count().filter(ToolCall.status == "denied"),
            func.avg(ToolCall.duration_ms),
        )
        .join(Mission)
        .where(Mission.owner_id == user.id)
        .group_by(ToolCall.tool)
    )
    stats = {
        t: {"calls": n, "ok": ok, "denied": d, "avg_ms": round(float(ms or 0))}
        for t, n, ok, d, ms in await s.execute(q)
    }
    specs = await request.app.state.services.engine.directory.available(user.id)
    recent = (
        await s.execute(
            select(ToolCall)
            .join(Mission)
            .where(Mission.owner_id == user.id)
            .order_by(ToolCall.created_at.desc())
            .limit(30)
        )
    ).scalars()
    return {
        "tools": [
            {**t.describe(), "stats": stats.get(t.name), "agents": [a.id for a in specs.values() if t.name in a.tools]}
            for t in TOOLS.values()
        ],
        "recent": [row(c) for c in recent],
    }


@router.get("/observatory")
async def observatory(user: CurrentUser, s: Db, hours: int = 168):
    mine = Mission.owner_id == user.id
    since = now() - timedelta(hours=max(1, min(hours, 24 * 90)))
    models = await s.execute(
        select(
            ModelCall.provider,
            ModelCall.model,
            func.count(),
            func.count().filter(ModelCall.ok.is_(False)),
            func.avg(ModelCall.duration_ms),
            func.percentile_cont(0.95).within_group(ModelCall.duration_ms),
            func.coalesce(func.sum(ModelCall.prompt_tokens), 0),
            func.coalesce(func.sum(ModelCall.completion_tokens), 0),
        )
        .join(Mission)
        .where(mine, ModelCall.created_at > since)
        .group_by(ModelCall.provider, ModelCall.model)
    )
    calls = (
        await s.execute(
            select(ModelCall)
            .join(Mission)
            .where(mine, ModelCall.created_at > since)
            .order_by(ModelCall.created_at.desc())
            .limit(200)
        )
    ).scalars()
    kinds = await s.execute(
        select(Event.type, func.count()).join(Mission).where(mine, Event.created_at > since).group_by(Event.type)
    )
    incidents = (
        await s.execute(
            select(Event)
            .join(Mission)
            .where(
                mine,
                Event.created_at > since,
                or_(
                    Event.type.like("recovery.%"),
                    Event.type.like("guard.%"),
                    Event.type.in_(["fault.injected", "tool.retry", "tool.denied", "task.dead_letter", "plan.adapted"]),
                ),
            )
            .order_by(Event.id.desc())
            .limit(80)
        )
    ).scalars()
    dead = await s.execute(
        select(Task, Mission.title)
        .join(Mission)
        .where(mine, Task.dead_letter.is_(True))
        .order_by(Task.finished_at.desc())
        .limit(30)
    )
    return {
        "models": [
            {
                "provider": p,
                "model": m,
                "calls": n,
                "errors": e,
                "avg_ms": round(float(a or 0)),
                "p95_ms": round(float(p95 or 0)),
                "prompt_tokens": int(pt),
                "completion_tokens": int(ct),
            }
            for p, m, n, e, a, p95, pt, ct in models
        ],
        "calls": [row(c) for c in calls],
        "event_counts": {k: v for k, v in kinds},
        "incidents": [row(e) for e in incidents],
        "dead_letters": [
            {
                "id": t.id,
                "key": t.key,
                "title": t.title,
                "error": t.error,
                "mission_id": t.mission_id,
                "mission": title,
                "agent": t.agent,
                "attempts": t.attempts,
            }
            for t, title in dead
        ],
    }


@router.get("/verifications")
async def verifications(user: CurrentUser, s: Db, limit: int = 60):
    rows = await s.execute(
        select(Verification, Task.key, Task.title, Mission.title)
        .join(Mission, Mission.id == Verification.mission_id)
        .join(Task, Task.id == Verification.task_id)
        .where(Mission.owner_id == user.id)
        .order_by(Verification.created_at.desc())
        .limit(min(limit, 200))
    )
    return [{**row(v), "task_key": k, "task_title": t, "mission_title": mt} for v, k, t, mt in rows]
