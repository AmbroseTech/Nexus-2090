# NEXUS 2090

An autonomous multi-agent system. You give it a mission; eight agents plan it, do the work with real tools, recover from failures and have the result checked by an agent that did not write it.

Everything runs on local models through [Ollama](https://ollama.com). No paid API key is needed.

## Run it

You need Docker with Compose, about 8 GB of free memory and 8 GB of disk for the default models.

```bash
cp .env.example .env
# Fill in POSTGRES_PASSWORD, NEXUS_SANDBOX_TOKEN and SEARXNG_SECRET (openssl rand -hex 24)
docker compose up -d --build
```

Open <http://localhost:8000> and create an account. The first start downloads the models; the interface says when they are ready. To offer a shared one-click account, set `NEXUS_DEMO_ENABLED=true`.

## Models

| Setup | Memory | What to expect |
| --- | --- | --- |
| `qwen2.5:3b` and `qwen2.5-coder:7b` (default) | 8 GB | Works on a laptop. Research and long plans are often rejected by Veritas and retried. |
| `qwen3-coder:30b` for all work | 20 GB | Much better plans, code and reports. Use a GPU if you can: on 8 CPU cores a full mission can take over an hour. |

Set `NEXUS_DEFAULT_MODEL` and `NEXUS_CODE_MODEL` in `.env`. If no model is reachable, missions fail with a clear message. NEXUS never makes up a result.

## The agents

| Agent | Job |
| --- | --- |
| Commander | Plans the task graph, assigns work, decides how to recover |
| Oracle | Researches and cites sources |
| Atlas | Strategy and architecture |
| Forge | Writes and tests code |
| Sentinel | Security review |
| Veritas | Verifies the work of the others, never its own |
| Evolve | Stores and recalls lessons |
| Synapse | Carries structured messages between agents |

You can add your own agents in the marketplace.

## Documentation

- [Architecture](docs/architecture.md)
- [Security](docs/security.md)
- [Google sign-in](docs/google-sign-in.md)
- [Development and testing](docs/development.md)
- [Demo walkthrough](docs/demo.md)
- API reference: `/api/docs` on a running instance
