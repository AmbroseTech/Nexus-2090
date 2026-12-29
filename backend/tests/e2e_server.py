"""The real application with a scripted model, for browser tests in CI where no model can run."""

import os

import uvicorn

from nexus.config import Settings
from nexus.db import Database
from nexus.llm.gateway import Gateway
from nexus.main import create_app
from nexus.tools import web
from tests.double import ScriptedProvider, plan, task
from tests.test_engine import agent_steps


async def fake_search(ctx, q, n):
    slug = q.replace(" ", "-")
    return [
        (f"Doc {i} on {q}", f"https://example.com/{slug}/{i}", f"Teams of {i + 10} people report that {q} saves time.")
        for i in range(3)
    ]


def app():
    settings = Settings(
        demo_enabled=True,
        env="test",
        backoff_base_s=0.05,
        login_rate_per_minute=1000,
        public_url="http://localhost:8100",
        google_client_id="test",
        google_client_secret="test",
    )
    provider = ScriptedProvider(
        plan=plan(
            task("T1", "research"),
            task("T2", "research"),
            task("T3", "strategy", ["T1", "T2"]),
            task("T4", "engineering", ["T3"]),
        ),
        step=agent_steps,
    )
    provider.delay = 0.15
    web.PROVIDERS = {k: fake_search for k in web.PROVIDERS}
    db = Database(settings.database_url)
    return create_app(settings, db=db, gateway=Gateway(settings, db, {"test-double": provider}))


if __name__ == "__main__":
    uvicorn.run(app(), host="127.0.0.1", port=int(os.environ.get("PORT", "8100")))
