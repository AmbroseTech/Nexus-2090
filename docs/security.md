# Security

## Generated code

Agent-written code runs only in the `sandbox` container. It has no internet route, a read-only root filesystem, dropped capabilities, limits on CPU, memory, processes and file size, and no secret except its own access token. Every run gets a new directory and an unprivileged user.

## Web content

Fetched text is marked as untrusted data before a model sees it, and known prompt-injection phrases are flagged. An agent can still use only the tools it was granted. Requests to private, loopback and link-local addresses are refused.

## Tools and approval

Every call is checked against its schema, the agent's permissions and a time limit, and is recorded. Sensitive tools stop and wait for a person.

## Accounts

- Passwords are hashed with Argon2. Session cookies are HTTP-only.
- Roles are viewer, operator and admin. Users see only their own missions.
- State-changing requests need a custom header, which blocks cross-site form posts.
- Sign-in and API calls are rate limited.

## Generated pages

HTML previews are served with a sandboxing content security policy, so they cannot read the session or call the API.

## Before you expose an instance

- Compose listens only on this computer. Put an HTTPS proxy in front of it, or set `NEXUS_BIND` if the proxy is elsewhere.
- Set `NEXUS_COOKIE_SECURE=true`.
- Set `NEXUS_ALLOW_REGISTRATION=false` unless anyone may join.
- Leave `NEXUS_DEMO_ENABLED=false` unless sharing one account is intended.

Rate limits are kept in memory and reset on restart. For stronger isolation of generated code, run the sandbox with gVisor or on a separate machine.
