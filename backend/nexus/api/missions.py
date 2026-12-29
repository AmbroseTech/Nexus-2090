import asyncio
import io
import json
import re
import textwrap
import zipfile
from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select

from nexus.api.deps import CurrentUser, Db, Operator, OwnedMission, audit
from nexus.engine.contracts import Capability, Plan, PlanTask
from nexus.engine.graph import check_graph
from nexus.models import (
    AgentMessageRow,
    Approval,
    Artifact,
    AuthSession,
    Event,
    Mission,
    ModelCall,
    Role,
    Source,
    Task,
    ToolCall,
    User,
    Verification,
    now,
)
from nexus.models import MissionStatus as M
from nexus.models import TaskStatus as S
from nexus.security import hash_token, safe_path

router = APIRouter(prefix="/api/missions", tags=["missions"])

STARTUP_FACTORY = {
    "id": "startup-factory",
    "title": "The Autonomous Startup Factory",
    "objective": (
        "Investigate a real market opportunity for an AI-powered productivity platform. Research competitors, identify "
        "an underserved market, create a product strategy, design a technical architecture, generate a functional "
        "prototype, execute automated tests, review the security of the implementation and produce an evidence-backed "
        "launch report."
    ),
    "fault": True,
}
TEMPLATES = [
    STARTUP_FACTORY,
    {
        "id": "research-brief",
        "title": "Evidence brief",
        "objective": "Compare Kanban and Scrum for a five person software team. Use sources and recommend one.",
        "fault": False,
    },
    {
        "id": "tool-build",
        "title": "Small tool with tests",
        "objective": "Build a Python module that parses durations such as '1h 30m' into seconds, with tests, and review its security.",
        "fault": False,
    },
]


def row(o: Any, *skip: str) -> dict[str, Any]:
    return {c.key: getattr(o, c.key) for c in o.__table__.columns if c.key not in skip}


def mission_view(m: Mission) -> dict[str, Any]:
    return row(m, "audit")


class NewMission(BaseModel):
    objective: str = Field(min_length=10, max_length=4000)
    approve_plan: bool = False
    fault_injection: bool = False


@router.get("/templates")
async def templates(_: CurrentUser):
    return TEMPLATES


@router.get("")
async def index(user: CurrentUser, s: Db, status: str | None = None, q: str | None = None, limit: int = 50):
    counts = (
        select(
            Task.mission_id,
            func.count().label("total"),
            func.count().filter(Task.status == S.COMPLETED).label("done"),
        )
        .where(Task.status != S.CANCELLED)
        .group_by(Task.mission_id)
        .subquery()
    )
    query = (
        select(Mission, counts.c.total, counts.c.done)
        .outerjoin(counts, counts.c.mission_id == Mission.id)
        .where(Mission.owner_id == user.id)
    )
    if status:
        query = query.where(Mission.status.in_(status.split(",")))
    if q:
        like = "%" + re.sub(r"([%_\\])", r"\\\1", q) + "%"
        query = query.where(Mission.title.ilike(like) | Mission.objective.ilike(like))
    rows = await s.execute(query.order_by(Mission.created_at.desc()).limit(min(limit, 200)))
    return [{**mission_view(m), "tasks_total": t or 0, "tasks_done": d or 0} for m, t, d in rows]


@router.post("", status_code=201)
async def create(body: NewMission, request: Request, user: Operator, s: Db):
    sv = request.app.state.services
    if not request.app.state.limiter.allow(f"mission:{user.id}", sv.settings.missions_per_hour, 3600):
        raise HTTPException(429, "Mission limit for this hour reached")
    options: dict[str, Any] = {"approve_plan": body.approve_plan}
    if body.fault_injection:
        options["fault"] = {"tool": "web_search", "times": 3}
    objective = body.objective.strip()
    m = Mission(
        owner_id=user.id, title=textwrap.shorten(objective, 100, placeholder="…"), objective=objective, options=options
    )
    s.add(m)
    await s.flush()
    audit(s, request, user.id, "mission.create", m.id)
    await s.commit()
    await sv.engine.bus.emit(m.id, "mission.created", "Mission received", agent="commander")
    sv.engine.launch(m.id)
    return mission_view(m)


