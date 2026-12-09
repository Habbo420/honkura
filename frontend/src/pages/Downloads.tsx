import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, type Job, type Page } from "../api";
import { Empty, ErrorBox, Spinner } from "../components/ui";

const KIND_LABEL: Record<string, string> = { convert: "Convert PDF to EPUB", download: "Download", import: "Import" };
const STATE_LABEL: Record<Job["state"], string> = {
  queued: "Waiting", running: "Working", done: "Done", failed: "Failed", cancelled: "Cancelled",
};

/** The job queue: conversions now, downloads from sources in the next phase. */
export default function DownloadsPage() {
  const jobs = useQuery({
    queryKey: ["jobs"],
    queryFn: () => api<Page<Job>>("/jobs?page_size=100"),
    refetchInterval: (q) => (q.state.data?.items.some((j) => j.state === "queued" || j.state === "running") ? 1500 : 10_000),
  });
  return (
    <div className="page">
      <h1>Downloads</h1>
      <ErrorBox error={jobs.error} />
      {jobs.isLoading ? <Spinner /> : !jobs.data?.items.length ? (
        <Empty title="Nothing here yet">Conversions and, later, downloads from sources show up here with their progress.</Empty>
      ) : (
        <ul className="jobs">
          {jobs.data.items.map((j) => (
            <li key={j.id} className={j.state}>
              <div className="job-top">
                <strong>{KIND_LABEL[j.kind] ?? j.kind}</strong>
                {j.book_id && <Link to={`/books/${j.book_id}`}>Open book</Link>}
                <span className={`state ${j.state}`}>{STATE_LABEL[j.state]}</span>
              </div>
              {(j.state === "running" || j.state === "queued") && (
                <div className="progress"><div style={{ width: `${j.progress}%` }} /><span>{j.message} · {Math.round(j.progress)}%</span></div>
              )}
              {j.state === "done" && <p className="muted small">{j.message}</p>}
              {j.state === "failed" && <p className="error-text small">{j.error}</p>}
              <p className="muted small">{new Date(j.created_at).toLocaleString()}</p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
