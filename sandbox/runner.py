"""NEXUS sandbox runner.

Executes untrusted code for agents. Standard library only. In production it runs in its own
container with no internet route, no secrets, a read-only root filesystem and dropped
capabilities. Every execution gets a fresh directory and, when started as root, its own
unprivileged uid, so concurrent executions cannot read or signal each other.
"""

import base64
import hmac
import json
import os
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TOKEN = os.environ.get("SANDBOX_TOKEN", "")
SLOTS = int(os.environ.get("SANDBOX_SLOTS", "4"))
WORK = os.environ.get("SANDBOX_WORK", tempfile.gettempdir())
MAX_BODY = 8 * 1024 * 1024
MAX_OUT = 40_000
MAX_FILE = 512 * 1024
MAX_FILES = 200
BASE_UID = 20000
COVERAGE = Path(__file__).resolve().with_name("coverage.ini")

_slots = list(range(SLOTS))
_lock = threading.Condition()

COMMANDS = {
    "python": lambda a: [sys.executable, "-I", a["path"]],
    "pytest": lambda a: [
        *(sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"),
        *("--cov=.", f"--cov-config={COVERAGE}", "--cov-report=json:.coverage.json"),
        *a.get("paths", []),
    ],
    "compile": lambda a: [sys.executable, "-m", "py_compile", *a["paths"]],
    "bandit": lambda a: [sys.executable, "-m", "bandit", "-q", "-f", "json", "-r", "."],
    "sqlite": lambda a: [sys.executable, "-I", "-c", SQLITE, a["path"], a["sql"]],
}

SQLITE = """
import json, sqlite3, sys
con = sqlite3.connect(sys.argv[1])
cur = con.execute(sys.argv[2])
rows = cur.fetchmany(200) if cur.description else []
con.commit()
cols = [c[0] for c in cur.description] if cur.description else []
print(json.dumps({"columns": cols, "rows": rows, "rowcount": cur.rowcount}, default=str))
"""


def safe(root: Path, rel: str) -> Path:
    p = (root / rel).resolve()
    if not p.is_relative_to(root.resolve()) or p == root.resolve():
        raise ValueError(f"path escapes workspace: {rel}")
    return p


def limits():
    os.setsid()
    resource.setrlimit(resource.RLIMIT_CPU, (60, 60))
    resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
    resource.setrlimit(resource.RLIMIT_FSIZE, (16 * 1024**2,) * 2)
    resource.setrlimit(resource.RLIMIT_NOFILE, (128, 128))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if os.getuid() != 0 or os.geteuid() != 0:
        return
    resource.setrlimit(resource.RLIMIT_NPROC, (64, 64))


def execute(req: dict) -> dict:
    kind = req["kind"]
    if kind not in COMMANDS:
        raise ValueError("unknown command kind")
    timeout = min(float(req.get("timeout", 30)), 120)
    with _lock:
        while not _slots:
            if not _lock.wait(60):
                raise TimeoutError("no sandbox slot available")
        slot = _slots.pop()
    root = Path(tempfile.mkdtemp(prefix="nx-", dir=WORK))
    priv = os.geteuid() == 0
    uid = BASE_UID + slot
    try:
        before = {}
        for rel, b64 in req.get("files", {}).items():
            p = safe(root, rel)
            p.parent.mkdir(parents=True, exist_ok=True)
            raw = base64.b64decode(b64)
            p.write_bytes(raw)
            before[rel] = raw
        for a in [req["args"].get("path"), *req["args"].get("paths", [])]:
            if a:
                safe(root, a)
                if a.startswith("-"):
                    raise ValueError("invalid path")
        if priv:
            for d, dirs, files in os.walk(root):
                for n in [".", *dirs, *files]:
                    os.lchown(os.path.join(d, n), uid, uid)
        env = {
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "HOME": str(root),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": str(root),
            "LANG": "C.UTF-8",
        }
        ids = {"user": uid, "group": uid, "extra_groups": []} if priv else {}
        t0 = time.monotonic()
        out_f = tempfile.TemporaryFile()  # noqa: SIM115
        proc = subprocess.Popen(  # noqa: S603
            COMMANDS[kind](req["args"]),
            cwd=root,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=out_f,
            stderr=subprocess.STDOUT,
            preexec_fn=limits,
            **ids,
        )
        timed_out = False
        try:
            code = proc.wait(timeout)
        except subprocess.TimeoutExpired:
            timed_out, code = True, -9
        kill_all(proc.pid, uid if priv else None)
        proc.wait()
        out_f.seek(0, 2)
        size = out_f.tell()
        out_f.seek(0)
        text = out_f.read(MAX_OUT).decode("utf-8", "replace")
        out_f.close()
        changed, too_large = {}, []
        for p in sorted(root.rglob("*")):
            rel = p.relative_to(root).as_posix()
            if p.is_symlink() or not p.is_file() or "__pycache__" in rel or len(changed) >= MAX_FILES:
                continue
            if p.stat().st_size > MAX_FILE:
                too_large.append(rel)
                continue
            raw = p.read_bytes()
            if before.get(rel) != raw:
                changed[rel] = base64.b64encode(raw).decode()
        return {
            "exit_code": code,
            "timed_out": timed_out,
            "output": text,
            "truncated": size > MAX_OUT,
            "changed": changed,
            "too_large": too_large[:5],
            "duration_ms": int((time.monotonic() - t0) * 1000),
        }
    finally:
        shutil.rmtree(root, ignore_errors=True)
        with _lock:
            _slots.append(slot)
            _lock.notify()


def kill_all(pgid: int, uid: int | None):
    try:
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    if uid is None:
        return
    for _ in range(5):
        found = False
        for d in Path("/proc").iterdir():
            if d.name.isdigit():
                try:
                    if d.stat().st_uid == uid:
                        state = (d / "stat").read_text().rsplit(")", 1)[1].split()[0]
                        if state != "Z":
                            os.kill(int(d.name), signal.SIGKILL)
                            found = True
                except (OSError, IndexError):
                    pass
        if not found:
            return
        time.sleep(0.05)


class Handler(BaseHTTPRequestHandler):
    def reply(self, code: int, body: dict):
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self.reply(200, {"status": "ok", "slots_free": len(_slots), "isolated_uids": os.geteuid() == 0})

    def do_POST(self):
        if not TOKEN or not hmac.compare_digest(self.headers.get("X-Sandbox-Token", ""), TOKEN):
            return self.reply(401, {"error": "unauthorized"})
        n = int(self.headers.get("Content-Length", 0))
        if n > MAX_BODY:
            return self.reply(413, {"error": "workspace too large"})
        try:
            self.reply(200, execute(json.loads(self.rfile.read(n))))
        except (ValueError, KeyError, TimeoutError) as e:
            self.reply(400, {"error": str(e)})

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer((os.environ.get("SANDBOX_HOST", "0.0.0.0"), int(os.environ.get("SANDBOX_PORT", "8090"))), Handler).serve_forever()  # noqa: S104, E501