@router.get("/{mission_id}")
async def show(m: OwnedMission, s: Db):
    async def rows(model, order, *skip):
        got = (await s.execute(select(model).where(model.mission_id == m.id).order_by(order))).scalars()
        return [row(x, *skip) for x in got]

    return {
        **row(m),
        "tasks": await rows(Task, Task.created_at, "checkpoint"),
        "approvals": await rows(Approval, Approval.created_at),
        "verifications": await rows(Verification, Verification.created_at),
        "artifacts": await rows(Artifact, Artifact.created_at, "content"),
        "sources": await rows(Source, Source.created_at),
    }


@router.delete("/{mission_id}", status_code=204)
async def remove(m: OwnedMission, request: Request, user: Operator, s: Db):
    if m.status not in (M.COMPLETED, M.PARTIAL, M.FAILED, M.CANCELLED):
        raise HTTPException(409, "Cancel the mission before deleting it")
    await s.execute(delete(Mission).where(Mission.id == m.id))
    audit(s, request, user.id, "mission.delete", m.id)
    await s.commit()


@router.get("/{mission_id}/trace")
async def trace(m: OwnedMission, s: Db):
    out = {}
    for name, model in (("messages", AgentMessageRow), ("tool_calls", ToolCall), ("model_calls", ModelCall)):
        got = (
            await s.execute(select(model).where(model.mission_id == m.id).order_by(model.created_at).limit(2000))
        ).scalars()
        out[name] = [row(x) for x in got]
    return out


def event_view(e: Event) -> dict[str, Any]:
    return row(e)


@router.get("/{mission_id}/events")
async def events(m: OwnedMission, s: Db, after: int = 0, limit: int = 2000):
    q = select(Event).where(Event.mission_id == m.id, Event.id > after).order_by(Event.id).limit(min(limit, 5000))
    return [event_view(e) for e in (await s.execute(q)).scalars()]


def sse(sv, token: str, scope: str | None, owner: str, start: int, request: Request) -> StreamingResponse:
    """Live events. The database is the source, so a reconnect continues from Last-Event-ID without gaps."""

    async def stream():
        last = start
        sub = sv.engine.bus.subscribe(scope)
        try:
            yield "retry: 2000\n\n"
            while not await request.is_disconnected():
                sub[1].clear()
                async with sv.db.session() as s:
                    valid = (
                        await s.execute(
                            select(AuthSession.user_id)
                            .join(User, User.id == AuthSession.user_id)
                            .where(
                                AuthSession.token_hash == hash_token(token),
                                AuthSession.expires_at > now(),
                                or_(User.id == owner, User.role == Role.ADMIN),
                            )
                        )
                    ).first()
                    if not valid:
                        yield "event: signed_out\ndata: {}\n\n"
                        return
                    q = select(Event).where(Event.id > last).order_by(Event.id).limit(500)
                    q = (
                        q.where(Event.mission_id == scope)
                        if scope
                        else q.join(Mission, Mission.id == Event.mission_id).where(Mission.owner_id == owner)
                    )
                    rows = (await s.execute(q)).scalars().all()
                for e in rows:
                    last = e.id
                    yield f"id: {e.id}\ndata: {json.dumps(event_view(e), default=str)}\n\n"
                if rows:
                    continue
                try:
                    async with asyncio.timeout(15):
                        await sub[1].wait()
                except TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            sv.engine.bus.unsubscribe(sub)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@router.get("/{mission_id}/stream")
async def stream(m: OwnedMission, request: Request, s: Db, after: int = 0):
    await s.close()  # a stream can stay open for hours and must not hold a connection
    start = int(request.headers.get("last-event-id") or after)
    return sse(request.app.state.services, request.cookies["nexus_session"], m.id, m.owner_id, start, request)


async def _act(coro):
    try:
        return await coro
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


@router.post("/{mission_id}/{action}", status_code=204)
async def control(
    m: OwnedMission, action: Literal["pause", "resume", "cancel"], request: Request, user: Operator, s: Db
):
    engine = request.app.state.services.engine
    audit(s, request, user.id, f"mission.{action}", m.id)
    await s.commit()
    await _act(getattr(engine, action)(m.id))


