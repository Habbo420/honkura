import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, formatNumber, formatSize, type Book, type Job, type Page, type ProgressState } from "../api";
import { useAuth } from "../auth";
import EditDialog from "../components/EditDialog";
import { AddToFolder } from "../components/Folders";
import { SaveBook } from "../components/SaveOffline";
import LibraryButton from "../components/LibraryButton";
import { Cover, ErrorBox, Icon, Spinner } from "../components/ui";

export default function BookPage() {
  const id = Number(useParams().id);
  const { user } = useAuth();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [editing, setEditing] = useState(false);

  const book = useQuery({ queryKey: ["book", id], queryFn: () => api<Book>(`/books/${id}`) });
  const progress = useQuery({ queryKey: ["progress", "book", id], queryFn: () => api<ProgressState>(`/progress/books/${id}`) });

  if (book.isLoading) return <Spinner />;
  if (book.error || !book.data) return <ErrorBox error={book.error ?? "Not found"} />;
  const b = book.data;
  const formats = b.files.map((f) => f.format);
  const percent = progress.data?.latest?.percent;
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["book", id] });
    qc.invalidateQueries({ queryKey: ["library"] });
    qc.invalidateQueries({ queryKey: ["facets"] });
  };

  async function deleteBook() {
    if (!window.confirm(`Delete "${b.title}" and its files from the server, for everyone?`)) return;
    await api(`/books/${id}`, { method: "DELETE" });
    qc.invalidateQueries({ queryKey: ["library"] });
    navigate("/");
  }

  const readLabel = percent ? `Continue (${Math.round(percent)}%)` : "Read";
  return (
    <div className="detail">
      <button className="btn ghost back" onClick={() => navigate(-1)}><Icon name="back" size={18} /> Back</button>
      <div className="detail-head">
        <Cover url={b.cover_url} title={b.title} className="detail-cover" />
        <div className="detail-info">
          <h1>{b.title}</h1>
          {b.authors.length > 0 && (
            <p className="byline">{b.authors.map((a, i) => (
              <span key={a}>{i > 0 && ", "}<Link to={`/?author=${encodeURIComponent(a)}`}>{a}</Link></span>
            ))}</p>
          )}
          {b.series_name && (
            <p><Link to={`/?series=${encodeURIComponent(b.series_name)}`}>{b.series_name}</Link>
              {b.series_index != null && ` · book ${formatNumber(b.series_index)}`}</p>
          )}
          <p className="muted">
            {[b.publisher, b.language?.toUpperCase(), b.isbn && `ISBN ${b.isbn}`, b.rating != null && `${b.rating}/10`].filter(Boolean).join(" · ")}
          </p>
          {b.tags.length > 0 && <div className="tags">{b.tags.map((t) => <Link key={t} className="tag" to={`/?tag=${encodeURIComponent(t)}`}>{t}</Link>)}</div>}
          <div className="actions">
            {formats.includes("epub") && <Link className="btn primary" to={`/read/book/${b.id}`}><Icon name="book" size={18} /> {readLabel}</Link>}
            {formats.includes("pdf") && (
              <Link className={`btn ${formats.includes("epub") ? "" : "primary"}`} to={`/read/pdf/${b.id}`}>
                <Icon name="book" size={18} /> {formats.includes("epub") ? "Read PDF" : readLabel}
              </Link>
            )}
            <SaveBook book={b} />
            <LibraryButton kind="book" id={b.id} inLibrary={b.in_library} queryKey={["book", id]} />
            <AddToFolder refItem={{ book_id: b.id }} />
            {user?.role === "admin" && (
              <>
                <button className="btn ghost" onClick={() => setEditing(true)}><Icon name="edit" size={18} /> Edit</button>
                <button className="btn ghost danger" onClick={deleteBook}><Icon name="trash" size={18} /> Delete</button>
              </>
            )}
          </div>
          {formats.includes("pdf") && !formats.includes("epub") && (user?.can_download || user?.role === "admin") && (
            <ConvertBox bookId={b.id} onDone={refresh} />
          )}
          <div className="files">
            {b.files.map((f) => (
              <a key={f.format} href={f.url} download className="file-chip">
                <Icon name="download" size={16} /> {f.format.toUpperCase()} <span className="muted small">{formatSize(f.size)}</span>
              </a>
            ))}
          </div>
          {b.summary && <p className="summary">{b.summary}</p>}
        </div>
      </div>

      {editing && (
        <EditDialog title="Edit book" onClose={() => setEditing(false)}
          fields={[
            { key: "title", label: "Title", value: b.title },
            { key: "authors", label: "Authors", type: "list", value: b.authors },
            { key: "series_name", label: "Series", value: b.series_name },
            { key: "series_index", label: "Number in series", type: "number", value: b.series_index },
            { key: "publisher", label: "Publisher", value: b.publisher },
            { key: "language", label: "Language code", value: b.language },
            { key: "isbn", label: "ISBN", value: b.isbn },
            { key: "rating", label: "Rating (0–10)", type: "number", value: b.rating },
            { key: "tags", label: "Tags", type: "list", value: b.tags },
            { key: "summary", label: "Summary", type: "textarea", value: b.summary },
          ]}
          onSave={async (v) => { await api(`/books/${id}`, { method: "PATCH", body: v }); refresh(); }} />
      )}
    </div>
  );
}

