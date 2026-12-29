from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import case, func, or_, select

from nexus.agents.specs import BUILTIN, AgentSpec
from nexus.config import Settings
from nexus.db import Database
from nexus.errors import NoAgentAvailable
from nexus.models import CustomAgent, Mission, Verification


@dataclass(frozen=True)
class Performance:
    accepted: int = 0
    reviewed: int = 0

    @property
    def reliability(self) -> float:
        """Verified acceptance rate, smoothed so a new agent starts at 0.75 and few samples move it slowly."""
        return (self.accepted + 3) / (self.reviewed + 4)


@dataclass(frozen=True)
class Candidate:
    spec: AgentSpec
    score: float
    proficiency: float
    reliability: float
    load: int


def rank(
    specs: Iterable[AgentSpec],
    capability: str,
    performance: dict[str, Performance],
    load: dict[str, int],
    excluded: Iterable[str] = (),
) -> list[Candidate]:
    """Capability fit times verified reliability, minus current load. Speed is deliberately not a factor."""
    out = []
    for s in specs:
        fit = s.capabilities.get(capability, 0)
        if fit <= 0 or s.id in excluded:
            continue
        rel = performance.get(s.id, Performance()).reliability
        n = load.get(s.id, 0)
        out.append(Candidate(s, round(fit * (0.4 + 0.6 * rel) - 0.1 * n, 4), fit, round(rel, 3), n))
    return sorted(out, key=lambda c: (-c.score, c.spec.id))


def to_spec(a: CustomAgent) -> AgentSpec:
    return AgentSpec(
        a.id,
        a.name,
        "Custom specialist",
        a.role,
        a.instructions,
        {c: 0.95 for c in a.capabilities},
        list(a.tools),
        model=a.model,
        builtin=False,
    )


class Directory:
    def __init__(self, db: Database, settings: Settings):
        self.db = db
        self.s = settings

    async def available(self, owner_id: str, include: str | None = None) -> dict[str, AgentSpec]:
        async with self.db.session() as s:
            rows = (
                await s.execute(
                    select(CustomAgent).where(
                        or_(CustomAgent.owner_id == owner_id, CustomAgent.shared.is_(True)),
                        or_(CustomAgent.enabled.is_(True), CustomAgent.id == include),
                    )
                )
            ).scalars()
            return BUILTIN | {a.id: to_spec(a) for a in rows}

    async def performance(self, owner_id: str) -> dict[str, Performance]:
        async with self.db.session() as s:
            rows = await s.execute(
                select(
                    Verification.agent,
                    func.sum(case((Verification.verdict == "ACCEPTED", 1), else_=0)),
                    func.count(),
                )
                .join(Mission, Mission.id == Verification.mission_id)
                .where(Mission.owner_id == owner_id)
                .group_by(Verification.agent)
            )
            return {a: Performance(int(ok), n) for a, ok, n in rows}

    async def select(
        self, owner_id: str, capability: str, load: dict[str, int], excluded: list[str], pinned: str | None
    ) -> Candidate:
        specs = await self.available(owner_id, include=pinned)
        perf = await self.performance(owner_id)
        if pinned:
            if pinned not in specs:
                raise NoAgentAvailable(f"Assigned agent '{pinned}' no longer exists")
            sp = specs[pinned]
            fit = sp.capabilities.get(capability, 0.0)
            return Candidate(sp, 1.0, fit, perf.get(pinned, Performance()).reliability, load.get(pinned, 0))
        ranked = rank(specs.values(), capability, perf, load, excluded)
        if not ranked:
            raise NoAgentAvailable(f"No agent can take '{capability}' work")
        return ranked[0]

    def model_for(self, spec: AgentSpec) -> str:
        return spec.model or (self.s.code_model if spec.model_kind == "code" else self.s.default_model)
