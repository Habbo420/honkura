"""Background jobs, stored in the database so they survive a restart.

For now they run in a small thread pool inside the server. The plan's separate
worker container can later run the same handlers."""

import logging
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select, update
from sqlalchemy.orm import Session as DbSession

from .config import Settings
from .models import Job, utcnow

log = logging.getLogger(__name__)

Handler = Callable[[DbSession, Settings, Job, Callable[[float, str], None]], str]


class JobFailed(Exception):
    """A job failed for a reason the user should read."""


class JobRunner:
    def __init__(self, settings: Settings, session_factory, workers: int = 1):
        self.settings = settings
        self.Session = session_factory
        self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="honkura-job")
        self.handlers: dict[str, Handler] = {}
        self._lock = threading.Lock()

    def register(self, kind: str, handler: Handler) -> None:
        self.handlers[kind] = handler

    def resume(self) -> None:
        """On start: jobs that were running when the server stopped go back in the queue."""
        with self.Session() as db:
            db.execute(update(Job).where(Job.state == "running").values(state="queued", message="Restarted"))
            db.commit()
            for job_id in db.scalars(select(Job.id).where(Job.state == "queued").order_by(Job.id)).all():
                self.submit(job_id)

    def submit(self, job_id: int) -> None:
        self.pool.submit(self._run, job_id)

    def shutdown(self) -> None:
        self.pool.shutdown(wait=False, cancel_futures=True)

    def _run(self, job_id: int) -> None:
        with self.Session() as db:
            job = db.get(Job, job_id)
            if job is None or job.state != "queued":
                return
            handler = self.handlers.get(job.kind)
            job.state = "running"
            job.attempts += 1
            job.progress = 0
            job.error = None
            db.commit()

            def progress(pct: float, message: str) -> None:
                # Separate short session so progress shows up while the job is still working.
                with self.Session() as s:
                    s.execute(update(Job).where(Job.id == job_id)
                              .values(progress=round(pct, 1), message=message[:1000], updated_at=utcnow()))
                    s.commit()

            try:
                if handler is None:
                    raise JobFailed(f"No handler for {job.kind!r} jobs.")
                message = handler(db, self.settings, job, progress)
                db.refresh(job)
                job.state, job.progress, job.message = "done", 100, message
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
