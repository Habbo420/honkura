"""A pretend Suwayomi-Server (GraphQL + images) for tests, built on httpx.MockTransport."""

import base64
import json

import httpx

from . import samples

URL = "http://suwayomi.test:4567"
SOURCE = "2499283573021220255"


class FakeSuwayomi:
    def __init__(self):
        self.auth: tuple[str, str] | None = None  # require this Basic login
        self.ui_login = False  # require a token from the login mutation instead
        self.broken = False  # the extension throws
        self.stores = []
        self.installed = {"eu.kanade.tachiyomi.extension.all.mangadex"}
        self.mangas = {
            21: {"id": 21, "title": "Prison Romance", "thumbnailUrl": "/api/v1/manga/21/thumbnail",
                 "author": "Moon", "artist": "Hye", "status": "ONGOING", "description": "A story.",
                 "genre": ["Drama"], "realUrl": "https://example.test/title/21", "sourceId": SOURCE},
        }
        self.chapters = {21: [
            {"id": 1, "chapterNumber": 1.0, "name": "Ch.1", "scanlator": "Group", "uploadDate": "1698769617000",
             "pageCount": -1, "sourceOrder": 1},
            {"id": 2, "chapterNumber": 2.0, "name": "Ch.2", "scanlator": "Group", "uploadDate": "1698779333000",
             "pageCount": 3, "sourceOrder": 2},
            {"id": 3, "chapterNumber": -1.0, "name": "Oneshot", "scanlator": None, "uploadDate": "0",
             "pageCount": -1, "sourceOrder": 3},
        ]}
        self.calls: list[str] = []

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=self.transport())

    # ---------- request handling ----------

    def _authorised(self, request: httpx.Request) -> bool:
        header = request.headers.get("authorization", "")
        if self.ui_login:
            return header == "Bearer tok123"
        if self.auth:
            return header == "Basic " + base64.b64encode(f"{self.auth[0]}:{self.auth[1]}".encode()).decode()
        return True

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/graphql":
            body = json.loads(request.content)
            query, v = body["query"], body.get("variables") or {}
            if "login(" in query:
                ok = self.ui_login and (v.get("u"), v.get("p")) == self.auth
                return httpx.Response(200, json={"data": {"login": {"accessToken": "tok123"}}} if ok else
                                      {"errors": [{"message": "bad login"}]})
            if not self._authorised(request):
                return httpx.Response(401, text="Unauthorized")
            self.calls.append(query.split("{", 2)[1][:40])
            return httpx.Response(200, json=self.graphql(query, v))
        if not self._authorised(request):
            return httpx.Response(401)
        if path.endswith("/thumbnail") or path.startswith("/api/v1/extension/icon/"):
            return httpx.Response(200, content=samples.image("orange"))
        if "/chapter/" in path and "/page/" in path:
            if self.broken:
                return httpx.Response(500)
            return httpx.Response(200, content=samples.image("purple"))
        return httpx.Response(404)

    def graphql(self, query: str, v: dict) -> dict:
        def err(msg):
            return {"errors": [{"message": msg}], "data": None}

        if "aboutServer" in query:
            return {"data": {"aboutServer": {"name": "Suwayomi-Server", "version": "v2.4.0"}}}
        if "fetchSourceManga" in query:
            if self.broken:
                return err("java.io.IOException: HTTP error 503")
            items = list(self.mangas.values())
            if v.get("t") == "SEARCH":
                items = [m for m in items if v["q"].lower() in m["title"].lower()]
            return {"data": {"fetchSourceManga": {"hasNextPage": False, "mangas": items}}}
        if "fetchMangaAndChapters" in query:
            if self.broken:
                return err("java.lang.Exception: Cloudflare")
            m = self.mangas.get(v["id"])
            if m is None:
                return err("No manga")
            return {"data": {"fetchMangaAndChapters": {"manga": m, "chapters": self.chapters.get(v["id"], [])}}}
        if "fetchChapterPages" in query:
            if self.broken:
                return err("pages failed")
            for mid, chs in self.chapters.items():
                for c in chs:
                    if c["id"] == v["c"]:
                        return {"data": {"fetchChapterPages": {"pages": [
                            f"/api/v1/manga/{mid}/chapter/{c['sourceOrder']}/page/{i}" for i in range(3)]}}}
            return err("No chapter")
        if "addExtensionStore" in query:
            self.stores.append(v["u"])
            return {"data": {"addExtensionStore": {"clientMutationId": None}}}
        if "removeExtensionStore" in query:
            self.stores = [s for s in self.stores if s != v["u"]]
            return {"data": {"removeExtensionStore": {"clientMutationId": None}}}
        if "extensionStores" in query:
            return {"data": {"extensionStores": {"nodes": [{"name": "Repo", "indexUrl": s} for s in self.stores]}}}
        if "updateExtension" in query:
            pkg, patch = v["id"], v["p"]
            if patch.get("install") or patch.get("update"):
                self.installed.add(pkg)
            if patch.get("uninstall"):
                self.installed.discard(pkg)
            return {"data": {"updateExtension": {"extension": self._extension(pkg)}}}
        if "fetchExtensions" in query:
            return {"data": {"fetchExtensions": {"extensions": self._extensions()}}}
        if "extensions" in query:
            return {"data": {"extensions": {"nodes": self._extensions()}}}
        if "source(id" in query:
            return {"data": {"source": {"id": v["id"], "displayName": "MangaDex (EN)", "lang": "en"}}}
        if "sources" in query:
            ext = {"name": "MangaDex", "pkgName": "eu.kanade.tachiyomi.extension.all.mangadex"}
            return {"data": {"sources": {"nodes": [
                {"id": "0", "name": "Local source", "displayName": "Local source", "lang": "localsourcelang",
                 "contentWarning": "SAFE", "iconUrl": "/api/v1/extension/icon/local", "extension": ext},
                {"id": SOURCE, "name": "MangaDex", "displayName": "MangaDex (EN)", "lang": "en",
                 "contentWarning": "MIXED", "iconUrl": "/api/v1/extension/icon/mangadex", "extension": ext},
            ]}}}
        return err(f"fake suwayomi does not know: {query[:60]}")

    def _extension(self, pkg):
        return {"pkgName": pkg, "name": pkg.rsplit(".", 1)[-1].title(), "lang": "all", "versionName": "1.6.7",
                "isInstalled": pkg in self.installed, "hasUpdate": False, "isObsolete": False,
                "contentWarning": "MIXED", "iconUrl": f"/api/v1/extension/icon/{pkg}",
                "extensionStore": {"name": "Repo"}}

    def _extensions(self):
        return [self._extension(p) for p in ("eu.kanade.tachiyomi.extension.all.mangadex",
                                             "eu.kanade.tachiyomi.extension.en.other")]
