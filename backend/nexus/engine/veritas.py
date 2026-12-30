import os
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from sqlalchemy import select

from nexus.agents.directory import Directory
from nexus.agents.specs import BUILTIN
from nexus.db import Database
from nexus.engine.contracts import Review, llm_schema
from nexus.engine.events import EventBus
from nexus.errors import NexusError, ToolFailure
from nexus.llm.gateway import Gateway
from nexus.models import Mission, Source, Task, Verification
from nexus.security import workspace_file, wrap_untrusted
from nexus.tools import registry
from nexus.tools.base import ToolContext

CITE = re.compile(r"\bS\d{1,3}\b")
FIGURE = re.compile(
    r"(?:[$€£]\s?\d[\d,.]*\s?(?:million|billion|trillion|[mbk]n?\b)?|\d[\d,.]*\s?(?:%|percent|million|billion|trillion))",
    re.I,
)


def norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def quote_found(quote: str, text: str) -> bool:
    """A quote counts only if it really occurs in the text. Punctuation and case are ignored."""
    q = norm(quote)
    return len(q) >= 8 and q in norm(text)


def unsupported_figures(report: str, evidence: str) -> list[str]:
    """Money and percentage figures whose number appears in no source or upstream result."""
    known = {n.replace(",", "").rstrip(".") for n in re.findall(r"\d[\d,.]*", evidence)}
    bad = []
    for m in FIGURE.finditer(report):
        num = re.search(r"\d[\d,.]*", m.group(0))
        if num and num.group(0).replace(",", "").rstrip(".") not in known:
            bad.append(m.group(0).strip())
    return list(dict.fromkeys(bad))


