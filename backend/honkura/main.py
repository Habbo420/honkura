"""Builds the web application."""

import logging
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from . import __version__, errors
from .api import api_router
from .api.opds import router as opds_router
from .config import Settings, get_settings
from .convert import convert_handler
from .db import Database, run_migrations
from .downloader import download_handler
from .backup import BackupRunner
from .follow import FollowChecker
from .novelplugins.host import configure as configure_novels, shutdown as shutdown_novels
from .sources.suwayomi import configure_from_settings as configure_suwayomi
from .jobs import JobRunner
from .sources.base import new_client
from .sources.registry import ensure_default_sources
from .torrents import torrent_handler
from .storage import clean_tmp, ensure_layout

log = logging.getLogger("honkura")

DEFAULT_FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        ensure_layout(settings)
        clean_tmp(settings)
        # Big uploads are buffered on disk while they arrive. Keep that on the data disk,
        # not in /tmp, which on Fedora lives in memory.
        upload_tmp = settings.data_dir / "tmp" / "incoming"
        upload_tmp.mkdir(exist_ok=True)
        tempfile.tempdir = str(upload_tmp)
        db = Database(settings)
        run_migrations(db.engine)
        app.state.db = db
        with db.SessionLocal() as s:
            ensure_default_sources(s)
            configure_suwayomi(s, settings)
        app.state.http = new_client()
        configure_novels(settings)
        jobs = JobRunner(settings, db.SessionLocal)
        jobs.register("convert", convert_handler, workers=1)
        jobs.register("download", download_handler, workers=2)
        jobs.register("torrent", torrent_handler, workers=8)
        jobs.resume()
        app.state.jobs = jobs
        follow = FollowChecker(settings, db.SessionLocal, jobs)
        if settings.background_checks:
            follow.start()
        app.state.follow = follow
        backups = BackupRunner(settings, db.SessionLocal)
        if settings.background_checks:
            backups.start()
        app.state.backups = backups
        log.info("Honkura %s ready, data in %s", __version__, settings.data_dir.resolve())
        yield
        if settings.background_checks:
            follow.stop()
            backups.stop()
        jobs.shutdown()
        shutdown_novels()
        await app.state.http.aclose()
        db.engine.dispose()

    app = FastAPI(title="Honkura", version=__version__, lifespan=lifespan,
                  docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
    app.state.settings = settings
    errors.install(app)
    app.include_router(api_router)
    app.include_router(opds_router)  # outside /api/v1: reader apps expect a plain /opds address

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    def api_not_found(rest: str):
        return JSONResponse({"code": "not_found", "message": "No such API endpoint."}, status_code=404)

    _mount_frontend(app, settings.frontend_dir or DEFAULT_FRONTEND)
    return app


NO_FRONTEND_PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Honkura</title></head>
<body style="font-family:sans-serif;max-width:36rem;margin:4rem auto;padding:0 1rem;line-height:1.5">
<h1>Honkura is running</h1>
<p>The web app is not built yet. Until it is, you can try the server on the
<a href="/api/docs">API test page</a>.</p>
</body></html>"""


def _mount_frontend(app: FastAPI, dist: Path) -> None:
    """Serve the built web app. Unknown paths get index.html so the app's own routing works."""
    dist = dist.resolve()
    index = dist / "index.html"

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str):
        if not index.exists():
            if path == "favicon.ico":
                return Response(status_code=204)
            return HTMLResponse(NO_FRONTEND_PAGE)
        target = (dist / path).resolve()
        if path and target.is_relative_to(dist) and target.is_file():
            cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
            return FileResponse(target, headers={"Cache-Control": cache})
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
