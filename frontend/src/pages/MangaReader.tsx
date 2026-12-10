import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, deviceName, formatNumber, type ChapterDetail } from "../api";
import { ErrorBox, Icon, Spinner } from "../components/ui";

// ---------- settings (modelled on the Mihon reader) ----------

type Mode = "default" | "ltr" | "rtl" | "vertical" | "webtoon" | "webtoon-gaps";
type Orientation = "default" | "free" | "portrait" | "landscape" | "locked-portrait" | "locked-landscape" | "reverse-portrait";
type Nav = "default" | "lshaped" | "kindle" | "edge" | "leftright" | "disabled";
type Scale = "fit-screen" | "stretch" | "fit-width" | "fit-height" | "original";
type Bg = "black" | "gray" | "white";
type Settings = {
  mode: Mode; orientation: Orientation;           // remembered per series
  nav: Nav; invertTap: boolean; scale: Scale; bg: Bg; showPage: boolean; keepAwake: boolean; autoNext: boolean; padding: number;
};
const GLOBAL_KEY = "honkura-reader-v2";
const DEFAULTS: Settings = {
  mode: "default", orientation: "default", nav: "default", invertTap: false, scale: "fit-screen", bg: "black",
  showPage: true, keepAwake: false, autoNext: true, padding: 0,
};

function loadSettings(seriesId: number | undefined): Settings {
  const read = (k: string) => { try { return JSON.parse(localStorage.getItem(k) ?? "{}"); } catch { return {}; } };
  const { mode: _m, orientation: _o, ...global } = read(GLOBAL_KEY);
  const perSeries = seriesId ? read(`${GLOBAL_KEY}-s${seriesId}`) : {};
  return { ...DEFAULTS, ...global, ...perSeries };
}
function storeSettings(seriesId: number | undefined, s: Settings) {
  const { mode, orientation, ...global } = s;
  localStorage.setItem(GLOBAL_KEY, JSON.stringify(global));
  if (seriesId) localStorage.setItem(`${GLOBAL_KEY}-s${seriesId}`, JSON.stringify({ mode, orientation }));
}

const PRELOAD = 2;
const COUNTDOWN = 3;
type Action = "prev" | "next" | "menu";