class Context(BaseModel):
    text: str = Field(min_length=2, max_length=1000)


@router.put("/{mission_id}/context")
async def add_context(body: Context, m: OwnedMission, request: Request, user: Operator, s: Db):
    if m.status in (M.COMPLETED, M.PARTIAL, M.FAILED, M.CANCELLED):
        raise HTTPException(409, "This mission has finished")
    if len(m.context) >= 20:
        raise HTTPException(409, "This mission already has 20 notes")
    m.context = [*m.context, body.text.strip()]
    await s.commit()
    await request.app.state.services.engine.bus.emit(
        m.id,
        "context.added",
        "The user added context for tasks that have not started",
        agent="synapse",
        data={"text": body.text},
    )
    return {"context": m.context}


class EditTask(BaseModel):
    key: str = Field(pattern=r"^T\d{1,2}$")
    title: str = Field(min_length=3, max_length=160)
    description: str = Field(min_length=10, max_length=1500)
    capability: Capability
    depends_on: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(min_length=1, max_length=6)
    mode: Literal["solo", "debate"] = "solo"
    priority: int = Field(default=5, ge=1, le=10)
    agent: str | None = None


class EditPlan(BaseModel):
    tasks: list[EditTask] = Field(min_length=1, max_length=20)


@router.put("/{mission_id}/plan")
async def edit_plan(body: EditPlan, m: OwnedMission, request: Request, user: Operator, s: Db):
    """Replace the part of the plan that has not started. Only while paused or awaiting approval."""
    sv = request.app.state.services
    if m.status not in (M.AWAITING_APPROVAL, M.PAUSED):
        raise HTTPException(409, "Pause the mission before editing its plan")
    rows = (await s.execute(select(Task).where(Task.mission_id == m.id).with_for_update())).scalars().all()
    current = {t.key: t for t in rows}
    editable = {k for k, t in current.items() if t.status in (S.PENDING, S.READY, S.BLOCKED) and not t.attempts}
    wanted = {t.key: t for t in body.tasks}
    locked = set(current) - editable
    if missing := locked - set(wanted):
        raise HTTPException(409, f"Tasks that already started cannot be removed: {', '.join(sorted(missing))}")
    if len(wanted) > sv.settings.max_tasks_per_mission:
        raise HTTPException(422, f"A mission can have at most {sv.settings.max_tasks_per_mission} tasks")
    try:
        check_graph(body.tasks)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    agents = await sv.engine.directory.available(m.owner_id)
    for t in body.tasks:
        if t.agent and t.agent not in agents:
            raise HTTPException(422, f"{t.key}: unknown agent {t.agent}")
        if t.agent in ("veritas", "commander", "evolve"):
            raise HTTPException(422, f"{t.key}: {t.agent} does not take work, so it stays independent")
    for key in editable - set(wanted):
        await s.delete(current[key])
    base = now()
    for i, (key, w) in enumerate(wanted.items()):
        if key in locked:
            continue
        target = current.get(key)
        if target is None:
            target = Task(mission_id=m.id, key=key, created_at=base + timedelta(microseconds=i))
            s.add(target)
        target.title, target.description, target.capability = w.title, w.description, w.capability
        target.mode, target.priority, target.pinned_agent = w.mode, w.priority, w.agent
        target.depends_on, target.acceptance = w.depends_on, w.acceptance_criteria
        target.status = S.PENDING
    audit(s, request, user.id, "mission.edit_plan", m.id)
    await s.commit()
    await sv.engine.bus.emit(m.id, "plan.edited", f"The user edited the plan: {len(wanted)} tasks", agent="commander")
    return {"tasks": len(wanted)}


class Decision(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=500)


@router.put("/{mission_id}/approvals/{approval_id}")
async def decide(approval_id: str, body: Decision, m: OwnedMission, request: Request, user: Operator, s: Db):
    a = await s.get(Approval, approval_id)
    if not a or a.mission_id != m.id:
        raise HTTPException(404, "Approval not found")
    audit(s, request, user.id, "approval.decide", a.id, approve=body.approve)
    await s.commit()
    done = await _act(request.app.state.services.engine.decide_approval(a.id, user.id, body.approve, body.note))
    return row(done)


