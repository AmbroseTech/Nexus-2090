import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import select

from nexus.api import auth, google, missions, system
from nexus.config import Settings, get_settings
from nexus.db import Database
from nexus.engine.scheduler import Engine
from nexus.llm.gateway import Gateway
from nexus.models import Role, User
from nexus.security import RateLimiter, hash_password, new_token
from nexus.tools.sandbox import Sandbox

log = logging.getLogger("nexus")
CSP = (
    "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; "
    "script-src 'self'; connect-src 'self'; worker-src 'self' blob:; frame-src 'self' blob:; object-src 'none'; base-uri 'self'"
)


@dataclass
class ServiceSet:
    settings: Settings
    db: Database
    gateway: Gateway
    sandbox: Sandbox
    engine: Engine


def build_services(settings: Settings, **overrides) -> ServiceSet:
    db = overrides.get("db") or Database(settings.database_url)
    gateway = overrides.get("gateway") or Gateway(settings, db)
    sandbox = overrides.get("sandbox") or Sandbox(settings)
    return ServiceSet(settings, db, gateway, sandbox, Engine(settings, db, gateway, sandbox))


async def seed_accounts(sv: ServiceSet) -> None:
    st = sv.settings
    wanted = []
    if st.admin_email and st.admin_password:
        wanted.append((st.admin_email.lower(), "Administrator", Role.ADMIN, st.admin_password.get_secret_value()))
    if st.demo_enabled:
        # Random password: the demo account is reachable only through the demo button.
        wanted.append((st.demo_email, "Demo operator", Role.OPERATOR, new_token()[0]))
    async with sv.db.session() as s:
        for email, name, role, pw in wanted:
            if not (await s.execute(select(User.id).where(User.email == email))).first():
                s.add(User(email=email, name=name, role=role, password_hash=hash_password(pw)))
        await s.commit()


def create_app(settings: Settings | None = None, **overrides) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await seed_accounts(app.state.services)
        await app.state.services.engine.start()
        yield
        await app.state.services.engine.stop()
        await app.state.services.db.close()

    app = FastAPI(
        title="NEXUS 2090",
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.services = build_services(settings, **overrides)
    app.state.limiter = RateLimiter()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Content-Type", "X-Nexus-Client"],
    )

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # A custom header cannot be sent cross-site without a CORS preflight, which only listed origins pass.
        if request.method not in ("GET", "HEAD", "OPTIONS") and not request.headers.get("x-nexus-client"):
            return JSONResponse({"detail": "Missing X-Nexus-Client header"}, 403)
        try:
            r = await call_next(request)
        except Exception:
            log.exception("unhandled error on %s %s", request.method, request.url.path)
            r = JSONResponse({"detail": "Something went wrong. The error was logged."}, 500)
        r.headers.setdefault("X-Content-Type-Options", "nosniff")
        r.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if not request.url.path.startswith("/api/docs"):
            r.headers.setdefault("Content-Security-Policy", CSP)
        if settings.cookie_secure:
            r.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        return r

    app.include_router(auth.router)
    app.include_router(google.router)
    app.include_router(system.router)
    app.include_router(missions.router)

    if settings.static_dir and settings.static_dir.is_dir():
        root = settings.static_dir.resolve()

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str):
            if path.startswith("api/"):
                return JSONResponse({"detail": "Not found"}, 404)
            f = (root / path).resolve()
            if path and f.is_file() and f.is_relative_to(root):
                cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
                return FileResponse(f, headers={"Cache-Control": cache})
            return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})

    return app