/** What a tap at (x, y), both 0..1 across the screen, does. Zones are written for left-to-right and mirrored for right-to-left. */
function zone(nav: Nav, x: number, y: number, rtl: boolean, invert: boolean): Action {
  const fx = rtl ? 1 - x : x;
  let a: Action;
  switch (nav) {
    case "disabled": return "menu";
    case "lshaped":
      a = y <= 0.33 ? "prev" : y >= 0.66 ? "next" : fx < 0.33 ? "prev" : fx > 0.67 ? "next" : "menu"; break;
    case "kindle":
      a = y < 0.12 ? "menu" : fx < 0.25 ? "prev" : "next"; break;
    case "edge":
      a = fx < 0.15 ? "prev" : fx > 0.85 ? "next" : "menu"; break;
    case "leftright":
      a = fx > 0.4 && fx < 0.6 && y > 0.4 && y < 0.6 ? "menu" : fx < 0.5 ? "prev" : "next"; break;
    default:
      a = fx < 0.33 ? "prev" : fx > 0.67 ? "next" : "menu";
  }
  return invert && a !== "menu" ? (a === "prev" ? "next" : "prev") : a;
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
  const [sheet, setSheet] = useState(false);
  const [settings, setSettings] = useState<Settings>(() => loadSettings(undefined));
  const seriesId = chapter.data?.series_id;
  const mode: Exclude<Mode, "default"> = settings.mode === "default" ? "rtl" : settings.mode;
  const webtoon = mode === "webtoon" || mode === "webtoon-gaps";
  const rtl = mode === "rtl";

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
    if (webtoon) return;
    for (let i = page; i < Math.min(count, page + PRELOAD); i++) {
      const img = new Image();
      img.src = urls[i];
    }
  }, [page, count, urls, webtoon]);

  // Near the end: get the next chapter's pages ready, so moving on is instant.
  const nextId = chapter.data?.next_id ?? null;
  useEffect(() => {
    if (!nextId || !count || page < count - 2) return;
    qc.prefetchQuery({ queryKey: ["chapter", nextId], queryFn: () => api<ChapterDetail>(`/chapters/${nextId}`) });
    qc.fetchQuery({ queryKey: ["pages", nextId], queryFn: () => api<{ count: number; urls: string[] }>(`/chapters/${nextId}/pages`) })
      .then((p) => { const img = new Image(); img.src = p.urls[0]; }).catch(() => undefined);
  }, [nextId, page, count, qc]);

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

  // ----- screen: full screen, keep awake, rotation -----
  const [full, setFull] = useState(!!document.fullscreenElement);
  useEffect(() => {
    const on = () => setFull(!!document.fullscreenElement);
    document.addEventListener("fullscreenchange", on);
    return () => document.removeEventListener("fullscreenchange", on);
  }, []);
  function toggleFull() {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => undefined);
    else document.documentElement.requestFullscreen().catch(() => undefined);
  }
  useEffect(() => {
    if (!settings.keepAwake || !("wakeLock" in navigator)) return;
    let lock: WakeLockSentinel | null = null;
    const get = () => navigator.wakeLock.request("screen").then((l) => { lock = l; }).catch(() => undefined);
    get();
    const vis = () => { if (document.visibilityState === "visible") get(); };
    document.addEventListener("visibilitychange", vis);
    return () => { document.removeEventListener("visibilitychange", vis); lock?.release().catch(() => undefined); };
  }, [settings.keepAwake]);
  useEffect(() => {
    const o = screen.orientation as ScreenOrientation & { lock?: (t: string) => Promise<void> };
    const wanted: Record<Orientation, string | null> = {
      default: null, free: null, portrait: "portrait", landscape: "landscape",
      "locked-portrait": "portrait-primary", "locked-landscape": "landscape-primary", "reverse-portrait": "portrait-secondary",
    };
    const w = wanted[settings.orientation];
    if (w && o?.lock) o.lock(w).catch(() => undefined);  // most phones only allow this in full screen
    else o?.unlock?.();
    return () => { o?.unlock?.(); };
  }, [settings.orientation]);

  // ----- keyboard -----
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement) return;
      if (e.key === "Escape") { if (sheet) setSheet(false); else exit(); return; }
      if (e.key === "m") { setControls((c) => !c); return; }
      if (e.key === "f") { toggleFull(); return; }
      if (webtoon) return; // the browser scrolls
      if (mode === "vertical") {
        if (e.key === "ArrowDown" || e.key === " " || e.key === "PageDown") { e.preventDefault(); next(); }
        else if (e.key === "ArrowUp" || e.key === "PageUp") { e.preventDefault(); prev(); }
        return;
      }
      if (e.key === "ArrowRight") { e.preventDefault(); if (rtl) prev(); else next(); }
      else if (e.key === "ArrowLeft") { e.preventDefault(); if (rtl) next(); else prev(); }
      else if (e.key === " " || e.key === "PageDown" || e.key === "ArrowDown") { e.preventDefault(); next(); }
      else if (e.key === "PageUp" || e.key === "ArrowUp") { e.preventDefault(); prev(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [mode, webtoon, rtl, next, prev, exit, sheet]);

  function change(patch: Partial<Settings>) {
    const s = { ...settings, ...patch };
    setSettings(s);
    storeSettings(seriesId, s);
  }

  // ----- taps and swipes (paged modes) -----
  const touch = useRef<{ x: number; y: number; n: number } | null>(null);
  const swiped = useRef(false);
  function onTouchStart(e: React.TouchEvent) { touch.current = { x: e.touches[0].clientX, y: e.touches[0].clientY, n: e.touches.length }; }
  function onTouchEnd(e: React.TouchEvent) {
    const t = touch.current;
    touch.current = null;
    if (!t || t.n > 1 || e.touches.length) return;
    const dx = e.changedTouches[0].clientX - t.x, dy = e.changedTouches[0].clientY - t.y;
    const vertical = mode === "vertical";
    const main = vertical ? dy : dx, cross = vertical ? dx : dy;
    if (Math.abs(main) < 60 || Math.abs(main) < Math.abs(cross) * 1.5) return;
    swiped.current = true;
    setTimeout(() => { swiped.current = false; }, 350);
    const forward = vertical ? main < 0 : rtl ? main > 0 : main < 0;
    if (forward) next(); else prev();
  }
  function onTap(e: React.MouseEvent) {
    if (swiped.current) return;
    const a = zone(settings.nav, e.clientX / window.innerWidth, e.clientY / window.innerHeight, rtl, settings.invertTap);
    if (a === "menu") setControls((c) => !c);
    else if (controls) setControls(false);
    else if (a === "next") next(); else prev();
  }

  if (chapter.error || pages.error) return <div className="reader-error"><ErrorBox error={chapter.error ?? pages.error} /><button className="btn" onClick={exit}>Back</button></div>;
  if (!chapter.data || !pages.data) return <div className="reader"><Spinner full /></div>;
  const c = chapter.data;
  const endCard = (active: boolean) => (
    <EndCard chapter={c} active={active && settings.autoNext} onNext={() => goChapter(c.next_id)} onExit={exit} />
  );

  return (
    <div className={`reader manga scale-${settings.scale} bg-${settings.bg}`}>
      {webtoon ? (
        <Webtoon key={chapterId} urls={urls} startPage={page} onPage={setPage} onTap={(e) => {
          const a = zone(settings.nav, e.clientX / window.innerWidth, e.clientY / window.innerHeight, false, settings.invertTap);
          if (a === "menu") setControls((v) => !v);
          else if (controls) setControls(false);
          else (e.currentTarget as HTMLElement).scrollBy({ top: (a === "next" ? 1 : -1) * window.innerHeight * 0.8, behavior: "smooth" });
        }} gaps={mode === "webtoon-gaps"} padding={settings.padding} footer={(visible) => endCard(visible)}
          onFooterVisible={(v) => v && page < count && setPage(count)} />
      ) : (
        <div className="page-stage" onClick={onTap} onTouchStart={onTouchStart} onTouchEnd={onTouchEnd}>
          {atEnd ? endCard(true) : (
            <img key={urls[page - 1]} src={urls[page - 1]} alt={`Page ${page}`} className="manga-page" draggable={false} />
          )}
        </div>
      )}

      {!controls && !sheet && (
        <button className="reader-back" onClick={exit} aria-label="Back to series"><Icon name="back" size={22} /></button>
      )}
      {!controls && settings.showPage && !webtoon && !atEnd && <div className="page-pill">{page} / {count}</div>}
      {!controls && settings.showPage && webtoon && <div className="page-pill">{page} / {count}</div>}

      {controls && (
        <>
          <div className="reader-bar top">
            <button className="icon-btn" onClick={exit} aria-label="Back to series"><Icon name="back" /></button>
            <div className="reader-title">
              <strong>{c.series_title}</strong>
              <span>Chapter {formatNumber(c.number)}{c.title ? ` · ${c.title}` : ""}</span>
            </div>
            <button className="icon-btn" onClick={toggleFull} aria-label={full ? "Leave full screen" : "Full screen"}>
              <Icon name={full ? "close" : "expand"} />
            </button>
            <button className="icon-btn" onClick={() => setSheet(true)} aria-label="Reader settings"><Icon name="settings" /></button>
          </div>
          <div className="reader-bar bottom">
            <div className="row">
              <button className="btn ghost small" disabled={!c.prev_id} onClick={() => goChapter(c.prev_id)}>Previous chapter</button>
              <input type="range" min={1} max={count} value={page} aria-label="Page"
                style={{ direction: rtl ? "rtl" : "ltr" }}
                onChange={(e) => { setAtEnd(false); setPage(Number(e.target.value)); if (webtoon) document.getElementById(`p${e.target.value}`)?.scrollIntoView(); }} />
              <span className="small">{page} / {count}</span>
              <button className="btn ghost small" disabled={!c.next_id} onClick={() => goChapter(c.next_id)}>Next chapter</button>
            </div>
          </div>
        </>
      )}
      {sheet && <ReaderSettings settings={settings} onChange={change} onClose={() => setSheet(false)} full={full} onFull={toggleFull} />}
    </div>
  );
}