class _Html(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags: list[str] = []
        self.remote: list[str] = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        d = dict(attrs)
        if tag == "script" and (d.get("src") or "").startswith(("http:", "https:", "//")):
            self.remote.append(d["src"] or "")


def check(name: str, ok: bool | None, detail: str, *, hard: bool = True, **extra: Any) -> dict[str, Any]:
    status = "unverified" if ok is None else "pass" if ok else "fail"
    return {"name": name, "status": status, "hard": hard, "detail": detail, **extra}


def verdict(checks: list[dict[str, Any]], threshold: float) -> tuple[bool, float]:
    """Any failed hard check rejects. Otherwise enough acceptance criteria must be met with evidence."""
    crit = [c for c in checks if c["name"] == "criterion"]
    score = sum(c["status"] == "pass" for c in crit) / len(crit) if crit else 1.0
    hard_fail = any(c["hard"] and c["status"] == "fail" for c in checks)
    return not hard_fail and score >= threshold, round(score, 3)


REPRODUCED = ("tests_pass", "scan_reproduced")


class Veritas:
    """Independent verification. Sees the assignment and the deliverable, never the author's reasoning."""

    def __init__(self, db: Database, bus: EventBus, gateway: Gateway, directory: Directory, threshold: float):
        self.db, self.bus, self.gateway, self.directory, self.threshold = db, bus, gateway, directory, threshold
        self.spec = BUILTIN["veritas"]

    async def verify(self, mission: Mission, task: Task, upstream: list[Task], ctx: ToolContext) -> Verification:
        if task.agent == self.spec.id:
            raise ValueError("Veritas cannot verify its own work")
        checks = await self._objective(mission, task, upstream, ctx)
        if not any(c["hard"] and c["status"] == "fail" for c in checks):
            checks += await self._judged(mission, task, ctx, [c["detail"] for c in checks if c["name"] in REPRODUCED])
        ok, score = verdict(checks, self.threshold)
        failed = [c["detail"] for c in checks if c["status"] == "fail"]
        if not ok:
            # Criteria decide the score, so they come first: retry feedback is cut to a fixed length.
            unmet = [c["detail"] for c in checks if c["name"] == "criterion" and c["status"] != "pass"]
            failed = unmet + [d for d in failed if d not in unmet]
        summary = "All required checks passed" if ok and not failed else "; ".join(failed)[:1500] or "Accepted"
        v = Verification(
            mission_id=mission.id,
            task_id=task.id,
            agent=task.agent or "unknown",
            verifier=self.spec.id,
            attempt=task.attempts,
            verdict="ACCEPTED" if ok else "REJECTED",
            score=score,
            checks=checks,
            summary=summary,
        )
        async with self.db.session() as s:
            s.add(v)
            await s.commit()
        await self.bus.emit(
            mission.id,
            "verification.accepted" if ok else "verification.rejected",
            f"{task.key} {v.verdict.lower()}: {summary[:400]}",
            agent="veritas",
            task_id=task.id,
            data={
                "verification_id": v.id,
                "score": score,
                "passed": sum(c["status"] == "pass" for c in checks),
                "total": len(checks),
            },
        )
        return v

    async def _sources(self, mission_id: str) -> dict[str, Source]:
        async with self.db.session() as s:
            rows = (await s.execute(select(Source).where(Source.mission_id == mission_id))).scalars()
            return {r.ref: r for r in rows}

    async def _objective(self, mission: Mission, task: Task, upstream: list[Task], ctx: ToolContext) -> list[dict]:
        out = task.output
        report, files = out.get("report", ""), out.get("files", [])
        sources = await self._sources(mission.id)
        checks = [
            check(
                "deliverable_present",
                len(report.strip()) >= 120 or bool(files),
                f"Report has {len(report)} characters and {len(files)} file(s)",
            )
        ]
        missing = [f for f in files if not workspace_file(ctx.workspace, f)]
        if files:
            checks.append(
                check(
                    "files_exist",
                    not missing,
                    f"Missing files: {', '.join(missing)}" if missing else f"{len(files)} listed file(s) exist",
                )
            )
        cited = set(CITE.findall(report)) | {s for f in out.get("findings", []) for s in f["sources"]}
        fake = sorted(c for c in cited if c not in sources)
        if cited:
            checks.append(
                check(
                    "citations_real",
                    not fake,
                    f"Cited sources that were never retrieved: {', '.join(fake)}"
                    if fake
                    else f"All {len(cited)} cited sources were retrieved in this mission",
                )
            )
        if task.capability == "research":
            real = cited & set(sources)
            checks.append(check("multiple_sources", len(real) >= 2, f"{len(real)} retrieved source(s) cited; 2 needed"))
        if task.capability in ("research", "synthesis"):
            evidence = " ".join(
                [
                    mission.objective,
                    *mission.context,
                    *(s.excerpt + s.title for s in sources.values()),
                    *(str(t.output) for t in upstream),
                ]
            )
            bad = unsupported_figures(report, evidence)
            checks.append(
                check(
                    "figures_supported",
                    not bad,
                    f"Figures found in no source: {', '.join(bad[:8])}"
                    if bad
                    else "Every money or percentage figure appears in the evidence",
                )
            )
        if task.capability == "engineering":
            checks += await self._code(files, ctx)
        if task.capability == "security_review":
            checks += await self._security(report, ctx)
        return checks

    async def _tool(self, ctx: ToolContext, name: str):
        await self.bus.emit(
            ctx.mission_id,
            "tool.started",
            f"veritas runs {name} independently",
            agent="veritas",
            task_id=ctx.task_id,
            data={"tool": name},
        )
        try:
            call, out = await registry.execute(ctx, self.spec.tools, name, {})
        except ToolFailure as e:
            await self.bus.emit(
                ctx.mission_id,
                "tool.failed",
                f"{name}: {e}",
                agent="veritas",
                task_id=ctx.task_id,
                data={"tool": name, "error": str(e)},
            )
            raise
        await self.bus.emit(
            ctx.mission_id,
            "tool.completed",
            f"{name} finished in {call.duration_ms} ms",
            agent="veritas",
            task_id=ctx.task_id,
            data={"tool": name, "call_id": call.id, "duration_ms": call.duration_ms},
        )
        return out

    async def _code(self, files: list[str], ctx: ToolContext) -> list[dict]:
        checks = [
            check(
                "code_delivered",
                any(Path(f).suffix in (".py", ".html", ".js") for f in files),
                "Source files were delivered" if files else "No source files were delivered",
            )
        ]
        for f in files:
            p = workspace_file(ctx.workspace, f)
            if not p:
                continue
            text = p.read_text("utf-8", "replace")
            if p.suffix == ".py":
                try:
                    compile(text, f, "exec", dont_inherit=True)
                    checks.append(check("python_compiles", True, f"{f} compiles"))
                except (SyntaxError, ValueError) as e:
                    checks.append(check("python_compiles", False, f"{f}: {e}"))
            elif p.suffix == ".html":
                h = _Html()
                h.feed(text)
                ok = "body" in h.tags and len(h.tags) > 8 and not h.remote
                why = (
                    f"loads remote scripts: {h.remote[0]}"
                    if h.remote
                    else f"{len(h.tags)} elements"
                    if ok
                    else "has no real page content"
                )
                checks.append(check("page_complete", ok, f"{f} {why}"))
        if any(f.endswith(".py") for f in files):
            tests = [f for f in files if Path(f).name.startswith("test_")]
            if not tests:
                checks.append(check("tests_pass", False, "Python code was delivered without tests"))
            else:
                asserts = sum(
                    p.read_text("utf-8", "replace").count("assert") + p.read_text("utf-8", "replace").count("raises(")
                    for f in tests
                    if (p := workspace_file(ctx.workspace, f))
                )
                checks.append(
                    check("tests_assert", asserts > 0, f"{asserts} assertion(s) in {len(tests)} test file(s)")
                )
                r: Any = await self._tool(ctx, "run_tests")
                tail = "" if r.passed else ": " + r.output[-500:]
                # A task that only adds tests is measured on the code already in the workspace. File names are chosen
                # by the author, so they stay out of this result, which the reviewing model is told to trust.
                own = {os.path.normpath(f) for f in files}
                mine = [n for f, n in r.coverage.items() if f in own]
                measured = mine or list(r.coverage.values())
                scope = "delivered by this task" if mine else "in the whole workspace, none of them from this task"
                ran, total = (sum(n[i] for n in measured) for i in (0, 1))
                cover = (
                    f", {ran * 100 // total}% of lines covered in {len(measured)} Python file(s) {scope}"
                    if total
                    else ""
                )
                checks.append(
                    check(
                        "tests_pass",
                        r.passed,
                        f"Veritas re-ran the tests: {r.tests_passed} passed, {r.tests_failed} failed{cover}{tail}",
                    )
                )
        return checks

    async def _security(self, report: str, ctx: ToolContext) -> list[dict]:
        r: Any = await self._tool(ctx, "security_scan")
        high = [i for i in r.issues if i.severity == "HIGH"]
        hidden = [f"{i.path}:{i.line} {i.detail}" for i in high if Path(i.path).name not in report]
        return [
            check(
                "scan_reproduced",
                not hidden,
                f"High severity issues missing from the review: {'; '.join(hidden[:4])}"
                if hidden
                else f"Independent scan of {r.files_scanned} file(s): {len(high)} high severity, all disclosed",
            )
        ]

    async def _judged(self, mission: Mission, task: Task, ctx: ToolContext, reproduced: list[str]) -> list[dict]:
        out = task.output
        sources = await self._sources(mission.id)
        text = out.get("report", "")
        for f in out.get("files", [])[:6]:
            p = workspace_file(ctx.workspace, f)
            if p:
                text += f"\n\nFILE {f}:\n" + p.read_text("utf-8", "replace")
        shown = text[:11000]
        if out.get("tool_evidence"):
            shown += "\n\nRECORDED TOOL RESULTS:\n" + "\n".join(out["tool_evidence"])[:1500]
        crit = "\n".join(f"{i}. {c}" for i, c in enumerate(task.acceptance))
        claims = [f for f in out.get("findings", []) if any(s in sources for s in f["sources"])][:4]
        claim_text = "\n\n".join(
            f"CLAIM {i}: {c['claim']}\nSOURCE TEXT: "
            + " | ".join(f"{s}: {sources[s].excerpt[:900]}" for s in c["sources"][:2] if s in sources)
            for i, c in enumerate(claims)
        )
        prompt = (
            f"ASSIGNMENT: {task.title}\n{task.description}\n\nACCEPTANCE CRITERIA:\n{crit}\n\n"
            + wrap_untrusted(shown, "deliverable")
            + ("\n\nYOUR OWN RESULTS, from running the work yourself:\n" + "\n".join(reproduced) if reproduced else "")
            + "\n\nFor every criterion give its number, copy one short exact quote (5 to 20 words) from the deliverable "
            "or from your own results that shows it is met, give a short reason, and then decide met true or false. "
            "Simulated, canned or placeholder behaviour does not meet a criterion that asks for the real thing. A test "
            "result or coverage figure needs a recorded result or your own; the author saying so is not enough."
        )
        if claims:
            prompt += (
                "\n\nAlso check each claim against its source text. Copy an exact quote from the SOURCE TEXT that "
                "supports it and set supported. If the source does not say it, supported is false.\n\n"
                + wrap_untrusted(claim_text, "sources")
            )
        messages = [{"role": "system", "content": self.spec.instructions}, {"role": "user", "content": prompt}]

        async def ask() -> Review:
            return await self.gateway.structured(
                Review,
                self.directory.model_for(self.spec),
                messages,
                schema=llm_schema(Review),
                agent="veritas",
                purpose="verify",
                mission_id=mission.id,
                task_id=task.id,
                temperature=0.0,
                max_tokens=1400,
            )

        evidence = "\n".join([shown, *reproduced])
        r = await ask()
        checks = []
        judged = {c.criterion: c for c in r.criteria}
        unquoted = [i for i, c in judged.items() if c.met and not quote_found(c.quote, evidence)]
        if unquoted:
            messages += [
                {"role": "assistant", "content": r.model_dump_json()},
                {
                    "role": "user",
                    "content": f"Your quotes for criteria {', '.join(map(str, unquoted))} are not in the work. "
                    "Judge those criteria again. Copy the quote word for word from the deliverable or your own "
                    "results, not from the criterion. If nothing there shows a criterion is met, met is false.",
                },
            ]
            try:
                judged |= {c.criterion: c for c in (await ask()).criteria if c.criterion in unquoted}
            except NexusError:
                # A pass stands without the second look. A rejection needs it, so only the review is retried.
                proven = sum(c.met and i not in unquoted for i, c in judged.items() if i in range(len(task.acceptance)))
                if proven < self.threshold * len(task.acceptance):
                    raise
        for i, c in enumerate(task.acceptance):
            j = judged.get(i)
            if j is None:
                checks.append(check("criterion", None, f"{c}: not judged", hard=False))
            elif j.met and not quote_found(j.quote, evidence):
                checks.append(
                    check(
                        "criterion",
                        None,
                        f"{c}: the reviewer's quote is not in the deliverable",
                        hard=False,
                        quote=j.quote,
                    )
                )
            else:
                checks.append(
                    check(
                        "criterion",
                        j.met,
                        c if j.met else f"Not met: {c}. {j.reason}",
                        hard=False,
                        quote=j.quote,
                        reason=j.reason,
                    )
                )
        by_claim = {c.claim: c for c in r.claims}
        for i, c in enumerate(claims):
            j2 = by_claim.get(i)
            refs = [s for s in c["sources"] if s in sources]
            found = [s for s in refs if j2 and quote_found(j2.quote, sources[s].excerpt)]
            ok = None if j2 is None or (j2.supported and not found) else j2.supported
            checks.append(
                check(
                    "claim_supported",
                    ok,
                    c["claim"],
                    hard=False,
                    quote=j2.quote if j2 else "",
                    sources=[{"ref": s, "url": sources[s].url, "title": sources[s].title} for s in refs],
                )
            )
        return checks
