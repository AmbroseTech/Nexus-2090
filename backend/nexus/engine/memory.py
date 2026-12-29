import re
from typing import Any

from sqlalchemy import delete, func, or_, select, update

from nexus.db import Database
from nexus.engine.events import EventBus
from nexus.llm.gateway import Gateway
from nexus.models import Event, Memory, Mission, Task, TaskStatus, Verification

LAYERS = ("mission", "agent", "knowledge", "lesson", "preference")
MIN_SIMILARITY = 0.55


class MemoryStore:
    """Every query is filtered by owner. Agent-layer memories are only visible to that agent."""

    def __init__(self, db: Database, gateway: Gateway, bus: EventBus):
        self.db, self.gateway, self.bus = db, gateway, bus

    async def remember(
        self,
        owner_id: str,
        layer: str,
        content: str,
        *,
        mission_id=None,
        agent=None,
        evidence: dict[str, Any] | None = None,
    ) -> Memory:
        if layer not in LAYERS:
            raise ValueError(f"unknown memory layer: {layer}")
        vec = await self.gateway.embed(["search_document: " + content])
        async with self.db.session() as s:
            dup = (
                (
                    await s.execute(
                        select(Memory).where(
                            Memory.owner_id == owner_id,
                            Memory.layer == layer,
                            Memory.content == content,
                            Memory.agent.is_(None) if agent is None else Memory.agent == agent,
                        )
                    )
                )
                .scalars()
                .first()
            )
            if dup:
                dup.evidence = {**dup.evidence, "seen": dup.evidence.get("seen", 1) + 1}
                await s.commit()
                return dup
            m = Memory(
                owner_id=owner_id,
                layer=layer,
                content=content,
                mission_id=mission_id,
                agent=agent,
                evidence=evidence or {},
                embedding=vec[0] if vec else None,
            )
            s.add(m)
            await s.commit()
            return m

    async def recall(
        self, owner_id: str, query: str, *, agent: str | None = None, layers: list[str] | None = None, limit: int = 6
    ) -> tuple[list[dict[str, Any]], str]:
        scope = [
            Memory.owner_id == owner_id,
            or_(Memory.agent.is_(None), Memory.agent == agent) if agent else Memory.agent.is_(None),
        ]
        if layers:
            scope.append(Memory.layer.in_(layers))
        found: list[tuple[Memory, float | None]]
        vec = await self.gateway.embed(["search_query: " + query])
        async with self.db.session() as s:
            if vec:
                dist = Memory.embedding.cosine_distance(vec[0])
                rows = (
                    await s.execute(
                        select(Memory, dist)
                        .where(*scope, Memory.embedding.is_not(None), dist <= 1 - MIN_SIMILARITY)
                        .order_by(dist)
                        .limit(limit)
                    )
                ).all()
                found, method = [(m, round(1 - float(d), 3)) for m, d in rows], "vector"
            else:
                words = [w for w in re.findall(r"[a-z0-9]{4,}", query.lower())][:8]
                rows2 = (
                    (
                        await s.execute(
                            select(Memory)
                            .where(*scope, or_(*[Memory.content.ilike(f"%{w}%") for w in words]))
                            .order_by(Memory.created_at.desc())
                            .limit(limit)
                        )
                    )
                    .scalars()
                    .all()
                    if words
                    else []
                )
                found, method = [(m, None) for m in rows2], "keyword (embedding model unavailable)"
            if found:
                await s.execute(
                    update(Memory).where(Memory.id.in_([m.id for m, _ in found])).values(uses=Memory.uses + 1)
                )
                await s.commit()
        return [
            {
                "id": m.id,
                "layer": m.layer,
                "content": m.content,
                "agent": m.agent,
                "similarity": sim,
                "mission_id": m.mission_id,
            }
            for m, sim in found
        ], method

    async def learn(self, mission: Mission) -> int:
        """Turn the recorded history of a mission into memories. No model is involved, so nothing is invented."""
        async with self.db.session() as s:
            tasks = (
                (await s.execute(select(Task).where(Task.mission_id == mission.id).order_by(Task.created_at)))
                .scalars()
                .all()
            )
            checks = (
                (await s.execute(select(Verification).where(Verification.mission_id == mission.id))).scalars().all()
            )
            failures = (
                (await s.execute(select(Event).where(Event.mission_id == mission.id, Event.type == "recovery.decided")))
                .scalars()
                .all()
            )
        accepted = {v.task_id: v for v in checks if v.verdict == "ACCEPTED"}
        by_id = {t.id: t for t in tasks}
        n = 0

        async def keep(layer, content, **kw):
            nonlocal n
            await self.remember(mission.owner_id, layer, content, mission_id=mission.id, **kw)
            n += 1

        done = [t for t in tasks if t.status == TaskStatus.COMPLETED]
        flow = "; ".join(
            f"{t.key} {t.capability} by {t.agent}" + (f" after {','.join(t.depends_on)}" if t.depends_on else "")
            for t in tasks
        )
        await keep(
            "mission",
            f"Mission '{mission.title}': {len(done)} of {len(tasks)} tasks verified. Workflow: {flow}",
            evidence={"tasks": len(tasks), "completed": len(done)},
        )
        for f in failures[:12]:
            t = by_id.get(f.task_id or "")
            if not t or f.data.get("injected"):
                continue
            outcome = "later passed verification" if t.id in accepted else "was not resolved"
            await keep(
                "lesson",
                f"{t.capability} task '{t.title}' failed with {f.data['kind']}: "
                f"{f.data['error'][:260]}. Response: {f.data['action']}. The task {outcome}.",
                evidence={"event_id": f.id, "resolved": t.id in accepted},
            )
        for t in done:
            v = accepted.get(t.id)
            if not v:
                continue
            for c in [c for c in v.checks if c["name"] == "claim_supported" and c["status"] == "pass"][:4]:
                await keep(
                    "knowledge", c["detail"], evidence={"sources": c.get("sources", []), "verification_id": v.id}
                )
            if t.agent and t.attempts > 1:
                await keep(
                    "agent",
                    f"I needed {t.attempts} attempts on '{t.title}' ({t.capability}).",
                    agent=t.agent,
                    evidence={"task_id": t.id},
                )
        await self.bus.emit(
            mission.id,
            "memory.stored",
            f"Evolve stored {n} evidence-backed memories",
            agent="evolve",
            data={"count": n},
        )
        return n

    async def forget(self, owner_id: str, memory_id: str) -> bool:
        async with self.db.session() as s:
            r = await s.execute(
                delete(Memory).where(Memory.id == memory_id, Memory.owner_id == owner_id).returning(Memory.id)
            )
            gone = r.first() is not None
            await s.commit()
            return gone

    async def counts(self, owner_id: str) -> dict[str, int]:
        async with self.db.session() as s:
            rows = await s.execute(
                select(Memory.layer, func.count()).where(Memory.owner_id == owner_id).group_by(Memory.layer)
            )
            return {k: v for k, v in rows}
