"""Websites you browse from inside Honkura (a second way to find books, next to extensions).

Honkura only remembers the address. You open the site, copy a magnet link from it, and paste it into
Honkura's torrent box. Nothing here fetches the site: it is opened in your own browser."""

import re
import secrets
from urllib.parse import urlparse

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session as DbSession

from .. import appsettings
from ..config import Settings
from ..deps import current_user, get_db, get_settings, require_permission
from ..errors import ApiError, not_found
from ..models import User

router = APIRouter(tags=["websites"])


class WebsiteOut(BaseModel):
    id: str
    name: str
    url: str


class WebsiteIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    url: str = Field(..., min_length=4, max_length=500)


def _all(db: DbSession, settings: Settings) -> list[dict]:
    return appsettings.get(db, settings, "websites")


@router.get("/websites", response_model=list[WebsiteOut])
def list_websites(_user: User = Depends(current_user), db: DbSession = Depends(get_db),
                  settings: Settings = Depends(get_settings)):
    return _all(db, settings)


@router.post("/websites", response_model=WebsiteOut, status_code=201)
def add_website(body: WebsiteIn, _user: User = Depends(require_permission("can_add_sources")),
                db: DbSession = Depends(get_db), settings: Settings = Depends(get_settings)):
    url = body.url.strip()
    if re.match(r"^[a-z][a-z0-9+.\-]*:(?!//)(?!\d+(/|$))", url, re.I):  # javascript:, mailto: ...
        raise ApiError(422, "invalid_input", "Enter a web address such as https://example.com")
    if "://" not in url:
        url = "https://" + url
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or " " in url:
        raise ApiError(422, "invalid_input", "Enter a web address such as https://example.com")
    items = _all(db, settings)
    if any(i["url"].rstrip("/") == url.rstrip("/") for i in items):
        raise ApiError(409, "duplicate", "That website is already in the list.")
    item = {"id": secrets.token_hex(4), "name": body.name.strip(), "url": url}
    appsettings.put(db, "websites", [*items, item])
    db.commit()
    return item


@router.delete("/websites/{website_id}", status_code=204)
def remove_website(website_id: str, _user: User = Depends(require_permission("can_add_sources")),
                   db: DbSession = Depends(get_db), settings: Settings = Depends(get_settings)):
    items = _all(db, settings)
    if not any(i["id"] == website_id for i in items):
        raise not_found("website")
    appsettings.put(db, "websites", [i for i in items if i["id"] != website_id])
    db.commit()