/** "Convert to EPUB" with live progress, like Calibre's Convert books. */
function ConvertBox({ bookId, onDone }: { bookId: number; onDone: () => void }) {
  const [jobId, setJobId] = useState<number | null>(null);
  const [error, setError] = useState<unknown>(null);
  const engines = useQuery({
    queryKey: ["engines"],
    queryFn: () => api<{ calibre: boolean; calibre_version: string | null }>("/convert/engines"),
    staleTime: Infinity,
  });
  // Pick up a conversion that is already running (for example after a page reload).
  const existing = useQuery({
    queryKey: ["jobs", "active"],
    queryFn: () => api<Page<Job>>("/jobs?page_size=50"),
    enabled: jobId === null,
  });
  useEffect(() => {
    const running = existing.data?.items.find((j) => j.book_id === bookId && j.kind === "convert" && (j.state === "queued" || j.state === "running"));
    if (running) setJobId(running.id);
  }, [existing.data, bookId]);

  const job = useQuery({
    queryKey: ["job", jobId],
    queryFn: () => api<Job>(`/jobs/${jobId}`),
    enabled: jobId !== null,
    refetchInterval: (q) => (q.state.data && ["done", "failed"].includes(q.state.data.state) ? false : 1000),
  });
  const finished = useRef(false);
  useEffect(() => {
    if (job.data?.state === "done" && !finished.current) {
      finished.current = true; // refresh the book page once
      onDone();
    }
  }, [job.data?.state, onDone]);

  async function start(engine: string) {
    setError(null);
    try {
      const j = await api<Job>(`/books/${bookId}/convert`, { body: { to: "epub", engine } });
      setJobId(j.id);
    } catch (e) {
      setError(e);
    }
  }

  const j = job.data;
  const active = j && (j.state === "queued" || j.state === "running");
  return (
    <div className="convert-box">
      {!active && j?.state !== "done" && (
        <>
          <div className="row">
            <button className="btn" onClick={() => start("auto")}><Icon name="convert" size={18} /> Convert to EPUB</button>
            {engines.data?.calibre && <button className="btn ghost small" onClick={() => start("builtin")}>Use the simple converter</button>}
          </div>
          <p className="muted small">
            {engines.data?.calibre
              ? `Uses Calibre ${engines.data.calibre_version ?? ""} on the server. The PDF is kept.`
              : "Uses the built-in converter: text only, no pictures. Install Calibre on the server for better results. The PDF is kept."}
          </p>
        </>
      )}
      {active && (
        <div className="progress"><div style={{ width: `${j.progress}%` }} /><span>{j.message ?? "Converting"} · {Math.round(j.progress)}%</span></div>
      )}
      {j?.state === "failed" && <ErrorBox error={j.error} />}
      {j?.state === "done" && <p className="ok">{j.message}</p>}
      <ErrorBox error={error} />
    </div>
  );
}
