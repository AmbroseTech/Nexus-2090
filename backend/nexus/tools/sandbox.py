import base64
from pathlib import Path
from typing import Any

import httpx

from nexus.config import Settings
from nexus.errors import ToolFailure, ToolTimeout
from nexus.security import safe_path

MAX_SYNC_FILE = 512 * 1024
MAX_SYNC_TOTAL = 5 * 1024 * 1024
COVERAGE = ".coverage.json"


class Sandbox:
    """Client for the isolated runner. If it is down, execution is refused; nothing runs on this host."""

    def __init__(self, settings: Settings):
        self.client = httpx.AsyncClient(
            base_url=settings.sandbox_url,
            headers={"X-Sandbox-Token": settings.sandbox_token.get_secret_value()},
            timeout=httpx.Timeout(150, connect=4),
            trust_env=False,
        )

    async def health(self) -> dict[str, Any]:
        try:
            r = await self.client.get("/", timeout=4)
            r.raise_for_status()
            return {"ok": True, **r.json()}
        except (httpx.HTTPError, ValueError) as e:
            return {"ok": False, "detail": f"Sandbox unreachable ({type(e).__name__}). Code execution is disabled."}

    async def run(self, workspace: Path, kind: str, args: dict[str, Any], timeout: float, sync_back=True) -> dict:
        files: dict[str, str] = {}
        total = 0
        for p in sorted(workspace.rglob("*")) if workspace.exists() else []:
            if p.is_symlink() or not p.is_file():
                continue
            if p.stat().st_size > MAX_SYNC_FILE:
                if p.relative_to(workspace).as_posix() == args.get("path"):
                    raise ToolFailure(f"{args['path']} is larger than {MAX_SYNC_FILE // 1024} KiB")
                continue
            total += p.stat().st_size
            if total > MAX_SYNC_TOTAL:
                raise ToolFailure("Workspace is too large to execute")
            files[p.relative_to(workspace).as_posix()] = base64.b64encode(p.read_bytes()).decode()
        try:
            r = await self.client.post("/", json={"kind": kind, "args": args, "files": files, "timeout": timeout})
        except httpx.TimeoutException as e:
            raise ToolTimeout("Sandbox did not answer in time") from e
        except httpx.HTTPError as e:
            raise ToolFailure(f"Sandbox unavailable: {type(e).__name__}") from e
        body = r.json()
        if r.status_code != 200:
            raise ToolFailure(f"Sandbox refused the request: {body.get('error', r.status_code)}")
        changed = body.pop("changed")
        big = body.pop("too_large")
        body["coverage"] = base64.b64decode(changed.get(COVERAGE, ""))
        if sync_back and big:
            raise ToolFailure(f"Nothing was saved: {', '.join(big)} would exceed {MAX_SYNC_FILE // 1024} KiB")
        body["files_written"] = []
        if sync_back:
            for rel, data in changed.items():
                if any(part.startswith(".") for part in Path(rel).parts):
                    continue
                target = safe_path(workspace, rel)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(base64.b64decode(data))
                body["files_written"].append(rel)
        return body
