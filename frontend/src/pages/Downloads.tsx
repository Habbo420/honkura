import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type CheckStatus, type Job, type Page } from "../api";
import ImportInbox from "../components/ImportInbox";
import { Empty, ErrorBox, Spinner } from "../components/ui";

const KIND_LABEL: Record<string, string> = { convert: "Convert PDF to EPUB", download: "Download", torrent: "Torrent", import: "Import" };
const STATE_LABEL: Record<Job["state"], string> = {
  queued: "Waiting", running: "Working", paused: "Paused", done: "Done", failed: "Failed", cancelled: "Cancelled",
};

/** The queue: downloads and conversions, with pause, resume, retry and cancel (D1). */
export default function DownloadsPage() {
  const qc = useQueryClient();
  const [error, setError] = useState<unknown>(null);
  const jobs = useQuery({
    queryKey: ["jobs"],
    queryFn: () => api<Page<Job>>("/jobs?page_size=200"),
    refetchInterval: (q) => (q.state.data?.items.some((j) => j.state === "queued" || j.state === "running") ? 1500 : 10_000),
  });

  const checks = useQuery({
    queryKey: ["follow-status"],
    queryFn: () => api<CheckStatus>("/follow/status"),
    refetchInterval: (q) => (q.state.data?.running ? 2000 : 30_000),
  });
  async function checkNow() {
    setError(null);
    try {
      await api("/follow/check", { method: "POST" });
      setTimeout(() => qc.invalidateQueries({ queryKey: ["follow-status"] }), 500);
      setTimeout(() => qc.invalidateQueries({ queryKey: ["jobs"] }), 4000);
    } catch (e) {
      setError(e);
    }
  }

  async function act(job: Job, action: "pause" | "resume" | "retry" | "cancel", sourceId?: number) {
    setError(null);
    try {
      await api(`/jobs/${job.id}/${action}`, { method: "POST", body: sourceId ? { source_id: sourceId } : undefined });
      qc.invalidateQueries({ queryKey: ["jobs"] });
      if (job.series_id) qc.invalidateQueries({ queryKey: ["chapters", job.series_id] });
    } catch (e) {
      setError(e);
    }
  }
  async function bulk(action: "pause" | "resume" | "retry", from: Job["state"][]) {
    for (const j of items.filter((x) => from.includes(x.state))) await act(j, action);
  }
  async function clear() {
    await api("/jobs/finished", { method: "DELETE" });
    qc.invalidateQueries({ queryKey: ["jobs"] });
  }

  const items = jobs.data?.items ?? [];
  const active = items.filter((j) => j.state === "queued" || j.state === "running" || j.state === "paused");
  const finished = items.filter((j) => !active.includes(j));
  const failed = items.filter((j) => j.state === "failed");

  return (
    <div className="page">
      <div className="panel-head">
        <h1>Downloads</h1>
        <div className="row">
          {items.some((j) => j.state === "queued" || j.state === "running") && <button className="btn small" onClick={() => bulk("pause", ["queued", "running"])}>Pause all</button>}
          {items.some((j) => j.state === "paused") && <button className="btn small" onClick={() => bulk("resume", ["paused"])}>Resume all</button>}
          {failed.length > 0 && <button className="btn small" onClick={() => bulk("retry", ["failed"])}>Retry failed ({failed.length})</button>}
          {finished.length > 0 && <button className="btn ghost small" onClick={clear}>Clear finished</button>}
        </div>
      </div>
      {checks.data && checks.data.followed > 0 && (
        <p className="muted small check-line">
          You follow {checks.data.followed} series.{" "}
          {checks.data.interval_hours ? `New chapters are checked every ${checks.data.interval_hours === 1 ? "hour" : `${checks.data.interval_hours} hours`}.` : "Timed checks are turned off."}{" "}
          {checks.data.running ? <span>Checking now…</span> : <button className="btn ghost small" onClick={checkNow}>Check now</button>}
        </p>
      )}
      <ErrorBox error={jobs.error ?? error} />
      <ImportInbox />
      {jobs.isLoading ? <Spinner /> : !items.length ? (
        <Empty title="Nothing here yet">Chapters you download from Browse and PDF conversions show up here with their progress.</Empty>
      ) : (
        <>
          {active.length > 0 && <h2 className="section-title">In progress ({active.length})</h2>}
          <JobList jobs={active} act={act} />
          {finished.length > 0 && <h2 className="section-title">Finished</h2>}
          <JobList jobs={finished} act={act} />
        </>
      )}
    </div>
  );
}

function JobList({ jobs, act }: { jobs: Job[]; act: (j: Job, a: "pause" | "resume" | "retry" | "cancel", sourceId?: number) => void }) {
  return (
    <ul className="jobs">
      {jobs.map((j) => (
        <li key={j.id} className={j.state}>
          <div className="job-top">
            <strong>{j.label ?? KIND_LABEL[j.kind] ?? j.kind}</strong>
            {j.book_id && <Link to={`/books/${j.book_id}`}>Open book</Link>}
            {j.series_id && <Link to={`/series/${j.series_id}`}>Open series</Link>}
            <span className={`state ${j.state}`}>{STATE_LABEL[j.state]}</span>
          </div>
          {j.label && <p className="muted small">{KIND_LABEL[j.kind] ?? j.kind}{j.source_name ? ` from ${j.source_name}` : ""}</p>}
          {(j.state === "running" || j.state === "queued" || j.state === "paused") && (
            <div className="progress"><div style={{ width: `${j.progress}%` }} /><span>{j.message} · {Math.round(j.progress)}%</span></div>
          )}
          {j.state === "done" && <p className="muted small">{j.message}</p>}
          {j.state === "failed" && <p className="error-text small">{j.error}</p>}
          <div className="row">
            {(j.state === "queued" || j.state === "running") && <button className="btn small" onClick={() => act(j, "pause")}>Pause</button>}
            {j.state === "paused" && <button className="btn small" onClick={() => act(j, "resume")}>Resume</button>}
            {(j.state === "failed" || j.state === "cancelled") && <button className="btn small" onClick={() => act(j, "retry")}>Retry</button>}
            {j.state === "failed" && j.alternatives.map((a) => (
              <button key={a.source_id} className="btn small primary" onClick={() => act(j, "retry", a.source_id)}>Try from {a.name}</button>
            ))}
            {(j.state === "queued" || j.state === "running" || j.state === "paused") && <button className="btn ghost small danger" onClick={() => act(j, "cancel")}>Cancel</button>}
            <span className="muted small job-time">{new Date(j.created_at).toLocaleString()}</span>
          </div>
        </li>
      ))}
    </ul>
  );
}
