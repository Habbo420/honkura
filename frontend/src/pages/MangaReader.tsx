import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, deviceName, formatNumber, type ChapterDetail } from "../api";
import { ErrorBox, Icon, Spinner } from "../components/ui";

type Mode = "rtl" | "ltr" | "vertical";
type Fit = "height" | "width" | "original";
type Settings = { mode: Mode; fit: Fit };

const PRELOAD = 2;

function loadSettings(seriesId: number | undefined): Settings {
  const global = JSON.parse(localStorage.getItem("honkura-reader") ?? "{}");
  const perSeries = seriesId ? JSON.parse(localStorage.getItem(`honkura-reader-${seriesId}`) ?? "{}") : {};
  return { mode: "rtl", fit: "height", ...global, ...perSeries };
}

export default function MangaReader() {
  const chapterId = Number(useParams().chapterId);
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const qc = useQueryClient();

  const chapter = useQuery({ queryKey: ["chapter", chapterId], queryFn: () => api<ChapterDetail>(`/chapters/${chapterId}`) });
  const pages = useQuery({
    queryKey: ["pages", chapterId],
    queryFn: () => api<{ count: number; urls: string[] }>(`/chapters/${chapterId}/pages`),
  });

  const [page, setPage] = useState(() => Math.max(1, Number(params.get("page")) || 1));
  const [atEnd, setAtEnd] = useState(false);
  const [controls, setControls] = useState(false);
  const [settings, setSettings] = useState<Settings>(() => loadSettings(undefined));
  const seriesId = chapter.data?.series_id;

  useEffect(() => { if (seriesId) setSettings(loadSettings(seriesId)); }, [seriesId]);
  // New chapter: start at the requested page (or 1).
  useEffect(() => { setPage(Math.max(1, Number(params.get("page")) || 1)); setAtEnd(false); }, [chapterId, params]);

  const count = pages.data?.count ?? 0;
  const urls = pages.data?.urls ?? [];

  // Save the position a moment after the page changes.
  const markedRead = useRef(false);
  useEffect(() => { markedRead.current = false; }, [chapterId]);
  useEffect(() => {
    if (!seriesId || !count) return;
    const t = setTimeout(() => {
      api(`/progress/series/${seriesId}`, {
        method: "PUT",
        body: { device: deviceName(), chapter_id: chapterId, page, percent: (page / count) * 100, updated_at: new Date().toISOString() },
      }).then(() => {
        qc.invalidateQueries({ queryKey: ["progress", "series", seriesId] });
        qc.invalidateQueries({ queryKey: ["chapters", seriesId] });
      }).catch(() => undefined);
    }, 800);
    if (page >= count && !markedRead.current) {
      markedRead.current = true;
      api("/chapters/read", { body: { chapter_ids: [chapterId], read: true } }).then(() => {
        qc.invalidateQueries({ queryKey: ["chapters", seriesId] });
        qc.invalidateQueries({ queryKey: ["series", seriesId] });
        qc.invalidateQueries({ queryKey: ["library"] });
      }).catch(() => undefined);
    }
    return () => clearTimeout(t);
  }, [page, count, chapterId, seriesId, qc]);

  // Preload the next pages so turning is instant.
  useEffect(() => {
    for (let i = page; i < Math.min(count, page + PRELOAD); i++) {
      const img = new Image();
      img.src = urls[i];
    }
  }, [page, count, urls]);

  const goChapter = useCallback((id: number | null) => {
    if (id) navigate(`/read/chapter/${id}`, { replace: true });
  }, [navigate]);
  const exit = useCallback(() => {
    if (seriesId) navigate(`/series/${seriesId}`, { replace: true }); else navigate(-1);
  }, [navigate, seriesId]);

  const next = useCallback(() => {
    if (page < count) setPage(page + 1);
    else if (atEnd) goChapter(chapter.data?.next_id ?? null);
    else setAtEnd(true);
  }, [page, count, atEnd, goChapter, chapter.data]);
  const prev = useCallback(() => {
    if (atEnd) setAtEnd(false);
    else if (page > 1) setPage(page - 1);
    else if (chapter.data?.prev_id) goChapter(chapter.data.prev_id);
  }, [page, atEnd, goChapter, chapter.data]);

  // Keyboard: arrows follow the reading direction; space and page down always go forward.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement) return;
      const rtl = settings.mode === "rtl";
      if (settings.mode === "vertical") {
        if (e.key === "Escape") exit();
        return; // the browser scrolls
      }
      if (e.key === "ArrowRight") { e.preventDefault(); if (rtl) prev(); else next(); }
      else if (e.key === "ArrowLeft") { e.preventDefault(); if (rtl) next(); else prev(); }
      else if (e.key === " " || e.key === "PageDown" || e.key === "ArrowDown") { e.preventDefault(); next(); }
      else if (e.key === "PageUp" || e.key === "ArrowUp") { e.preventDefault(); prev(); }
      else if (e.key === "Escape") exit();
      else if (e.key === "m") setControls((c) => !c);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [settings.mode, next, prev, exit]);

  function save(s: Settings) {
    setSettings(s);
    if (seriesId) localStorage.setItem(`honkura-reader-${seriesId}`, JSON.stringify(s));
    localStorage.setItem("honkura-reader", JSON.stringify(s));
  }

  function onTap(e: React.MouseEvent) {
    const x = e.clientX / window.innerWidth;
    if (x > 0.33 && x < 0.67) { setControls((c) => !c); return; }
    const left = x <= 0.33;
    // Right-to-left: the left side goes forward.
    if (settings.mode === "rtl" ? left : !left) next(); else prev();
  }

  if (chapter.error || pages.error) return <div className="reader-error"><ErrorBox error={chapter.error ?? pages.error} /><button className="btn" onClick={exit}>Back</button></div>;
  if (!chapter.data || !pages.data) return <div className="reader"><Spinner full /></div>;
  const c = chapter.data;

  return (
    <div className={`reader manga fit-${settings.fit} mode-${settings.mode}`}>
      {settings.mode === "vertical" ? (
        <Webtoon urls={urls} startPage={page} onPage={setPage} onTap={() => setControls((v) => !v)}
          footer={<EndCard chapter={c} onNext={() => goChapter(c.next_id)} onExit={exit} />} />
      ) : (
        <div className="page-stage" onClick={onTap}>
          {atEnd ? <EndCard chapter={c} onNext={() => goChapter(c.next_id)} onExit={exit} /> : (
            <img key={urls[page - 1]} src={urls[page - 1]} alt={`Page ${page}`} className="manga-page" draggable={false} />
          )}
        </div>
      )}

      {!controls && settings.mode !== "vertical" && !atEnd && <div className="page-pill">{page} / {count}</div>}

      {controls && (
        <>
          <div className="reader-bar top">
            <button className="icon-btn" onClick={exit} aria-label="Back to series"><Icon name="back" /></button>
            <div className="reader-title">
              <strong>{c.series_title}</strong>
              <span>Chapter {formatNumber(c.number)}{c.title ? ` · ${c.title}` : ""}</span>
            </div>
          </div>
          <div className="reader-bar bottom">
            <div className="row">
              <button className="btn ghost small" disabled={!c.prev_id} onClick={() => goChapter(c.prev_id)}>Previous chapter</button>
              <input type="range" min={1} max={count} value={page} aria-label="Page"
                style={{ direction: settings.mode === "rtl" ? "rtl" : "ltr" }}
                onChange={(e) => { setAtEnd(false); setPage(Number(e.target.value)); if (settings.mode === "vertical") document.getElementById(`p${e.target.value}`)?.scrollIntoView(); }} />
              <span className="small">{page} / {count}</span>
              <button className="btn ghost small" disabled={!c.next_id} onClick={() => goChapter(c.next_id)}>Next chapter</button>
            </div>
            <div className="row">
              <select value={settings.mode} onChange={(e) => save({ ...settings, mode: e.target.value as Mode })} aria-label="Reading mode">
                <option value="rtl">Right to left (manga)</option>
                <option value="ltr">Left to right (comics)</option>
                <option value="vertical">Vertical scroll (webtoon)</option>
              </select>
              <select value={settings.fit} onChange={(e) => save({ ...settings, fit: e.target.value as Fit })} aria-label="Page fit">
                <option value="height">Fit height</option>
                <option value="width">Fit width</option>
                <option value="original">Original size</option>
              </select>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

function EndCard({ chapter, onNext, onExit }: { chapter: ChapterDetail; onNext: () => void; onExit: () => void }) {
  return (
    <div className="end-card" onClick={(e) => e.stopPropagation()}>
      <p>End of chapter {formatNumber(chapter.number)}</p>
      {chapter.next_id ? <button className="btn primary" onClick={onNext}>Next chapter</button> : <p className="muted">This is the last chapter on the server.</p>}
      <button className="btn" onClick={onExit}>Back to series</button>
    </div>
  );
}

/** Webtoon mode: all pages in one long strip; the page counter follows the scroll. */
function Webtoon({ urls, startPage, onPage, onTap, footer }: {
  urls: string[]; startPage: number; onPage: (n: number) => void; onTap: () => void; footer: React.ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (startPage > 1) document.getElementById(`p${startPage}`)?.scrollIntoView();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [urls]);
  useEffect(() => {
    const root = ref.current;
    if (!root) return;
    const obs = new IntersectionObserver((entries) => {
      for (const e of entries) if (e.isIntersecting) onPage(Number((e.target as HTMLElement).dataset.n));
    }, { rootMargin: "-45% 0px -45% 0px" });
    root.querySelectorAll("img").forEach((img) => obs.observe(img));
    return () => obs.disconnect();
  }, [urls, onPage]);
  return (
    <div className="webtoon" ref={ref} onClick={onTap}>
      {urls.map((u, i) => <img key={u} id={`p${i + 1}`} data-n={i + 1} src={u} alt={`Page ${i + 1}`} loading={i < 3 ? "eager" : "lazy"} />)}
      {footer}
    </div>
  );
}
