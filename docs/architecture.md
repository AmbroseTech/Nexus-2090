# Architecture

```mermaid
flowchart LR
  UI[React interface] -- REST and SSE --> API[FastAPI]
  API --> ENG[Engine: scheduler, runtime, recovery]
  ENG --> GW[Model gateway] --> OLL[Ollama]
  GW -. optional .-> OAI[OpenAI-compatible API]
  ENG --> REG[Tool registry] --> WEB[Web search and fetch]
  REG -- internal network only --> BOX[Sandbox container]
  ENG --> PG[(PostgreSQL and pgvector)]
  API --> PG
```

## Life of a mission

1. **Plan.** Commander turns the objective into a dependency graph (`engine/commander.py`). `engine/graph.py` rejects cycles and unknown dependencies, and policy adds a security review and a synthesis task when they are missing.
2. **Schedule.** `engine/scheduler.py` starts every task whose dependencies are complete, up to `NEXUS_MAX_PARALLEL_TASKS`.
3. **Assign.** `agents/directory.py` ranks agents by capability fit and verified reliability, minus current load. Speed is not a factor.
4. **Work.** `engine/runtime.py` runs one agent: the model picks a tool, the registry checks and executes it, the result goes back to the model. Loops and repeated calls are stopped.
5. **Verify.** `engine/veritas.py` checks files, citations, quotes and figures, re-runs tests and scans, and asks a model to judge the acceptance criteria.
6. **Recover.** `engine/recovery.py` chooses between retry with backoff, another model, another agent, a changed plan, or the dead letter queue.
7. **Report.** The final report combines the synthesis with an audit computed from database records by `engine/audit.py`. No model writes the audit.

## State

All state is in PostgreSQL. Task status changes only through `transition()` in `engine/state.py`, which refuses illegal moves. After a restart, the engine continues unfinished missions from the last completed task.

Every step is an `Event`. The interface receives events over SSE and derives agent activity from them, so nothing on screen is simulated. Mission replay is the same event log read again.

## Memory

Memories are stored with embeddings in six layers: mission, agent, user, knowledge, lesson and tool. They belong to the user who created them. Knowledge is stored only from verified work.

## Main limits

One engine process runs all missions. Running several copies would need a job lock that does not exist yet.
