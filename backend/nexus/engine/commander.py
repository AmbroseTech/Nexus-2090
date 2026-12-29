from nexus.agents.directory import Directory
from nexus.agents.specs import BUILTIN, CAPABILITIES
from nexus.config import Settings
from nexus.engine.contracts import Plan, PlanTask, Replan, llm_schema
from nexus.engine.events import EventBus
from nexus.engine.graph import ancestors, check_graph
from nexus.llm.gateway import Gateway
from nexus.models import Mission, Task


def validate_plan(plan: Plan, max_tasks: int) -> None:
    if len(plan.tasks) > max_tasks:
        raise ValueError(f"{len(plan.tasks)} tasks planned; the limit is {max_tasks}")
    check_graph(plan.tasks)


def enforce_policy(plan: Plan) -> list[str]:
    """Structural guarantees that must hold whatever the model proposed. Returns what was changed."""
    notes: list[str] = []
    used = {int(t.key[1:]) for t in plan.tasks}

    def new_key() -> str:
        n = max(used) + 1
        used.add(n)
        return f"T{n}"

    code = [t for t in plan.tasks if t.capability == "engineering"]
    if code:
        reviews = [t for t in plan.tasks if t.capability == "security_review"]
        if not reviews:
            t = PlanTask(
                key=new_key(),
                title="Review the security of the implementation",
                capability="security_review",
                description="Scan and read the code produced in this mission. Report issues with severity and fixes.",
                depends_on=[t.key for t in code],
                acceptance_criteria=[
                    "States what was scanned and lists every high severity issue, or says none were found"
                ],
            )
            plan.tasks.append(t)
            notes.append(f"Added {t.key}: code must have a security review")
        else:
            for r in reviews:
                for c in code:
                    if c.key not in ancestors(plan.tasks, r.key) and r.key not in ancestors(plan.tasks, c.key):
                        r.depends_on.append(c.key)
                        notes.append(f"{r.key} now waits for {c.key}: a review needs the code")
    finals = [t for t in plan.tasks if t.capability == "synthesis"]
    if len(plan.tasks) > 1:
        if not finals:
            t = PlanTask(
                key=new_key(),
                title="Integrate results into the final report",
                capability="synthesis",
                description="Combine the results of all tasks into one report that answers the mission objective.",
                acceptance_criteria=["Answers the mission objective", "States limitations or missing work"],
            )
            plan.tasks.append(t)
            finals = [t]
            notes.append(f"Added {t.key}: the mission needs one consolidated result")
        last = finals[-1]
        below = {k.key for k in plan.tasks if last.key in ancestors(plan.tasks, k.key)}
        missing = [
            t.key
            for t in plan.tasks
            if t.key != last.key and t.key not in below and t.key not in ancestors(plan.tasks, last.key)
        ]
        if missing:
            last.depends_on += missing
            notes.append(f"{last.key} now waits for {', '.join(missing)}: the final report covers every task")
    check_graph(plan.tasks)
    return notes


class Commander:
    def __init__(self, settings: Settings, gateway: Gateway, bus: EventBus, directory: Directory):
        self.s, self.gateway, self.bus, self.directory = settings, gateway, bus, directory
        self.model = directory.model_for(BUILTIN["commander"])

    async def plan(self, mission: Mission, lessons: list[dict], preferences: str) -> tuple[Plan, list[str]]:
        caps = "\n".join(f"- {k}: {v}" for k, v in CAPABILITIES.items())
        limit = min(self.s.max_tasks_per_mission - 2, 9)
        system = (
            f"{BUILTIN['commander'].instructions}\n\nBreak the mission into 1 to {limit} tasks. Each task goes to one "
            f"specialist and has exactly one capability:\n{caps}\n\n"
            "Rules:\n"
            "- keys are T1, T2, T3...\n"
            "- depends_on lists only tasks whose results are really needed. Tasks that can run at the same time must "
            "not depend on each other. Split broad research into separate parallel research tasks.\n"
            "- each task description is specific to this mission and says what to deliver.\n"
            "- Example shape: T1, T2 and T3 research different questions with depends_on []; T4 strategy depends on "
            "T1, T2, T3; T5 architecture depends on T4; T6 engineering depends on T5; the last task depends on the rest.\n"
            "- tests belong to the engineering task that writes the code, never to a separate task.\n"
            "- plan at most one final report, with capability synthesis.\n"
            "- 2 or 3 acceptance criteria per task. Each must be checkable by reading the result. No word counts.\n"
            "- engineering tasks produce small, self-contained code plus tests, not a whole platform. Usually one is enough.\n"
            '- mode is "debate" only for one hard choice between options, otherwise "solo".\n'
            "- only include work the mission asks for. A simple question needs one task."
        )
        user = f"MISSION:\n{mission.objective}"
        if mission.context:
            user += "\n\nADDED CONTEXT:\n" + "\n".join(f"- {c}" for c in mission.context)
        if preferences:
            user += f"\n\nUSER PREFERENCES:\n{preferences[:800]}"
        if lessons:
            user += "\n\nLESSONS FROM EARLIER MISSIONS (use only if relevant):\n" + "\n".join(
                f"- {m['content'][:300]}" for m in lessons
            )
        plan = await self.gateway.structured(
            Plan,
            self.model,
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            schema=llm_schema(Plan),
            validate=lambda p: validate_plan(p, self.s.max_tasks_per_mission - 2),
            agent="commander",
            purpose="plan",
            mission_id=mission.id,
            max_tokens=3000,
        )
        return plan, enforce_policy(plan)

    async def replan(self, mission: Mission, failed: Task, dependents: list[Task]) -> Replan:
        waiting = "\n".join(f"- {t.key} {t.title}" for t in dependents) or "- none"
        return await self.gateway.structured(
            Replan,
            self.model,
            [
                {
                    "role": "system",
                    "content": BUILTIN["commander"].instructions + " A task has failed for good. Choose one decision:\n"
                    "- replace: a simpler or different task could still get the needed result. Give title, description and criteria.\n"
                    "- proceed_with_gap: dependent work is still useful without it. The gap will be reported.\n"
                    "- block: dependent work would be meaningless without it.",
                },
                {
                    "role": "user",
                    "content": f"MISSION: {mission.objective[:1500]}\n\nFAILED TASK {failed.key} ({failed.capability}): {failed.title}\n"
                    f"{failed.description[:800]}\nLAST ERROR: {(failed.error or '')[:600]}\n\nWAITING ON IT:\n{waiting}",
                },
            ],
            schema=llm_schema(Replan),
            agent="commander",
            purpose="replan",
            mission_id=mission.id,
            task_id=failed.id,
            max_tokens=700,
        )
