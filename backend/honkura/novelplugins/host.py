"""Runs LNReader-style novel plugins in a separate Node.js process.

Plugins are third-party JavaScript, so they never run inside Honkura itself. One long-lived
`node runner.mjs` child talks JSON lines over stdin/stdout; Node's permission flag keeps it
from reading anything except the runner and the plugin folder, and the runner refuses
addresses on private networks. Needs Node.js 22 or newer on the server."""

import asyncio
import json
import shutil
import subprocess
import threading
from concurrent.futures import Future
from itertools import count
from pathlib import Path

RUNNER_DIR = Path(__file__).parent
RUNNER = RUNNER_DIR / "runner.mjs"
CALL_TIMEOUT = 120


class NovelPluginError(Exception):
    def __init__(self, message: str, code: str | None = None, status: int | None = None):
        super().__init__(message)
        self.code = code
        self.status = status


class Host:
    def __init__(self, plugins_dir: Path):
        self.plugins_dir = plugins_dir
        self._proc: subprocess.Popen | None = None
        self._pending: dict[int, Future] = {}
        self._ids = count(1)
        self._lock = threading.Lock()
        self._loaded: dict[str, float] = {}  # plugin id -> file mtime when loaded
        self._write_lock = threading.Lock()

    # ----- process -----

    def _command(self, restricted: bool) -> list[str]:
        node = shutil.which("node")
        if node is None:
            raise NovelPluginError("Node.js is not installed on the server, so novel plugins can't run.", "no_node")
        if not (RUNNER_DIR / "node_modules").is_dir():
            raise NovelPluginError("The novel plugin runner is missing its libraries (run npm ci in "
                                   "backend/honkura/novelplugins).", "no_deps")
        cmd = [node]
        if restricted:
            cmd += ["--permission", f"--allow-fs-read={RUNNER_DIR}", f"--allow-fs-read={self.plugins_dir.resolve()}",
                    f"--allow-fs-read={(RUNNER_DIR / 'node_modules').resolve()}"]
        return cmd + [str(RUNNER)]

    def _spawn(self) -> subprocess.Popen:
        self.plugins_dir.mkdir(parents=True, exist_ok=True)
        last: Exception | None = None
        for restricted in (True, False):  # older Node versions don't know --permission
            proc = subprocess.Popen(self._command(restricted), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, text=True, bufsize=1, cwd=str(RUNNER_DIR))
            threading.Thread(target=self._read, args=(proc,), daemon=True).start()
            self._proc = proc
            try:
                self._send(proc, {"op": "ping"}).result(timeout=15)
                return proc
            except Exception as e:  # noqa: BLE001
                last = e
                proc.kill()
        raise NovelPluginError(f"The plugin runner would not start ({last}).", "no_start")

    def _read(self, proc: subprocess.Popen) -> None:
        for line in proc.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            fut = self._pending.pop(msg.get("id"), None)
            if fut is None:
                continue
            if msg.get("ok"):
                fut.set_result(msg.get("result"))
            else:
                fut.set_exception(NovelPluginError(str(msg.get("error") or "Plugin failed."), msg.get("code"),
                                                   msg.get("status")))
        # The process ended: fail whatever was waiting, and forget loaded plugins.
        with self._lock:
            if self._proc is proc:
                self._proc = None
                self._loaded.clear()
        for key in list(self._pending):
            fut = self._pending.pop(key, None)
            if fut and not fut.done():
                fut.set_exception(NovelPluginError("The plugin runner stopped.", "stopped"))

    def _send(self, proc: subprocess.Popen, msg: dict) -> Future:
        fut: Future = Future()
        msg_id = next(self._ids)
        self._pending[msg_id] = fut
        try:
            with self._write_lock:
                proc.stdin.write(json.dumps({**msg, "id": msg_id}) + "\n")
                proc.stdin.flush()
        except (OSError, ValueError) as e:
            self._pending.pop(msg_id, None)
            fut.set_exception(NovelPluginError(f"The plugin runner stopped ({e}).", "stopped"))
        return fut

    def _alive(self) -> subprocess.Popen:
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                self._loaded.clear()
                self._proc = self._spawn()
            return self._proc

    # ----- calls (blocking; use `call` from async code) -----

    def call_blocking(self, op: str, plugin_id: str | None = None, **args):
        proc = self._alive()
        if plugin_id:
            self._ensure_loaded(proc, plugin_id)
        fut = self._send(proc, {"op": op, "plugin_id": plugin_id, **args})
        try:
            return fut.result(timeout=CALL_TIMEOUT)
        except TimeoutError:
            raise NovelPluginError("The plugin took too long to answer.", "timeout") from None

    def _ensure_loaded(self, proc: subprocess.Popen, plugin_id: str) -> dict | None:
        file = self.plugin_file(plugin_id)
        if not file.is_file():
            raise NovelPluginError("This plugin is not installed.", "not_installed")
        mtime = file.stat().st_mtime
        with self._lock:
            if self._loaded.get(plugin_id) == mtime:
                return None
        meta = self._send(proc, {"op": "load", "plugin_id": plugin_id, "file": str(file.resolve())}).result(timeout=30)
        with self._lock:
            self._loaded[plugin_id] = mtime
        return meta

    def load_blocking(self, plugin_id: str) -> dict:
        """Load (or reload) a plugin and return its details. Raises NovelPluginError when it is not a plugin."""
        proc = self._alive()
        with self._lock:
            self._loaded.pop(plugin_id, None)
        try:
            return self._ensure_loaded(proc, plugin_id)
        except NovelPluginError:
            raise

    async def load(self, plugin_id: str) -> dict:
        return await asyncio.get_running_loop().run_in_executor(None, self.load_blocking, plugin_id)

    async def call(self, op: str, plugin_id: str | None = None, **args):
        return await asyncio.get_running_loop().run_in_executor(None, lambda: self.call_blocking(op, plugin_id, **args))

    def plugin_file(self, plugin_id: str) -> Path:
        safe = "".join(c for c in plugin_id if c.isalnum() or c in "-_.")
        if not safe or safe != plugin_id or plugin_id.startswith("."):
            raise NovelPluginError("Bad plugin id.", "bad_id")
        return self.plugins_dir / f"{plugin_id}.js"

    def unload(self, plugin_id: str) -> None:
        with self._lock:
            self._loaded.pop(plugin_id, None)
            proc = self._proc
        if proc and proc.poll() is None:
            self._send(proc, {"op": "unload", "plugin_id": plugin_id})

    def status(self) -> dict:
        try:
            self.call_blocking("ping")
            return {"available": True, "message": ""}
        except NovelPluginError as e:
            return {"available": False, "message": str(e)}

    def stop(self) -> None:
        with self._lock:
            proc, self._proc = self._proc, None
        if proc and proc.poll() is None:
            try:
                proc.stdin.close()
            except OSError:
                pass
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()


_host: Host | None = None
_host_lock = threading.Lock()


_folder: Path | None = None


def configure(settings) -> None:
    """Called at start-up: tells the host where plugin files live."""
    global _folder
    _folder = settings.data_dir / "config" / "plugins" / "novel"


def get_host(settings=None) -> Host:
    global _host
    with _host_lock:
        folder = (settings.data_dir / "config" / "plugins" / "novel") if settings else _folder
        if folder is None:
            raise NovelPluginError("Novel plugins are not set up.", "no_config")
        if _host is None or _host.plugins_dir != folder:
            if _host:
                _host.stop()
            _host = Host(folder)
        return _host


def shutdown() -> None:
    global _host
    with _host_lock:
        if _host:
            _host.stop()
            _host = None
