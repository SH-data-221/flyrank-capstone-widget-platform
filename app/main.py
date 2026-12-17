"""App factory: wires the layers, the error shape, the CORS layer and the background worker."""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import ROOT, settings
from .db import connect, migrate
from .http import admin, dashboard, dev, public
from .http.cors import PublicCORS
from .services.jobs import Worker

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")


def create_app(start_worker: bool = True) -> FastAPI:
    worker = Worker()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        conn = connect()
        applied = migrate(conn)
        conn.close()
        if applied:
            log.info("migrations applied: %s", applied)
        if start_worker:
            worker.start()
        yield
        if start_worker:
            worker.stop()

    app = FastAPI(title="Widget & Lead-Capture Platform", version="1.0", lifespan=lifespan,
                  description="Owner API (Bearer API key), public widget delivery, and a hardened public submission endpoint.")
    app.add_middleware(PublicCORS)
    app.include_router(public.router)
    app.include_router(admin.router)
    app.include_router(dashboard.router)
    if settings.dev_mode:
        app.include_router(dev.router)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_req: Request, exc: StarletteHTTPException):
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def bad_input(_req: Request, exc: RequestValidationError):
        details = [{"field": ".".join(str(p) for p in e["loc"] if p != "body") or "body", "problem": e["msg"]} for e in exc.errors()]
        return JSONResponse({"error": "invalid request", "details": details}, status_code=400)

    @app.exception_handler(Exception)
    async def crash(_req: Request, exc: Exception):
        log.exception("unhandled error")  # logged with traceback, never shown to the client
        return JSONResponse({"error": "internal error"}, status_code=500)

    @app.get("/health", tags=["ops"])
    def health():
        return {"status": "ok"}

    @app.get("/dashboard", include_in_schema=False)
    def dashboard_page():
        return FileResponse(ROOT / "static" / "dashboard.html")

    return app


app = create_app()