class Requeue(BaseModel):
    agent: str | None = None
    note: str | None = Field(default=None, max_length=500)


@router.put("/{mission_id}/tasks/{task_id}/requeue", status_code=204)
async def requeue(task_id: str, body: Requeue, m: OwnedMission, request: Request, user: Operator, s: Db):
    engine = request.app.state.services.engine
    if body.agent:
        spec = (await engine.directory.available(m.owner_id)).get(body.agent)
        if not spec or not spec.capabilities:
            raise HTTPException(422, "That agent cannot take this task")
    audit(s, request, user.id, "task.requeue", task_id, agent=body.agent)
    await s.commit()
    await _act(engine.retry_task(m.id, task_id, body.agent, body.note))


UPLOAD_TYPES = {".csv", ".json", ".txt", ".md"}


@router.put("/{mission_id}/files", status_code=201)
async def upload(file: UploadFile, m: OwnedMission, request: Request, user: Operator, s: Db):
    name = re.sub(r"[^A-Za-z0-9._-]", "_", (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1])[:80]
    if "." not in name or "." + name.rsplit(".", 1)[-1].lower() not in UPLOAD_TYPES or name.startswith("."):
        raise HTTPException(415, "Upload a CSV, JSON, TXT or MD file")
    raw = await file.read(500_001)
    if len(raw) > 500_000:
        raise HTTPException(413, "Files can be at most 500 KB")
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError as e:
        raise HTTPException(415, "The file is not UTF-8 text") from e
    ctx = request.app.state.services.engine.context(m, None, "user")
    target = safe_path(ctx.workspace, f"uploads/{name}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
    m.context = [*m.context, f"The user uploaded the file uploads/{name}"]
    audit(s, request, user.id, "mission.upload", m.id, name=name, bytes=len(raw))
    await s.commit()
    return {"path": f"uploads/{name}"}


@router.get("/{mission_id}/artifacts/{artifact_id}")
async def artifact(artifact_id: str, m: OwnedMission, s: Db):
    a = await s.get(Artifact, artifact_id)
    if not a or a.mission_id != m.id:
        raise HTTPException(404, "File not found")
    return row(a)


PREVIEW_CSP = (
    "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:"
)


@router.get("/{mission_id}/preview/{artifact_id}")
async def preview(artifact_id: str, m: OwnedMission, s: Db):
    """Runs a generated page in an opaque origin with no network, so it cannot reach the session or the API."""
    a = await s.get(Artifact, artifact_id)
    if not a or a.mission_id != m.id or not a.path.endswith(".html"):
        raise HTTPException(404, "Preview not found")
    return Response(a.content, media_type="text/html", headers={"Content-Security-Policy": PREVIEW_CSP})


@router.get("/{mission_id}/export")
async def export(m: OwnedMission, s: Db):
    rows = (await s.execute(select(Artifact).where(Artifact.mission_id == m.id).order_by(Artifact.version))).scalars()
    latest = {a.path: a.content for a in rows}
    evs = (await s.execute(select(Event).where(Event.mission_id == m.id).order_by(Event.id))).scalars()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path, content in latest.items():
            z.writestr(path, content)
        z.writestr("trace/audit.json", json.dumps(m.audit, indent=2, default=str))
        z.writestr("trace/events.jsonl", "\n".join(json.dumps(event_view(e), default=str) for e in evs))
    return Response(
        buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="nexus-{m.id[:8]}.zip"'},
    )


def test_plan(name: str, capability: str, prompt: str) -> Plan:
    return Plan(
        title=f"Test of {name}",
        complexity="simple",
        objectives=[prompt[:200]],
        tasks=[
            PlanTask(
                key="T1",
                title=f"Trial task for {name}",
                description=prompt,
                capability=capability,  # type: ignore[arg-type]
                acceptance_criteria=["The result answers the request directly"],
            )
        ],
    )