function EndCard({ chapter, active, onNext, onExit }: { chapter: ChapterDetail; active: boolean; onNext: () => void; onExit: () => void }) {
  const [left, setLeft] = useState(COUNTDOWN);
  const [stopped, setStopped] = useState(false);
  const go = useRef(onNext);
  go.current = onNext;
  const counting = active && !stopped && !!chapter.next_id;
  useEffect(() => { if (!active) { setLeft(COUNTDOWN); setStopped(false); } }, [active]);
  useEffect(() => {
    if (!counting) return;
    if (left <= 0) { go.current(); return; }
    const t = setTimeout(() => setLeft((n) => n - 1), 1000);
    return () => clearTimeout(t);
  }, [counting, left]);
  return (
    <div className="end-card" onClick={(e) => e.stopPropagation()}>
      <p>End of chapter {formatNumber(chapter.number)}</p>
      {chapter.next_id ? (
        <>
          <button className="btn primary" onClick={onNext}>Next chapter{counting ? ` (${left})` : ""}</button>
          {counting && <button className="btn ghost" onClick={() => setStopped(true)}>Stay here</button>}
        </>
      ) : <p className="muted">This is the last chapter.</p>}
      <button className="btn" onClick={onExit}>Back to series</button>
    </div>
  );
}

/** Long strip: all pages in one scrolling column; the page counter follows the scroll. */
function Webtoon({ urls, startPage, onPage, onTap, footer, gaps, padding, onFooterVisible }: {
  urls: string[]; startPage: number; onPage: (n: number) => void; onTap: (e: React.MouseEvent) => void;
  footer: (visible: boolean) => React.ReactNode; gaps: boolean; padding: number; onFooterVisible: (v: boolean) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const foot = useRef<HTMLDivElement>(null);
  const [footVisible, setFootVisible] = useState(false);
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
  useEffect(() => {
    const el = foot.current;
    if (!el) return;
    const obs = new IntersectionObserver(([e]) => { setFootVisible(e.isIntersecting); onFooterVisible(e.isIntersecting); }, { threshold: 0.6 });
    obs.observe(el);
    return () => obs.disconnect();
  }, [onFooterVisible]);
  return (
    <div className={`webtoon${gaps ? " gaps" : ""}`} ref={ref} onClick={onTap} style={{ paddingInline: `${padding}%` }}>
      {urls.map((u, i) => <img key={u} id={`p${i + 1}`} data-n={i + 1} src={u} alt={`Page ${i + 1}`} loading={i < 3 ? "eager" : "lazy"} />)}
      <div ref={foot}>{footer(footVisible)}</div>
    </div>
  );
}

// ---------- settings sheet ----------

function ReaderSettings({ settings, onChange, onClose, full, onFull }: {
  settings: Settings; onChange: (p: Partial<Settings>) => void; onClose: () => void; full: boolean; onFull: () => void;
}) {
  const [tab, setTab] = useState<"reading" | "general" | "webtoon">("reading");
  const select = <K extends keyof Settings>({ label, k, options }: { label: string; k: K; options: [Settings[K], string][] }) => (
    <label className="sheet-row" key={label}>
      <span>{label}</span>
      <select value={String(settings[k])} onChange={(e) => {
        const o = options.find(([v]) => String(v) === e.target.value);
        if (o) onChange({ [k]: o[0] } as Partial<Settings>);
      }}>
        {options.map(([v, t]) => <option key={String(v)} value={String(v)}>{t}</option>)}
      </select>
    </label>
  );
  const sw = (label: string, checked: boolean, set: (v: boolean) => void) => (
    <label className="sheet-row" key={label}><span>{label}</span><input type="checkbox" checked={checked} onChange={(e) => set(e.target.checked)} /></label>
  );
  return (
    <div className="sheet-backdrop" onClick={onClose}>
      <div className="reader-sheet" role="dialog" aria-label="Reader settings" onClick={(e) => e.stopPropagation()}>
        <div className="sheet-head">
          <div className="segmented" role="tablist">
            <button role="tab" aria-selected={tab === "reading"} className={tab === "reading" ? "on" : ""} onClick={() => setTab("reading")}>Reading mode</button>
            <button role="tab" aria-selected={tab === "general"} className={tab === "general" ? "on" : ""} onClick={() => setTab("general")}>General</button>
            <button role="tab" aria-selected={tab === "webtoon"} className={tab === "webtoon" ? "on" : ""} onClick={() => setTab("webtoon")}>Long strip</button>
          </div>
          <button className="icon-btn" onClick={onClose} aria-label="Close settings"><Icon name="close" /></button>
        </div>
        {tab === "reading" && (
          <>
            {select({ label: "Reading mode", k: "mode", options: [
              ["default", "Default (right to left)"], ["ltr", "Left to right"], ["rtl", "Right to left"], ["vertical", "Vertical"],
              ["webtoon", "Long strip"], ["webtoon-gaps", "Long strip with gaps"]] })}
            {select({ label: "Orientation", k: "orientation", options: [
              ["default", "Default"], ["free", "Free"], ["portrait", "Portrait"], ["landscape", "Landscape"],
              ["locked-portrait", "Locked portrait"], ["locked-landscape", "Locked landscape"], ["reverse-portrait", "Reverse portrait"]] })}
            <p className="muted small sheet-note">Rotation locking only works in full screen on most phones, and not on every browser.</p>
            {select({ label: "Tap zones", k: "nav", options: [
              ["default", "Default"], ["lshaped", "L-shaped"], ["kindle", "Kindle-ish"], ["edge", "Edge"],
              ["leftright", "Right and left"], ["disabled", "Disabled"]] })}
            {sw("Invert tap zones", settings.invertTap, (v) => onChange({ invertTap: v }))}
            {select({ label: "Page scale", k: "scale", options: [
              ["fit-screen", "Fit screen"], ["stretch", "Stretch"], ["fit-width", "Fit width"],
              ["fit-height", "Fit height"], ["original", "Original size"]] })}
          </>
        )}
        {tab === "general" && (
          <>
            {select({ label: "Background color", k: "bg", options: [["black", "Black"], ["gray", "Gray"], ["white", "White"]] })}
            {sw("Show page number", settings.showPage, (v) => onChange({ showPage: v }))}
            {sw("Full screen", full, onFull)}
            {sw("Keep screen on", settings.keepAwake, (v) => onChange({ keepAwake: v }))}
            {sw("Go to the next chapter automatically", settings.autoNext, (v) => onChange({ autoNext: v }))}
          </>
        )}
        {tab === "webtoon" && (
          <>
            {select({ label: "Side padding", k: "padding", options: [[0, "None"], [5, "5%"], [10, "10%"], [15, "15%"], [20, "20%"], [25, "25%"]] })}
            <p className="muted small sheet-note">Long strip settings apply when the reading mode is Long strip. Tapping the top or bottom of the
              screen scrolls (the tap zones above apply).</p>
          </>
        )}
      </div>
    </div>
  );
}
