# Development and testing

You need Python 3.12, Node 22, Docker and Ollama.

```bash
docker run -d --name nexus-pg -p 5432:5432 -e POSTGRES_USER=nexus -e POSTGRES_PASSWORD=nexus pgvector/pgvector:pg17
docker exec nexus-pg createdb -U nexus nexus_test
docker build -t nexus-sandbox sandbox
docker run -d -p 8090:8090 -e SANDBOX_TOKEN=dev --tmpfs /work:size=256m,mode=711 nexus-sandbox

cd backend
pip install -e '.[dev]' pytest==8.4.2 bandit==1.8.6
alembic upgrade head
NEXUS_SANDBOX_TOKEN=dev NEXUS_DEMO_ENABLED=true uvicorn --factory nexus.main:create_app --reload

cd ../frontend
npm ci && npm run dev
```

This sandbox command is for development. It has none of the network isolation that Compose sets up.

## Tests

| Command | Directory | Covers |
| --- | --- | --- |
| `pytest` | `backend` | Engine, recovery, verification, tools, API, permissions |
| `npm test` | `frontend` | Event merging, agent state, replay, report rendering |
| `npm run e2e` | `frontend` | Browser: sign in, a complete mission, every page, accessibility, phone width |

Tests replace the model with a scripted one in `backend/tests/double.py`, because CI cannot run a real model. The database, sandbox runner, tools and engine are real. The scripted model is not part of the application.

Build the frontend before running the browser tests. They start their own server on port 8100.

## CI/CD

Each pull request runs linting, type checks, migrations, all tests, and the Compose stack, including a check that the sandbox cannot reach the internet. A push to `main` also publishes both images to GitHub Container Registry.

## Database changes

Edit `nexus/models.py`, then run `alembic revision --autogenerate -m "what changed"`. CI fails when models and migrations differ.
