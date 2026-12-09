import { useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, formatNumber, qs, type RemoteSeriesDetail } from "../api";
import { useAuth } from "../auth";
import { Cover, ErrorBox, Icon, Spinner } from "../components/ui";

/** A series as the source shows it, before anything is added (B3), with add and download (B4). */
export default function SourceSeriesPage() {
  const sourceId = Number(useParams().sourceId);
  const remoteId = useSearchParams()[0].get("remote_id") ?? "";
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { user } = useAuth();
  const canDownload = !!user && (user.role === "admin" || user.can_download);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const key = ["source-series", sourceId, remoteId];
  const detail = useQuery({
    queryKey: key,
    queryFn: () => api<RemoteSeriesDetail>(`/sources/${sourceId}/series${qs({ remote_id: remoteId })}`),
  });
  const chapters = useMemo(() => [...(detail.data?.chapters ?? [])].reverse(), [detail.data]);

  if (detail.isLoading) return <Spinner />;
  if (detail.error || !detail.data) return <><ErrorBox error={detail.error} /><button className="btn" onClick={() => navigate(-1)}>Back</button></>;
  const d = detail.data;

  async function addToLibrary(): Promise<number> {
    const r = await api<{ series_id: number }>(`/sources/${sourceId}/add`, { body: { remote_id: remoteId } });
    qc.invalidateQueries({ queryKey: ["library"] });
    qc.invalidateQueries({ queryKey: ["facets"] });
    await qc.invalidateQueries({ queryKey: key });
    return r.series_id;
  }

  async function run(action: "add" | "all" | "selected") {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const seriesId = await addToLibrary();
      if (action === "add") {
        navigate(`/series/${seriesId}`);
        return;
      }
      // Map the source's chapter ids to the server's chapter ids.
      const fresh = await api<RemoteSeriesDetail>(`/sources/${sourceId}/series${qs({ remote_id: remoteId })}`);
      const ids = fresh.chapters.filter((c) => selected.has(c.remote_id) && c.chapter_id).map((c) => c.chapter_id!);
      const body = action === "all" ? { series_id: seriesId, all_missing: true } : { series_id: seriesId, chapter_ids: ids };
      const r = await api<{ queued: number }>("/downloads", { body });
      qc.invalidateQueries({ queryKey: ["jobs"] });
      setSelected(new Set());
      setNotice(r.queued ? `${r.queued} chapter${r.queued > 1 ? "s" : ""} added to the download queue.` : "Those chapters are already on the server or queued.");
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  const missing = d.chapters.filter((c) => !c.downloaded);

  // Read without adding or downloading: the server fetches the pages from the source as you go.
  async function readNow(c: { remote_id: string; chapter_id: number | null }) {
    setError(null);
    try {
      const id = c.chapter_id ?? (await api<{ chapter_id: number }>(`/sources/${sourceId}/read`, { body: { remote_id: remoteId, chapter_remote_id: c.remote_id } })).chapter_id;
      navigate(`/read/chapter/${id}`);
    } catch (e) {
      setError(e);
    }
  }
  return (
    <div className="detail">
      <button className="btn ghost back" onClick={() => navigate(-1)}><Icon name="back" size={18} /> Back</button>
      <div className="detail-head">
        <Cover url={d.cover_url} title={d.title} className="detail-cover" />
        <div className="detail-info">
          <h1>{d.title}</h1>
          {d.author && <p className="byline">{d.author}</p>}
          <p className="muted">{[d.status, `${d.chapters.length} chapter${d.chapters.length === 1 ? "" : "s"} available`].filter(Boolean).join(" · ")}</p>
          {d.tags.length > 0 && <div className="tags">{d.tags.map((t) => <span key={t} className="tag">{t}</span>)}</div>}
          <div className="actions">
            {d.in_library && d.series_id ? (
              <Link className="btn" to={`/series/${d.series_id}`}><Icon name="check" size={18} /> In library: open</Link>
            ) : (
              <button className="btn primary" disabled={busy} onClick={() => run("add")}><Icon name="plus" size={18} /> Add to library</button>
            )}
            {canDownload && missing.length > 0 && (
              <button className="btn" disabled={busy} onClick={() => run("all")}><Icon name="download" size={18} /> Download all ({missing.length})</button>
            )}
            {canDownload && selected.size > 0 && (
              <button className="btn" disabled={busy} onClick={() => run("selected")}>Download selected ({selected.size})</button>
            )}
            {d.url && <a className="btn ghost" href={d.url} target="_blank" rel="noreferrer noopener">Open on the source's website</a>}
          </div>
          {notice && <p className="ok">{notice} <Link to="/downloads">See downloads</Link></p>}
          <ErrorBox error={error} />
          {d.summary && <p className="summary">{d.summary}</p>}
        </div>
      </div>

      <div className="list-head"><h2>Chapters</h2></div>
      {d.chapters.length === 0 ? (
        <p className="muted">No chapters can be downloaded from this source. They may only be on an official website.</p>
      ) : (
        <ul className="chapters">
          {chapters.map((c) => (
            <li key={c.remote_id} className={c.downloaded ? "read" : ""}>
              {canDownload && !c.downloaded && (
                <input type="checkbox" className="pick" aria-label={`Select chapter ${formatNumber(c.number)}`}
                  checked={selected.has(c.remote_id)}
                  onChange={(e) => setSelected((s) => { const n = new Set(s); if (e.target.checked) n.add(c.remote_id); else n.delete(c.remote_id); return n; })} />
              )}
              <span className="chapter-link">
                <span className="ch-num">Chapter {formatNumber(c.number)}{c.volume ? ` · Vol. ${c.volume}` : ""}</span>
                {c.title && <span className="ch-title">{c.title}</span>}
                <span className="muted small">
                  {[c.language.toUpperCase(), c.group, c.page_count ? `${c.page_count} pages` : null,
                    c.published_at ? new Date(c.published_at).toLocaleDateString() : null, c.downloaded ? "on the server" : null]
                    .filter(Boolean).join(" · ")}
                </span>
              </span>
              <button className="btn small" onClick={() => readNow(c)}>Read</button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
