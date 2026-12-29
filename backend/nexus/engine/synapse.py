from nexus.agents.directory import Directory
from nexus.agents.specs import BUILTIN
from nexus.db import Database
from nexus.engine.contracts import AgentMessage, ConflictReport, llm_schema
from nexus.engine.events import EventBus
from nexus.errors import NexusError
from nexus.llm.gateway import Gateway
from nexus.models import AgentMessageRow, Mission, Task
from nexus.security import redact


class Synapse:
    """Every message between agents is validated against a schema, stored and announced here."""

    def __init__(self, db: Database, bus: EventBus, gateway: Gateway, directory: Directory):
        self.db, self.bus, self.gateway, self.directory = db, bus, gateway, directory

    async def send(self, mission_id: str, msg: AgentMessage, task_id: str | None = None) -> None:
        msg = AgentMessage.model_validate(msg.model_dump())
        async with self.db.session() as s:
            row = AgentMessageRow(
                mission_id=mission_id,
                task_id=task_id,
                sender=msg.sender,
                recipient=msg.recipient,
                kind=msg.kind,
                body=redact(msg.body),
            )
            s.add(row)
            await s.commit()
        await self.bus.emit(
            mission_id,
            "message.sent",
            f"{msg.sender} sent {msg.kind} to {msg.recipient}",
            agent=msg.sender,
            task_id=task_id,
            data={
                "id": row.id,
                "from": msg.sender,
                "to": msg.recipient,
                "kind": msg.kind,
                "preview": str(msg.body.get("summary") or msg.body.get("title") or "")[:240],
            },
        )

    async def detect_conflicts(self, mission: Mission, task: Task, upstream: list[Task]) -> list[dict]:
        rows = [
            (t.key, f["claim"]) for t in upstream if t.status == "COMPLETED" for f in t.output.get("findings", [])[:5]
        ]
        if len({k for k, _ in rows}) < 2:
            return []
        listing = "\n".join(f"[{k}] {c}" for k, c in rows)
        try:
            r = await self.gateway.structured(
                ConflictReport,
                self.directory.model_for(BUILTIN["synapse"]),
                [
                    {
                        "role": "system",
                        "content": "Find claims from different tasks that cannot both be true. "
                        "Different topics are not a conflict. An empty list is a normal answer.",
                    },
                    {"role": "user", "content": listing},
                ],
                schema=llm_schema(ConflictReport),
                agent="synapse",
                purpose="conflict_check",
                mission_id=mission.id,
                task_id=task.id,
                max_tokens=500,
                repairs=1,
            )
        except NexusError as e:
            await self.bus.emit(
                mission.id, "conflict.unchecked", f"Conflict check did not run: {e}", agent="synapse", task_id=task.id
            )
            return []
        found = [c.model_dump() for c in r.conflicts]
        await self.bus.emit(
            mission.id,
            "conflict.detected" if found else "conflict.none",
            f"{len(found)} conflict(s) across {len(rows)} upstream claims",
            agent="synapse",
            task_id=task.id,
            data={"conflicts": found},
        )
        return found
