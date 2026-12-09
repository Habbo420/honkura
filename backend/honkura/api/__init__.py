from fastapi import APIRouter

from . import novel_plugins, backups, websites, inbox, torrents, auth, books, catalogue, suwayomi, folders, health, jobs, library, progress, series, sources, uploads, users

api_router = APIRouter(prefix="/api/v1")
for module in (health, auth, users, library, series, books, progress, folders, uploads, jobs, sources, catalogue, suwayomi, torrents, inbox, backups, websites, novel_plugins):
    api_router.include_router(module.router)
