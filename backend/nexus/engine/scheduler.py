import asyncio
import contextlib
import logging
import time
from collections import Counter
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select, update

from nexus.agents.directory import Candidate, Directory
from nexus.config import Settings
from nexus.db import Database
from nexus.engine.audit import build_audit, final_report
from nexus.engine.commander import Commander
from nexus.engine.contracts import AgentMessage, Plan
from nexus.engine.events import EventBus
from nexus.engine.graph import dependency_state
from nexus.engine.memory import MemoryStore
from nexus.engine.recovery import decide
from nexus.engine.runtime import Interrupted, Runtime
from nexus.engine.state import TERMINAL, transition
from nexus.engine.synapse import Synapse
from nexus.engine.veritas import Veritas
from nexus.errors import ApprovalRequired, BudgetExceeded, NexusError, VerificationRejected
from nexus.llm.gateway import Gateway
from nexus.models import Approval, CustomAgent, Mission, Task, User, now
from nexus.models import MissionStatus as M
from nexus.models import TaskStatus as S
from nexus.tools.base import ToolContext
from nexus.tools.sandbox import Sandbox
from nexus.tools.workspace import record_artifact

log = logging.getLogger("nexus.engine")
LIVE = {M.QUEUED, M.PLANNING, M.RUNNING}
DONE = {M.COMPLETED, M.PARTIAL, M.FAILED, M.CANCELLED}
EXCLUSIVE = {"engineering"}


