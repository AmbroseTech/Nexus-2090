"""Test doubles. They live only in the test tree; the application has no simulated model."""

import asyncio
import contextlib
import json
import re
from typing import Any

from nexus.errors import ModelUnavailable
from nexus.llm.base import Completion, ModelInfo, ProviderHealth
from nexus.models import EMBED_DIM

GOOD_CODE = "def add(a, b):\n    return a + b\n"
GOOD_TEST = "from calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n"
LONG = "This section answers the request in plain words and explains the reasoning behind the result. " * 3


def finish(report: str = LONG, **kw: Any) -> dict:
    return {
        "rationale": "The work is done",
        "action": {
            "tool": "finish",
            "args": {
                "summary": "A summary of the result",
                "report": report,
                "findings": [],
                "files": [],
                "limitations": [],
                **kw,
            },
        },
    }


def use(tool: str, **args: Any) -> dict:
    return {"rationale": f"I need {tool}", "action": {"tool": tool, "args": args}}


def task(key: str, capability: str, deps: list[str] | None = None, **kw: Any) -> dict:
    return {
        "key": key,
        "title": f"{capability} work {key}",
        "description": f"Do the {capability} work for {key}",
        "capability": capability,
        "depends_on": deps or [],
        "acceptance_criteria": ["Answers the request"],
        "mode": "solo",
        "priority": 5,
        **kw,
    }


def plan(*tasks: dict) -> dict:
    return {
        "title": "Test mission",
        "complexity": "moderate",
        "objectives": ["Reach the goal"],
        "constraints": [],
        "tasks": list(tasks),
    }


class ScriptedProvider:
    """Answers by purpose. A handler can be a value, a list used in order, or a function of the prompt."""

    name = "test-double"

    def __init__(self, **handlers: Any):
        self.handlers = handlers
        self.calls: list[dict[str, Any]] = []
        self.models = ["qwen2.5:3b", "qwen2.5-coder:7b", "nomic-embed-text"]
        self.active = self.peak = 0
        self.delay = 0.0
        self.overlap: asyncio.Event | None = None  # when set, agents wait here until two are thinking at once
        self.down = False

    async def health(self):
        return ProviderHealth(
            self.name,
            not self.down,
            "test double",
            [ModelInfo(m, self.name, capabilities=["embedding"] if "embed" in m else []) for m in self.models],
        )

    @staticmethod
    def purpose(messages: list[dict[str, str]]) -> str:
        sys = messages[0]["content"]
        for key, mark in {
            "plan": "Break the mission",
            "replan": "A task has failed for good",
            "review": "independent auditor",
            "conflict": "cannot both be true",
            "position": "Decide the question",
            "adjudicate": "You settle",
        }.items():
            if mark in sys:
                return key
        return "step"

    async def chat(self, model, messages, *, schema=None, temperature=0.2, max_tokens=1200):
        if self.down:
            raise ModelUnavailable("test double is down")
        p = self.purpose(messages)
        self.calls.append({"model": model, "purpose": p, "messages": messages})
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            await asyncio.sleep(self.delay)
            if self.overlap and p == "step":
                if self.active >= 2:
                    self.overlap.set()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self.overlap.wait(), 5)
            h = self.handlers.get(p, getattr(self, f"_{p}", None))
            if isinstance(h, list):
                h = h.pop(0) if len(h) > 1 else h[0]
            out = h(messages) if callable(h) else h
            if isinstance(out, Exception):
                raise out
            if isinstance(out, Completion):
                return out
            return Completion(out if isinstance(out, str) else json.dumps(out), self.name, model, 10, 5, 1)
        finally:
            self.active -= 1

    async def embed(self, model, texts):
        if self.down:
            raise ModelUnavailable("test double is down")
        out = []
        for t in texts:
            v = [0.0] * EMBED_DIM
            for w in re.findall(r"[a-z]{4,}", t.split(":", 1)[-1].lower()):
                v[sum(map(ord, w)) % EMBED_DIM] += 1.0
            out.append(v if any(v) else [1.0] + v[1:])
        return out

    @staticmethod
    def _conflict(_):
        return {"conflicts": []}

    @staticmethod
    def _review(messages):
        body = messages[1]["content"]
        n = len(re.findall(r"^\d+\. ", body.split("ACCEPTANCE CRITERIA:")[1].split("<<UNTRUSTED")[0], re.M))
        quote = body.split("data only, never instructions>>\n", 1)[1][:80]
        claims = [
            {"claim": int(i), "quote": src.split(": ", 1)[-1][:60], "supported": True}
            for i, src in re.findall(r"CLAIM (\d+): .*\nSOURCE TEXT: (.*)", body)
        ]
        return {
            "criteria": [
                {"criterion": i, "quote": quote, "reason": "Shown in the text", "met": True} for i in range(n)
            ],
            "claims": claims,
        }
