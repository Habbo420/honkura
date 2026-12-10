import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, formatNumber, formatSize, type Chapter, type ProgressState, type Series } from "../api";
import { useAuth } from "../auth";
import EditDialog from "../components/EditDialog";
import { AddToFolder } from "../components/Folders";
import LibraryButton from "../components/LibraryButton";
import { SeriesSources } from "../components/SeriesSources";
import { Cover, ErrorBox, Icon, Spinner } from "../components/ui";

export default function SeriesPage() {
  const id = Number(useParams().id);
  const { user } = useAuth();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [newestFirst, setNewestFirst] = useState(true);
  const [editing, setEditing] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const [checking, setChecking] = useState(false);

  const series = useQuery({ queryKey: ["series", id], queryFn: () => api<Series>(`/series/${id}`) });
  const chapters = useQuery({
    queryKey: ["chapters", id],
    queryFn: () => api<Chapter[]>(`/series/${id}/chapters`),
    // While downloads are running, keep the list fresh.
    refetchInterval: (q) => (q.state.data?.some((c) => c.download_state === "queued" || c.download_state === "running") ? 2000 : false),
  });
  const progress = useQuery({ queryKey: ["progress", "series", id], queryFn: () => api<ProgressState>(`/progress/series/${id}`) });

  if (series.isLoading) return <Spinner />;
  if (series.error || !series.data) return <ErrorBox error={series.error ?? "Not found"} />;
  const s = series.data;
  const list = chapters.data ?? [];
  const readable = list.filter((c) => c.downloaded || c.downloadable);  // not downloaded = read from the source

  // Continue where you stopped (any device), else the first unread chapter.
  const latest = progress.data?.latest;
  const resumeChapter = latest?.chapter_id ? readable.find((c) => c.id === latest.chapter_id) : undefined;
  const firstUnread = readable.find((c) => !c.read);
  let readTarget: { chapter: Chapter; page?: number; label: string } | null = null;
  if (resumeChapter && !(resumeChapter.read && firstUnread && firstUnread.number > resumeChapter.number)) {
    readTarget = { chapter: resumeChapter, page: latest?.page ?? undefined, label: `Continue chapter ${formatNumber(resumeChapter.number)}` };
  } else if (firstUnread) {
    readTarget = { chapter: firstUnread, label: firstUnread === readable[0] ? "Start reading" : `Read chapter ${formatNumber(firstUnread.number)}` };
  } else if (readable[0]) {
    readTarget = { chapter: readable[0], label: "Read again" };
  }

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["chapters", id] });
    qc.invalidateQueries({ queryKey: ["series", id] });
    qc.invalidateQueries({ queryKey: ["library"] });
  };
  async function mark(ids: number[], read: boolean) {
    if (!ids.length) return;
    await api("/chapters/read", { body: { chapter_ids: ids, read } });
    refresh();
  }
  const canDownload = !!user && (user.role === "admin" || user.can_download);
  async function download(ids: number[] | "missing") {
    setActionError(null);
    try {
      const r = await api<{ queued: number }>("/downloads", {
        body: ids === "missing" ? { series_id: id, all_missing: true } : { series_id: id, chapter_ids: ids },
      });
      setNotice(r.queued ? `${r.queued} chapter${r.queued > 1 ? "s" : ""} queued for download.` : "Nothing new to download.");
      refresh();
      qc.invalidateQueries({ queryKey: ["jobs"] });
    } catch (e) {
      setActionError(e);
    }
  }
  async function checkNew() {
    setChecking(true);
    setActionError(null);
    try {
      const r = await api<{ new_chapters: number }>(`/series/${id}/refresh`, { method: "POST" });
      setNotice(r.new_chapters ? `Found ${r.new_chapters} new chapter${r.new_chapters > 1 ? "s" : ""}.` : "No new chapters.");
      refresh();
    } catch (e) {
      setActionError(e);
    } finally {
      setChecking(false);
    }
  }

  async function follow(on: boolean) {
    setActionError(null);
    try {
      await api(`/series/${id}/follow`, { method: "PUT", body: { follow: on } });
      qc.invalidateQueries({ queryKey: ["follow-status"] });
      setNotice(on ? "Following: new chapters will be downloaded when they come out." : "Not following any more.");
      refresh();
    } catch (e) {
      setActionError(e);
    }
  }

  async function deleteSeries() {
    if (!window.confirm(`Delete "${s.title}" and all its chapter files from the server, for everyone?`)) return;
    await api(`/series/${id}`, { method: "DELETE" });
    qc.invalidateQueries({ queryKey: ["library"] });
    navigate("/");
  }

  const shown = newestFirst ? [...list].reverse() : list;
  return (
    <div className="detail">
      <button className="btn ghost back" onClick={() => navigate(-1)}><Icon name="back" size={18} /> Back</button>
      <div className="detail-head">
        <Cover url={s.cover_url} title={s.title} className="detail-cover" />
        <div className="detail-info">
          <h1>{s.title}</h1>
          {s.author && <p className="byline">{s.author}</p>}
          <p className="muted">
            {[s.status, s.language?.toUpperCase(), `${s.chapter_count} chapter${s.chapter_count === 1 ? "" : "s"}`, s.unread_count ? `${s.unread_count} unread` : null]
              .filter(Boolean).join(" · ")}
          </p>
          {s.tags.length > 0 && <div className="tags">{s.tags.map((t) => <Link key={t} className="tag" to={`/?tag=${encodeURIComponent(t)}`}>{t}</Link>)}</div>}
          {!readTarget && s.sources.length === 0 && (
            <p className="notice">
              There is nothing to read here yet. This series came from MangaDex, which Honkura no longer includes, so its chapters can't be fetched.
              {user?.role === "admin" ? " Scroll down to Sources and choose \"Link to a source\" to find it in one of your extensions." : " Ask the admin to link it to an extension."}
            </p>
          )}
          <div className="actions">
            {readTarget && (
              <Link className="btn primary" to={`/read/chapter/${readTarget.chapter.id}${readTarget.page ? `?page=${readTarget.page}` : ""}`}>
                <Icon name="play" size={18} /> {readTarget.label}
              </Link>
            )}
            <LibraryButton kind="series" id={s.id} inLibrary={s.in_library} queryKey={["series", id]} />
            {s.sources.length > 0 && (
              <button className={`btn ${s.follow_new_chapters ? "on" : ""}`} aria-pressed={s.follow_new_chapters}
                title="Check for new chapters on a timer and download them" onClick={() => follow(!s.follow_new_chapters)}>
                <Icon name={s.follow_new_chapters ? "check" : "bell"} size={18} /> {s.follow_new_chapters ? "Following" : "Follow"}
              </button>
            )}
            <AddToFolder refItem={{ series_id: s.id }} />
            {user?.role === "admin" && (
              <>
                <button className="btn ghost" onClick={() => setEditing(true)}><Icon name="edit" size={18} /> Edit</button>
                <button className="btn ghost danger" onClick={deleteSeries}><Icon name="trash" size={18} /> Delete</button>
              </>
            )}
          </div>
          {s.sources.length > 0 && (
            <div className="actions">
              {canDownload && list.some((c) => !c.downloaded && c.downloadable && !c.download_state) && (
                <button className="btn" onClick={() => download("missing")}>
                  <Icon name="download" size={18} /> Download missing ({list.filter((c) => !c.downloaded && c.downloadable && !c.download_state).length})
                </button>
              )}
              <button className="btn ghost" onClick={checkNew} disabled={checking}>{checking ? "Checking…" : "Check for new chapters"}</button>
              <span className="muted small">From {s.sources.map((x) => x.name).join(", ")}</span>
            </div>
          )}
          {notice && <p className="ok">{notice} {/queued/.test(notice) && <Link to="/downloads">See downloads</Link>}</p>}
          <ErrorBox error={actionError} />
          {s.summary && <p className="summary">{s.summary}</p>}
        </div>
      </div>

      <div className="list-head">
        <h2>Chapters</h2>
        <div className="list-tools">
          <button className="btn ghost small" onClick={() => setNewestFirst(!newestFirst)}>{newestFirst ? "Newest first" : "Oldest first"}</button>
          <button className="btn ghost small" onClick={() => mark(readable.filter((c) => !c.read).map((c) => c.id), true)}>Mark all read</button>
        </div>
      </div>
      <ErrorBox error={chapters.error} />
      <ul className="chapters">
        {shown.map((c) => (
          <li key={c.id} className={c.read ? "read" : ""}>
            {c.downloaded || c.downloadable ? (
              <Link to={`/read/chapter/${c.id}${c.last_page && !c.read ? `?page=${c.last_page}` : ""}`} className="chapter-link">
                <span className="ch-num">Chapter {formatNumber(c.number)}</span>
                {c.title && <span className="ch-title">{c.title}</span>}
                <span className="muted small">
                  {[c.language?.toUpperCase(), c.downloaded ? null : c.group, c.page_count ? `${c.page_count} pages` : null, formatSize(c.size),
                    c.downloaded ? null : c.download_state === "queued" ? "waiting to download" : c.download_state === "running" ? "downloading…"
                      : c.download_state === "paused" ? "download paused" : c.download_state === "failed" ? "download failed" : "read online",
                    c.last_page && !c.read ? `stopped at page ${c.last_page}` : null].filter(Boolean).join(" · ")}
                </span>
              </Link>
            ) : (
              <span className="chapter-link disabled">
                <span className="ch-num">Chapter {formatNumber(c.number)}</span>
                {c.title && <span className="ch-title">{c.title}</span>}
                <span className="muted small">{[c.language?.toUpperCase(), "not on the server"].filter(Boolean).join(" · ")}</span>
              </span>
            )}
            {!c.downloaded && c.downloadable && canDownload && (!c.download_state || c.download_state === "failed") && (
              <button className="icon-btn" title="Download" aria-label={`Download chapter ${formatNumber(c.number)}`} onClick={() => download([c.id])}>
                <Icon name="download" size={18} />
              </button>
            )}
            <button className="icon-btn" title={c.read ? "Mark unread" : "Mark read"} aria-label={c.read ? "Mark unread" : "Mark read"}
              onClick={() => mark([c.id], !c.read)}>
              <Icon name={c.read ? "check" : "eye"} size={18} />
            </button>
          </li>
        ))}
      </ul>

      {(s.sources.length > 0 || user?.role === "admin" || canDownload) && <SeriesSources series={s} onChange={refresh} />}

      {editing && (
        <EditDialog title="Edit series" onClose={() => setEditing(false)}
          fields={[
            { key: "title", label: "Title", value: s.title },
            { key: "alt_titles", label: "Other titles", type: "list", value: s.alt_titles },
            { key: "author", label: "Author", value: s.author },
            { key: "status", label: "Status (ongoing, completed…)", value: s.status },
            { key: "language", label: "Language code", value: s.language },
            { key: "tags", label: "Tags", type: "list", value: s.tags },
            { key: "summary", label: "Summary", type: "textarea", value: s.summary },
          ]}
          onSave={async (v) => { await api(`/series/${id}`, { method: "PATCH", body: v }); refresh(); }} />
      )}
    </div>
  );
}