class Engine:
    """Owns every running mission. All state lives in PostgreSQL, so a restart resumes where it stopped."""

    def __init__(self, settings: Settings, db: Database, gateway: Gateway, sandbox: Sandbox):
        self.s, self.db, self.gateway, self.sandbox = settings, db, gateway, sandbox
        self.bus = EventBus(db)
        self.memory = MemoryStore(db, gateway, self.bus)
        self.directory = Directory(db, settings)
        self.synapse = Synapse(db, self.bus, gateway, self.directory)
        self.commander = Commander(settings, gateway, self.bus, self.directory)
        self.runtime = Runtime(settings, db, self.bus, gateway, self.synapse, self.directory)
        self.veritas = Veritas(db, self.bus, gateway, self.directory, settings.verify_threshold)
        self.slots = asyncio.Semaphore(settings.max_active_missions)
        self.runners: dict[str, asyncio.Task[None]] = {}
        self.wakes: dict[str, asyncio.Event] = {}

    # -- lifecycle ------------------------------------------------------------------------------

    async def start(self) -> None:
        async with self.db.session() as s:
            missions = (await s.execute(select(Mission).where(Mission.status.in_(LIVE)))).scalars().all()
            for m in missions:
                rows = (
                    await s.execute(
                        select(Task).where(Task.mission_id == m.id, Task.status.in_([S.RUNNING, S.VERIFYING]))
                    )
                ).scalars()
                for t in rows:
                    transition(t, S.READY)
            await s.commit()
        for m in missions:
            await self.bus.emit(
                m.id, "mission.resumed", "Engine restarted; continuing from saved checkpoints", agent="commander"
            )
            self.launch(m.id)

    async def stop(self) -> None:
        tasks = list(self.runners.values())
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def launch(self, mission_id: str) -> None:
        self.wakes.setdefault(mission_id, asyncio.Event()).set()
        cur = self.runners.get(mission_id)
        if cur and not cur.done():
            return
        self.runners[mission_id] = asyncio.create_task(self._guard(mission_id), name=f"mission-{mission_id}")

    def wake(self, mission_id: str) -> None:
        if mission_id in self.wakes:
            self.wakes[mission_id].set()

    async def _guard(self, mission_id: str) -> None:
        try:
            async with self.slots:
                await self._run(mission_id)
        except asyncio.CancelledError:
            raise
        except NexusError as e:
            await self._fail(mission_id, str(e), e.kind)
        except Exception as e:
            log.exception("mission %s crashed", mission_id)
            await self._fail(mission_id, f"Internal error: {type(e).__name__}", "internal")
        finally:
            if self.runners.get(mission_id) is asyncio.current_task():
                self.runners.pop(mission_id, None)

    async def _fail(self, mission_id: str, error: str, kind: str) -> None:
        async with self.db.session() as s:
            m = await s.get(Mission, mission_id, with_for_update=True)
            if not m or m.status in DONE:
                return
            m.status, m.error, m.finished_at = M.FAILED, error, now()
            await s.commit()
        await self.bus.emit(mission_id, "mission.failed", error, agent="commander", data={"kind": kind})

    async def mission(self, mission_id: str) -> Mission:
        async with self.db.session() as s:
            return (await s.execute(select(Mission).where(Mission.id == mission_id))).scalar_one()

    async def tasks(self, mission_id: str) -> list[Task]:
        async with self.db.session() as s:
            return list(
                (
                    await s.execute(
                        select(Task).where(Task.mission_id == mission_id).order_by(Task.created_at, Task.key)
                    )
                ).scalars()
            )

    def context(self, mission: Mission, task_id: str | None, agent: str) -> ToolContext:
        root = Path(self.s.data_dir)
        return ToolContext(
            mission.id,
            task_id,
            mission.owner_id,
            agent,
            root / "workspaces" / mission.id,
            root / "git" / mission.id,
            self.s,
            self.db,
            self,
        )

    # -- planning -------------------------------------------------------------------------------

    async def _plan(self, m: Mission) -> None:
        async with self.db.session() as s:
            row = await s.get(Mission, m.id)
            assert row
            row.status, row.started_at = M.PLANNING, row.started_at or now()
            owner = await s.get(User, m.owner_id)
            await s.commit()
        await self.bus.emit(m.id, "mission.planning", "Commander is analysing the mission", agent="commander")
        lessons, method = await self.memory.recall(
            m.owner_id, m.objective, layers=["lesson", "mission", "knowledge"], limit=4
        )
        await self.bus.emit(
            m.id,
            "memory.recalled",
            f"{len(lessons)} relevant memories found",
            agent="evolve",
            data={"method": method, "memories": lessons},
        )
        if lessons:
            await self.synapse.send(
                m.id,
                AgentMessage(
                    sender="evolve",
                    recipient="commander",
                    kind="lessons",
                    body={"summary": f"{len(lessons)} memories", "ids": [x["id"] for x in lessons]},
                ),
            )
        plan, notes = await self.commander.plan(m, lessons, str((owner.preferences if owner else {}).get("notes", "")))
        for n in notes:
            await self.bus.emit(m.id, "plan.policy", n, agent="commander")
        await self.install_plan(m.id, plan, bool(m.options.get("approve_plan")))

    async def install_plan(self, mission_id: str, plan: Plan, ask: bool, pinned: str | None = None) -> None:
        async with self.db.session() as s:
            m = await s.get(Mission, mission_id, with_for_update=True)
            assert m
            m.plan = plan.model_dump()
            m.title = plan.title
            base = now()
            for i, t in enumerate(plan.tasks):
                s.add(
                    Task(
                        mission_id=mission_id,
                        key=t.key,
                        title=t.title,
                        description=t.description,
                        capability=t.capability,
                        mode=t.mode,
                        priority=t.priority,
                        depends_on=t.depends_on,
                        acceptance=t.acceptance_criteria,
                        pinned_agent=pinned,
                        created_at=base + timedelta(microseconds=i),
                    )
                )
            if ask:
                m.status = M.AWAITING_APPROVAL
                s.add(
                    Approval(
                        mission_id=mission_id,
                        agent="commander",
                        kind="plan",
                        action={"tasks": len(plan.tasks)},
                        reason="You asked to review the plan before it runs",
                    )
                )
            else:
                m.status = M.RUNNING
            await s.commit()
        await self.bus.emit(
            mission_id,
            "plan.created",
            f"{len(plan.tasks)} tasks planned ({plan.complexity})",
            agent="commander",
            data={
                "tasks": [
                    {"key": t.key, "title": t.title, "capability": t.capability, "depends_on": t.depends_on}
                    for t in plan.tasks
                ]
            },
        )
        if ask:
            await self.bus.emit(
                mission_id,
                "approval.requested",
                "The plan is waiting for your approval",
                agent="commander",
                data={"kind": "plan"},
            )

    # -- main loop ------------------------------------------------------------------------------

    async def _run(self, mission_id: str) -> None:
        m = await self.mission(mission_id)
        if m.status in DONE:
            return
        if m.status in (M.QUEUED, M.PLANNING):
            if not await self.tasks(mission_id):
                await self._plan(m)
            else:
                await self._set_status(mission_id, M.RUNNING)
            m = await self.mission(mission_id)
        if m.status != M.RUNNING:
            return
        await self.bus.emit(mission_id, "mission.running", "Execution started", agent="commander")
        wake = self.wakes.setdefault(mission_id, asyncio.Event())
        active: dict[str, asyncio.Task[None]] = {}
        workers: dict[str, str] = {}
        last = time.monotonic()
        try:
            while True:
                wake.clear()
                for tid in [k for k, v in active.items() if v.done()]:
                    active.pop(tid).result()
                    workers.pop(tid, None)
                m, tasks, wait_s = await self._advance(mission_id, time.monotonic() - last)
                last = time.monotonic()
                if m.status != M.RUNNING:
                    break
                if m.active_seconds > self.s.max_mission_seconds:
                    raise BudgetExceeded(f"Mission exceeded {self.s.max_mission_seconds} seconds of execution")
                busy_caps = {t.capability for t in tasks if t.id in active}
                ready = sorted(
                    (t for t in tasks if t.status == S.READY and t.id not in active),
                    key=lambda t: (-t.priority, t.created_at),
                )
                for t in ready:
                    if len(active) >= self.s.max_parallel_tasks:
                        break
                    if t.capability in EXCLUSIVE and t.capability in busy_caps:
                        continue
                    chosen = await self._assign(m, t, workers)
                    if not chosen:
                        wait_s = 0.0
                        continue
                    cand, worker = chosen
                    workers[t.id] = worker
                    busy_caps.add(t.capability)
                    active[t.id] = asyncio.create_task(self._execute(m, t.id, cand, wake))
                if not active and wait_s is None:
                    if any(t.status == S.WAITING for t in tasks):
                        wait_s = 30
                    elif not any(t.status == S.READY for t in tasks):
                        await self._finish(mission_id)
                        return
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(5 if wait_s is None else min(5, wait_s + 0.01)):
                        await wake.wait()
            # Paused: steps notice and checkpoint themselves. Cancelled: stop now.
            if m.status == M.CANCELLED:
                for a in active.values():
                    a.cancel()
            await asyncio.gather(*active.values(), return_exceptions=True)
        finally:
            for a in active.values():
                a.cancel()
            await asyncio.gather(*active.values(), return_exceptions=True)

    async def _advance(self, mission_id: str, elapsed: float) -> tuple[Mission, list[Task], float | None]:
        """Promote tasks whose retry delay or dependencies are satisfied. Returns the next retry delay, if any."""
        events: list[tuple[str, str, str]] = []
        wait: float | None = None
        async with self.db.session() as s:
            m = await s.get(Mission, mission_id, with_for_update=True)
            assert m
            m.active_seconds += elapsed
            tasks = list(
                (
                    await s.execute(
                        select(Task).where(Task.mission_id == mission_id).order_by(Task.created_at).with_for_update()
                    )
                ).scalars()
            )
            by_key = {t.key: t for t in tasks}
            for _ in tasks:
                changed = False
                for t in tasks:
                    if t.status == S.RETRYING:
                        left = (t.not_before - now()).total_seconds() if t.not_before else 0
                        if left <= 0:
                            transition(t, S.READY)
                            changed = True
                        else:
                            wait = left if wait is None else min(wait, left)
                    elif t.status in (S.PENDING, S.BLOCKED):
                        d = dependency_state(t, by_key)
                        if d == "ready":
                            transition(t, S.READY)
                            events.append(("task.ready", f"{t.key} is ready", t.id))
                            changed = True
                        elif d == "blocked" and t.status == S.PENDING:
                            transition(t, S.BLOCKED)
                            events.append(("task.blocked", f"{t.key} is blocked by a failed dependency", t.id))
                            changed = True
                        elif d == "wait" and t.status == S.BLOCKED:
                            transition(t, S.PENDING)
                            changed = True
                if not changed:
                    break
            await s.commit()
        for type_, msg, tid in events:
            await self.bus.emit(mission_id, type_, msg, agent="commander", task_id=tid)
        return m, tasks, wait

    async def _assign(self, m: Mission, t: Task, workers: dict[str, str]) -> tuple[Candidate, str] | None:
        """Pick an agent. If the best one is busy, start another worker of it within the configured limit."""
        load = Counter(w.split("#")[0] for w in workers.values())
        try:
            keep = t.agent if t.checkpoint.get("stage") or t.checkpoint.get("step") else None
            c = await self.directory.select(m.owner_id, t.capability, load, t.excluded_agents, t.pinned_agent or keep)
        except NexusError as e:
            async with self.db.session() as s:
                row = await s.get(Task, t.id, with_for_update=True)
                assert row
                transition(row, S.FAILED)
                row.error, row.dead_letter = str(e), True
                await s.commit()
            await self.bus.emit(
                m.id, "task.dead_letter", f"{t.key}: {e}", agent="commander", task_id=t.id, data={"kind": e.kind}
            )
            return None
        if load[c.spec.id] >= self.s.max_workers_per_agent:
            return None
        n = next(i for i in range(1, 99) if f"{c.spec.id}#{i}" not in workers.values())
        worker = f"{c.spec.id}#{n}"
        if n > 1:
            await self.bus.emit(
                m.id,
                "agent.spawned",
                f"Started worker {n} of {c.spec.name}: {t.key} can run in parallel",
                agent=c.spec.id,
                task_id=t.id,
                data={"worker": worker},
            )
        async with self.db.session() as s:
            row = await s.get(Task, t.id, with_for_update=True)
            if not row or row.status != S.READY:
                return None
            changed = row.agent != c.spec.id
            if changed and row.agent:
                row.checkpoint = {k: v for k, v in row.checkpoint.items() if k in ("feedback", "previous_report")}
            transition(row, S.RUNNING)
            row.agent, row.worker = c.spec.id, worker
            if not row.checkpoint.get("step") and not row.checkpoint.get("stage"):
                row.attempts += 1
            await s.commit()
            attempt = row.attempts
        await self.bus.emit(
            m.id,
            "task.assigned",
            f"{t.key} assigned to {c.spec.name} (attempt {attempt})",
            agent=c.spec.id,
            task_id=t.id,
            data={
                "worker": worker,
                "score": c.score,
                "proficiency": c.proficiency,
                "reliability": c.reliability,
                "load": c.load,
                "pinned": bool(t.pinned_agent),
                "attempt": attempt,
                "capability": t.capability,
            },
        )
        return c, worker

    async def _execute(self, m: Mission, task_id: str, cand: Candidate, wake: asyncio.Event) -> None:
        try:
            await self._attempt(m, task_id, cand)
        except asyncio.CancelledError:
            raise
        except Interrupted:
            await self._to(task_id, S.READY)
            await self.bus.emit(m.id, "task.paused", "Checkpoint saved", agent=cand.spec.id, task_id=task_id)
        except ApprovalRequired:
            await self._to(task_id, S.WAITING)
        except NexusError as e:
            await self._recover(m, task_id, e)
        except Exception as e:
            log.exception("task %s crashed", task_id)
            await self._recover(m, task_id, NexusError(f"{type(e).__name__}: {e}"[:400]))
        finally:
            wake.set()

    async def _to(self, task_id: str, status: S) -> Task:
        async with self.db.session() as s:
            t = await s.get(Task, task_id, with_for_update=True)
            assert t
            transition(t, status)
            await s.commit()
            return t

    async def _attempt(self, m: Mission, task_id: str, cand: Candidate) -> None:
        tasks = await self.tasks(m.id)
        t = next(x for x in tasks if x.id == task_id)
        upstream = [x for x in tasks if x.key in t.depends_on]
        ctx = self.context(m, t.id, cand.spec.id)
        if t.checkpoint.get("stage") != "verify":
            conflicts: list[dict] = t.checkpoint.get("conflicts") or []
            if not t.checkpoint.get("step"):
                await self.synapse.send(
                    m.id,
                    AgentMessage(
                        sender="commander",
                        recipient=cand.spec.id,
                        kind="assignment",
                        body={"title": t.title, "task": t.key, "acceptance": t.acceptance},
                    ),
                    t.id,
                )
                for u in upstream:
                    if u.agent and u.status == S.COMPLETED:
                        await self.synapse.send(
                            m.id,
                            AgentMessage(
                                sender=u.agent,
                                recipient=cand.spec.id,
                                kind="handoff",
                                body={k: u.output.get(k) for k in ("summary", "findings", "files", "limitations")}
                                | {"task": u.key},
                            ),
                            t.id,
                        )
                if "conflicts" not in t.checkpoint and t.mode == "solo":
                    conflicts = await self.synapse.detect_conflicts(m, t, upstream)
                    await self.runtime.save_checkpoint(t.id, {"conflicts": conflicts})
            out = await self.runtime.run(m, t, cand.spec, upstream, conflicts, ctx)
            doc = {**out.model_dump(), "tool_evidence": await self._tool_evidence(t.id)}
            async with self.db.session() as s:
                row = await s.get(Task, t.id, with_for_update=True)
                assert row
                row.output = doc
                row.checkpoint = {**row.checkpoint, "stage": "verify"}
                await s.commit()
            if out.report.strip():
                await record_artifact(ctx, f"reports/{t.key}.md", f"# {t.title}\n\n{out.report}\n")
            await self.synapse.send(
                m.id,
                AgentMessage(
                    sender=cand.spec.id,
                    recipient="veritas",
                    kind="submission",
                    body={"summary": out.summary, "files": out.files},
                ),
                t.id,
            )
        t = await self._to(t.id, S.VERIFYING)
        await self.bus.emit(m.id, "task.verifying", f"Veritas is checking {t.key}", agent="veritas", task_id=t.id)
        v = await self.veritas.verify(m, t, upstream, self.context(m, t.id, "veritas"))
        await self.synapse.send(
            m.id,
            AgentMessage(
                sender="veritas",
                recipient=cand.spec.id,
                kind="verdict",
                body={"summary": f"{v.verdict}: {v.summary}", "score": v.score},
            ),
            t.id,
        )
        if v.verdict != "ACCEPTED":
            raise VerificationRejected(v.summary)
        await self._to(t.id, S.COMPLETED)
        await self.bus.emit(
            m.id,
            "task.completed",
            f"{t.key} completed and verified",
            agent=cand.spec.id,
            task_id=t.id,
            data={"attempts": t.attempts, "score": v.score},
        )

    async def _tool_evidence(self, task_id: str) -> list[str]:
        from nexus.models import ToolCall

        async with self.db.session() as s:
            rows = (
                await s.execute(
                    select(ToolCall)
                    .where(ToolCall.task_id == task_id, ToolCall.agent != "veritas")
                    .order_by(ToolCall.created_at.desc())
                    .limit(8)
                )
            ).scalars()
            return [f"{r.tool} -> {r.status}: {str(r.output or r.error)[:220]}" for r in rows][::-1]

    async def _recover(self, m: Mission, task_id: str, err: NexusError) -> None:
        async with self.db.session() as s:
            t = await s.get(Task, task_id, with_for_update=True)
            assert t
            transition(t, S.FAILED)
            t.error = str(err)[:2000]
            specs = await self.directory.available(m.owner_id)
            others = [
                a
                for a, sp in specs.items()
                if sp.capabilities.get(t.capability, 0) > 0 and a != t.agent and a not in t.excluded_agents
            ]
            alt = bool(others) and not t.pinned_agent and t.mode == "solo"
            d = decide(err, t.attempts, self.s.max_attempts, alt, self.s.backoff_base_s, self.s.backoff_max_s)
            keep = {k: v for k, v in t.checkpoint.items() if k in ("feedback", "previous_report", "conflicts")}
            if t.checkpoint.get("stage") == "verify" and err.kind != "verification_rejected":
                # The work itself is done; only the check has to run again.
                keep["stage"] = "verify"
                t.attempts += 1
            elif err.kind in ("verification_rejected", "step_limit", "invalid_output"):
                keep["feedback"] = [*keep.get("feedback", []), str(err)[:900]]
                if t.output.get("report") and err.kind == "verification_rejected":
                    keep["previous_report"] = t.output["report"]
            failed_agent, failed_model = t.agent, t.checkpoint.get("model")
            if d.fallback_model:
                spec = specs.get(t.agent or "")
                primary = failed_model or (self.directory.model_for(spec) if spec else self.s.default_model)
                fb = await self.gateway.fallback_for(primary)
                if fb:
                    keep["model"] = fb
            t.checkpoint = keep
            if d.action == "dead_letter":
                t.dead_letter = True
            else:
                transition(t, S.RETRYING)
                t.not_before = now() + timedelta(seconds=d.delay_s)
                if d.action == "reassign" and failed_agent:
                    t.excluded_agents = [*t.excluded_agents, failed_agent]
            await s.commit()
        await self.bus.emit(
            m.id,
            "task.failed",
            f"{t.key} failed: {t.error[:400]}",
            agent=failed_agent,
            task_id=t.id,
            data={"kind": err.kind, "attempt": t.attempts},
        )
        await self.bus.emit(
            m.id,
            "recovery.decided",
            f"{t.key}: {d.action.replace('_', ' ')} - {d.reason}",
            agent="commander",
            task_id=t.id,
            data={
                "action": d.action,
                "kind": err.kind,
                "error": t.error,
                "delay_s": d.delay_s,
                "attempt": t.attempts,
                "model": keep.get("model"),
                "injected": "[injected fault]" in t.error,
            },
        )
        if d.action == "dead_letter":
            await self.bus.emit(
                m.id,
                "task.dead_letter",
                f"{t.key} moved to the dead letter queue",
                agent="commander",
                task_id=t.id,
                data={"kind": err.kind},
            )
            if err.kind != "budget_exceeded":
                await self._adapt(m, t)

    async def _adapt(self, m: Mission, failed: Task) -> None:
        """Commander decides what a permanent failure means for the rest of the plan."""
        tasks = await self.tasks(m.id)
        dependents = [t for t in tasks if failed.key in t.depends_on and t.status not in TERMINAL]
        if not dependents:
            return
        try:
            r = await self.commander.replan(m, failed, dependents)
        except NexusError as e:
            await self.bus.emit(
                m.id, "plan.adapt_failed", f"No replan was possible: {e}", agent="commander", task_id=failed.id
            )
            return
        choice = r.decision
        # A replacement of a replacement would allow an endless loop.
        if choice == "replace" and (
            failed.replaces or len(tasks) >= self.s.max_tasks_per_mission or len(r.description) < 10
        ):
            choice = "proceed_with_gap"
        final_only = all(d.capability == "synthesis" for d in dependents)
        if choice == "block" and final_only:
            choice = "proceed_with_gap"
        new_key = None
        async with self.db.session() as s:
            # Two tasks can fail together, so new keys are handed out one mission at a time.
            await s.get(Mission, m.id, with_for_update=True)
            f = await s.get(Task, failed.id, with_for_update=True)
            assert f
            if choice == "proceed_with_gap":
                f.gap_accepted = True
            elif choice == "replace":
                keys = (await s.execute(select(Task.key).where(Task.mission_id == m.id))).scalars()
                new_key = f"T{max(int(k[1:]) for k in keys) + 1}"
                s.add(
                    Task(
                        mission_id=m.id,
                        key=new_key,
                        title=(r.title or failed.title)[:200],
                        description=r.description,
                        capability=failed.capability,
                        depends_on=failed.depends_on,
                        priority=failed.priority,
                        acceptance=r.acceptance_criteria or failed.acceptance,
                        replaces=failed.id,
                    )
                )
                for d in dependents:
                    row = await s.get(Task, d.id, with_for_update=True)
                    assert row
                    row.depends_on = [new_key if k == failed.key else k for k in row.depends_on]
            await s.commit()
        text = {
            "proceed_with_gap": f"Dependent work continues without {failed.key}; the gap will be reported",
            "replace": f"{failed.key} is replaced by {new_key}: {r.title}",
            "block": f"Work that needs {failed.key} is blocked",
        }[choice]
        await self.bus.emit(
            m.id,
            "plan.adapted",
            text,
            agent="commander",
            task_id=failed.id,
            data={"decision": choice, "reason": r.reason, "new_task": new_key},
        )

    # -- completion -----------------------------------------------------------------------------

    async def _finish(self, mission_id: str) -> None:
        m = await self.mission(mission_id)
        audit = await build_audit(self.db, m)
        tasks = await self.tasks(mission_id)
        live = [t for t in tasks if t.status != S.CANCELLED]
        done = [t for t in live if t.status == S.COMPLETED]
        status = M.COMPLETED if live and len(done) == len(live) else M.PARTIAL if done else M.FAILED
        md = final_report(m, tasks, audit, status)
        await record_artifact(self.context(m, None, "commander"), "FINAL_REPORT.md", md)
        try:
            await self.memory.learn(m)
        except Exception as e:
            log.exception("learning failed")
            await self.bus.emit(
                mission_id, "memory.failed", f"Memory was not stored: {type(e).__name__}", agent="evolve"
            )
        async with self.db.session() as s:
            row = await s.get(Mission, mission_id, with_for_update=True)
            assert row
            if row.status != M.RUNNING:
                return
            row.status, row.audit, row.finished_at = status, audit, now()
            if status == M.FAILED:
                row.error = "No task produced a verified result"
            test = row.options.get("agent_test")
            if test:
                t = live[0] if live else None
                await s.execute(
                    update(CustomAgent)
                    .where(CustomAgent.id == test)
                    .values(
                        last_test={
                            "mission_id": mission_id,
                            "passed": status == M.COMPLETED,
                            "at": now().isoformat(),
                            "detail": "Verified by Veritas"
                            if status == M.COMPLETED
                            else ((t.error if t else None) or "Not verified"),
                        }
                    )
                )
            await s.commit()
        await self.bus.emit(
            mission_id,
            {M.COMPLETED: "mission.completed", M.PARTIAL: "mission.partial"}.get(status, "mission.failed"),
            f"{len(done)} of {len(live)} tasks completed and verified",
            agent="commander",
            data={"completed": len(done), "total": len(live)},
        )

    async def _set_status(self, mission_id: str, status: M) -> None:
        async with self.db.session() as s:
            await s.execute(update(Mission).where(Mission.id == mission_id).values(status=status))
            await s.commit()

    # -- controls -------------------------------------------------------------------------------

    async def pause(self, mission_id: str) -> None:
        await self._control(
            mission_id, {M.RUNNING}, M.PAUSED, "mission.paused", "Paused; running steps save a checkpoint"
        )

    async def resume(self, mission_id: str) -> None:
        cur = self.runners.get(mission_id)
        await self._control(mission_id, {M.PAUSED}, M.RUNNING, "mission.resumed", "Resumed from saved checkpoints")
        if cur and not cur.done():
            # The previous loop may still be draining; start again once it has.
            cur.add_done_callback(lambda _: self.launch(mission_id))
        self.launch(mission_id)

    async def cancel(self, mission_id: str) -> None:
        await self._control(
            mission_id,
            {*LIVE, M.PAUSED, M.AWAITING_APPROVAL},
            M.CANCELLED,
            "mission.cancelled",
            "Cancelled by the user",
        )
        r = self.runners.get(mission_id)
        if r:
            r.cancel()
            await asyncio.gather(r, return_exceptions=True)
        async with self.db.session() as s:
            for t in (await s.execute(select(Task).where(Task.mission_id == mission_id))).scalars():
                if t.status not in TERMINAL:
                    transition(t, S.CANCELLED)
            await s.execute(
                update(Approval)
                .where(Approval.mission_id == mission_id, Approval.status == "PENDING")
                .values(status="CANCELLED")
            )
            m = await s.get(Mission, mission_id)
            assert m
            m.finished_at = now()
            await s.commit()
        m = await self.mission(mission_id)
        audit = await build_audit(self.db, m)
        async with self.db.session() as s:
            await s.execute(update(Mission).where(Mission.id == mission_id).values(audit=audit))
            await s.commit()

    async def _control(self, mission_id: str, allowed: set, to: M, event: str, msg: str) -> None:
        async with self.db.session() as s:
            m = await s.get(Mission, mission_id, with_for_update=True)
            if not m or m.status not in allowed:
                raise ValueError(f"A mission that is {m.status if m else 'missing'} cannot become {to}")
            m.status = to
            await s.commit()
        await self.bus.emit(mission_id, event, msg, agent="commander")
        self.wake(mission_id)

    async def decide_approval(self, approval_id: str, user_id: str, approve: bool, note: str | None) -> Approval:
        async with self.db.session() as s:
            a = await s.get(Approval, approval_id, with_for_update=True)
            if not a or a.status != "PENDING":
                raise ValueError("This approval has already been decided")
            a.status, a.note, a.decided_by, a.decided_at = "APPROVED" if approve else "REJECTED", note, user_id, now()
            m = await s.get(Mission, a.mission_id, with_for_update=True)
            assert m
            if a.kind == "plan" and approve:
                m.status = M.RUNNING
            if a.kind == "tool" and a.task_id:
                t = await s.get(Task, a.task_id, with_for_update=True)
                if t and t.status == S.WAITING:
                    transition(t, S.READY)
            await s.commit()
            status = m.status
        await self.bus.emit(
            a.mission_id,
            "approval.decided",
            f"{a.kind.title()} {a.status.lower()}" + (f": {note}" if note else ""),
            agent="sentinel",
            task_id=a.task_id,
            data={"approval_id": a.id, "status": a.status},
        )
        if a.kind == "plan" and not approve:
            await self.cancel(a.mission_id)
        elif status == M.RUNNING:
            self.launch(a.mission_id)
        return a

    async def retry_task(self, mission_id: str, task_id: str, agent: str | None, note: str | None) -> None:
        """Take a task out of the dead letter queue, or hand it to another agent."""
        async with self.db.session() as s:
            m = await s.get(Mission, mission_id, with_for_update=True)
            t = await s.get(Task, task_id, with_for_update=True)
            if not m or not t or t.mission_id != mission_id:
                raise ValueError("Task not found")
            if t.status in (S.COMPLETED, S.CANCELLED, S.RUNNING, S.VERIFYING):
                raise ValueError(f"A task that is {t.status} cannot be restarted")
            if t.status == S.WAITING:
                raise ValueError("Decide the pending approval first")
            if t.status in (S.FAILED, S.RETRYING):
                transition(t, S.READY)
                t.attempts, t.dead_letter, t.gap_accepted, t.excluded_agents, t.not_before = 0, False, False, [], None
                fb = t.checkpoint.get("feedback", [])
                t.checkpoint = {"feedback": [*fb, note] if note else fb}
            if agent:
                t.pinned_agent = agent
            siblings = list((await s.execute(select(Task).where(Task.mission_id == mission_id))).scalars())
            top = max(int(x.key[1:]) for x in siblings)
            for d in siblings:
                # A report written without this result is produced again; the first version stays on record.
                if t.key in d.depends_on and d.capability == "synthesis" and d.status == S.COMPLETED:
                    top += 1
                    s.add(
                        Task(
                            mission_id=mission_id,
                            key=f"T{top}",
                            title=d.title,
                            description=d.description,
                            capability=d.capability,
                            depends_on=d.depends_on,
                            acceptance=d.acceptance,
                            priority=d.priority,
                            replaces=d.id,
                        )
                    )
            restart = m.status in (M.PARTIAL, M.FAILED)
            if restart:
                m.status, m.error, m.finished_at = M.RUNNING, None, None
            await s.commit()
            status = m.status
        await self.bus.emit(
            mission_id,
            "task.requeued",
            f"{t.key} requeued by the user" + (f" for {agent}" if agent else ""),
            agent="commander",
            task_id=task_id,
            data={"agent": agent},
        )
        if status == M.RUNNING:
            self.launch(mission_id)
