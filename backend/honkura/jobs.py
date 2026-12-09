"""Background jobs, stored in the database so they survive a restart.

They run in small thread pools inside the server, one pool per kind of job, so a
long conversion never holds up downloads. Users can pause, resume, cancel and
retry jobs; a running job notices within one step (for downloads: one page)."""

import logging
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select, update
from sqlalchemy.orm import Session as DbSession

from .config import Settings
from .models import Job, utcnow

log = logging.getLogger(__name__)


class JobFailed(Exception):
    """A job failed for a reason the user should read."""


class JobStopped(Exception):
    """The user paused or cancelled the job while it was running."""


class JobContext:
    """Handed to a job handler: report progress, and check whether to stop."""

    def __init__(self, runner: "JobRunner", job_id: int):
        self.runner = runner
        self.job_id = job_id

    def progress(self, pct: float, message: str) -> None:
        with self.runner.Session() as s:
            s.execute(update(Job).where(Job.id == self.job_id, Job.state == "running")
                      .values(progress=round(min(100, max(0, pct)), 1), message=message[:1000], updated_at=utcnow()))
            s.commit()

    def check(self) -> None:
        """Raise JobStopped if the user paused or cancelled this job, or the server is stopping
        (then the job stays 'running' and is picked up again on the next start)."""
        if self.runner.stopping.is_set():
            raise JobStopped("server stopping")
        with self.runner.Session() as s:
            state = s.scalar(select(Job.state).where(Job.id == self.job_id))
        if state != "running":
            raise JobStopped(state or "deleted")

    def state(self) -> str:
        with self.runner.Session() as s:
            return s.scalar(select(Job.state).where(Job.id == self.job_id)) or "deleted"

    def sleep(self, seconds: float) -> None:
        """Wait, but wake up at once when the server is stopping."""
        self.runner.stopping.wait(seconds)

    # Older handlers take a plain progress function.
    def __call__(self, pct: float, message: str) -> None:
        self.progress(pct, message)


Handler = Callable[[DbSession, Settings, Job, JobContext], str]


class JobRunner:
    def __init__(self, settings: Settings, session_factory):
        self.settings = settings
        self.Session = session_factory
        self.handlers: dict[str, Handler] = {}
        self.pools: dict[str, ThreadPoolExecutor] = {}
        self.stopping = threading.Event()

    def register(self, kind: str, handler: Handler, workers: int = 1) -> None:
        self.handlers[kind] = handler
        self.pools[kind] = ThreadPoolExecutor(max_workers=workers, thread_name_prefix=f"honkura-{kind}")

    def resume(self) -> None:
        """On start: jobs that were running when the server stopped go back in the queue."""
        with self.Session() as db:
            db.execute(update(Job).where(Job.state == "running").values(state="queued", message="Restarted"))
            db.commit()
            for job_id in db.scalars(select(Job.id).where(Job.state == "queued").order_by(Job.id)).all():
                self.submit(job_id)

    def submit(self, job_id: int) -> None:
        with self.Session() as db:
            kind = db.scalar(select(Job.kind).where(Job.id == job_id))
        pool = self.pools.get(kind)
        if pool is None:
            self._fail(job_id, f"No handler for {kind!r} jobs.")
            return
        pool.submit(self._run, job_id)

    def shutdown(self) -> None:
        self.stopping.set()
        for pool in self.pools.values():
            pool.shutdown(wait=False, cancel_futures=True)

    def _fail(self, job_id: int, error: str) -> None:
        with self.Session() as db:
            job = db.get(Job, job_id)
            if job:
                job.state, job.error, job.finished_at = "failed", error, utcnow()
                db.commit()

    def _run(self, job_id: int) -> None:
        with self.Session() as db:
            # Claim the job; if someone paused or cancelled it meanwhile, leave it alone.
            claimed = db.execute(update(Job).where(Job.id == job_id, Job.state == "queued")
                                 .values(state="running", progress=0, error=None, updated_at=utcnow())).rowcount
            db.commit()
            if not claimed:
                return
            job = db.get(Job, job_id)
            job.attempts += 1
            db.commit()
            ctx = JobContext(self, job_id)
            try:
                message = self.handlers[job.kind](db, self.settings, job, ctx)
                db.expire_all()
                job = db.get(Job, job_id)
                if job.state == "running":
                    job.state, job.progress, job.message = "done", 100, message
            except JobStopped:
                db.rollback()
                return  # state was already set by the user (paused or cancelled)
            except JobFailed as e:
                db.rollback()
                job = db.get(Job, job_id)
                job.state, job.error = "failed", str(e)
            except Exception as e:
                db.rollback()
                log.exception("job %s failed", job_id)
                job = db.get(Job, job_id)
                job.state, job.error = "failed", f"Unexpected error ({type(e).__name__}). See the server log."
            job.finished_at = utcnow()
            db.commit()
