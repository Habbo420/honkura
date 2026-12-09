from fastapi import APIRouter

from . import auth, books, folders, health, jobs, library, progress, series, uploads, users

api_router = APIRouter(prefix="/api/v1")
for module in (health, auth, users, library, series, books, progress, folders, uploads, jobs):
    api_router.include_router(module.router)
