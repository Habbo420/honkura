import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, deviceName, formatNumber, type ChapterDetail } from "../api";
import { ErrorBox, Icon, Spinner } from "../components/ui";
import { Check, Chips, FloatingBack, ReaderSeek, ReaderSheet, ReaderTop, SheetSlider, SheetTitle, useFullscreen, useWakeLock } from "../components/readerkit";

// ---------- settings (modelled on the Mihon reader) ----------

type Mode = "default" | "ltr" | "rtl" | "vertical" | "webtoon" | "webtoon-gaps";
type Orientation = "default" | "free" | "portrait" | "landscape" | "locked-portrait" | "locked-landscape" | "reverse-portrait";
type Nav = "default" | "lshaped" | "kindle" | "edge" | "leftright" | "disabled";
type Scale = "fit-screen" | "stretch" | "fit-width" | "fit-height" | "original";
type Bg = "black" | "gray" | "white" | "auto";
type Settings = {
  mode: Mode; orientation: Orientation;           // remembered per series
  nav: Nav; invertTap: boolean; scale: Scale; bg: Bg; showPage: boolean; keepAwake: boolean; autoNext: boolean; padding: number; animate: boolean;
  customBrightness: boolean; brightness: number; customColor: boolean; colorHex: string; colorAlpha: number; grayscale: boolean; inverted: boolean;
};
const GLOBAL_KEY = "honkura-reader-v2";
const DEFAULTS: Settings = {
  mode: "default", orientation: "default", nav: "default", invertTap: false, scale: "fit-screen", bg: "black",
  showPage: true, keepAwake: false, autoNext: true, padding: 0, animate: true,
  customBrightness: false, brightness: 70, customColor: false, colorHex: "#ff9900", colorAlpha: 25, grayscale: false, inverted: false,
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
  const [full, toggleFull] = useFullscreen();
  useWakeLock(settings.keepAwake);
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
  const dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
  const bgName = settings.bg === "auto" ? (dark ? "black" : "white") : settings.bg;
  const filters = [settings.customBrightness ? `brightness(${settings.brightness}%)` : "", settings.grayscale ? "grayscale(1)" : "", settings.inverted ? "invert(1)" : ""].filter(Boolean).join(" ");
  const filterStyle = filters ? ({ "--page-filter": filters } as React.CSSProperties) : undefined;
  const endCard = (active: boolean) => (
    <EndCard chapter={c} active={active && settings.autoNext} onNext={() => goChapter(c.next_id)} onExit={exit} />
  );

  return (
    <div className={`reader manga scale-${settings.scale} bg-${bgName}`} style={filterStyle}>
      {settings.customColor && <div className="filter-layer" style={{ background: settings.colorHex, opacity: settings.colorAlpha / 100, mixBlendMode: "multiply" }} />}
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
            <img key={urls[page - 1]} src={urls[page - 1]} alt={`Page ${page}`} className={`manga-page${settings.animate ? " anim" : ""}`} draggable={false} />
          )}
        </div>
      )}

      {!controls && !sheet && (
        <FloatingBack onBack={exit} label="Back to series" />
      )}
      {!controls && settings.showPage && !webtoon && !atEnd && <div className="page-pill">{page} / {count}</div>}
      {!controls && settings.showPage && webtoon && <div className="page-pill">{page} / {count}</div>}

      {controls && (
        <>
          <ReaderTop title={c.series_title} subtitle={`Chapter ${formatNumber(c.number)}${c.title ? ` · ${c.title}` : ""}`} onBack={exit} backLabel="Back to series">
            <button className="icon-btn" onClick={toggleFull} aria-label={full ? "Leave full screen" : "Full screen"}><Icon name={full ? "close" : "expand"} /></button>
            <button className="icon-btn" onClick={() => setSheet(true)} aria-label="Reader settings"><Icon name="settings" /></button>
          </ReaderTop>
          <div className="reader-bar bottom">
            <div className="row">
              <button className="btn ghost small" disabled={!c.prev_id} onClick={() => goChapter(c.prev_id)}>Previous chapter</button>
              <ReaderSeek label="Page" min={1} max={count} value={page} rtl={rtl && !webtoon} text={`${page} / ${count}`}
                onChange={(v) => { setAtEnd(false); setPage(v); if (webtoon) document.getElementById(`p${v}`)?.scrollIntoView(); }} />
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
  const [tab, setTab] = useState<"reading" | "general" | "filter">("reading");
  return (
    <ReaderSheet label="Reader settings" tab={tab} onTab={setTab} onClose={onClose} tall
      tabs={[{ id: "reading", label: "Reading mode" }, { id: "general", label: "General" }, { id: "filter", label: "Custom filter" }]}>
      {tab === "reading" && (
        <>
          <SheetTitle>For this series</SheetTitle>
          <Chips label="Reading mode" value={settings.mode} onChange={(v) => onChange({ mode: v })} options={[
            ["default", "Default"], ["ltr", "Paged (left to right)"], ["rtl", "Paged (right to left)"], ["vertical", "Paged (vertical)"],
            ["webtoon", "Long strip"], ["webtoon-gaps", "Long strip with gaps"]]} />
          <Chips label="Rotation" value={settings.orientation} onChange={(v) => onChange({ orientation: v })} options={[
            ["default", "Default"], ["free", "Free"], ["portrait", "Portrait"], ["landscape", "Landscape"],
            ["locked-portrait", "Locked portrait"], ["locked-landscape", "Locked landscape"], ["reverse-portrait", "Reverse portrait"]]} />
          <p className="sheet-note">Rotation locking only works in full screen on most phones, and not on every browser.</p>
          <h4 className="sheet-section">Paged</h4>
          <Chips label="Tap zones" value={settings.nav} onChange={(v) => onChange({ nav: v })} options={[
            ["default", "Default"], ["lshaped", "L shaped"], ["kindle", "Kindle-ish"], ["edge", "Edge"], ["leftright", "Right and Left"], ["disabled", "Disabled"]]} />
          <Check label="Invert tap zones" checked={settings.invertTap} onChange={(v) => onChange({ invertTap: v })} />
          <Chips label="Page scale" value={settings.scale} onChange={(v) => onChange({ scale: v })} options={[
            ["fit-screen", "Fit screen"], ["stretch", "Stretch"], ["fit-width", "Fit width"], ["fit-height", "Fit height"], ["original", "Original size"]]} />
          <h4 className="sheet-section">Long strip</h4>
          <Chips label="Side padding" value={settings.padding} onChange={(v) => onChange({ padding: v })}
            options={[[0, "None"], [5, "5%"], [10, "10%"], [15, "15%"], [20, "20%"], [25, "25%"]]} />
        </>
      )}
      {tab === "general" && (
        <>
          <Chips label="Background color" value={settings.bg} onChange={(v) => onChange({ bg: v })}
            options={[["black", "Black"], ["gray", "Gray"], ["white", "White"], ["auto", "Auto"]]} />
          <Check label="Show page number" checked={settings.showPage} onChange={(v) => onChange({ showPage: v })} />
          <Check label="Fullscreen" checked={full} onChange={onFull} />
          <Check label="Keep screen on" checked={settings.keepAwake} onChange={(v) => onChange({ keepAwake: v })} />
          <Check label="Animate page transitions" checked={settings.animate} onChange={(v) => onChange({ animate: v })} />
          <Check label="Go to the next chapter automatically" checked={settings.autoNext} onChange={(v) => onChange({ autoNext: v })} />
        </>
      )}
      {tab === "filter" && (
        <>
          <Check label="Custom brightness" checked={settings.customBrightness} onChange={(v) => onChange({ customBrightness: v })} />
          {settings.customBrightness && <SheetSlider label="Brightness" min={10} max={100} step={5} value={settings.brightness} text={`${settings.brightness}%`} onChange={(v) => onChange({ brightness: v })} />}
          <Check label="Custom color filter" checked={settings.customColor} onChange={(v) => onChange({ customColor: v })} />
          {settings.customColor && (
            <>
              <div className="sheet-group">
                <SheetTitle>Color</SheetTitle>
                <input type="color" value={settings.colorHex} aria-label="Filter color" onChange={(e) => onChange({ colorHex: e.target.value })} />
              </div>
              <SheetSlider label="Strength" min={5} max={80} step={5} value={settings.colorAlpha} text={`${settings.colorAlpha}%`} onChange={(v) => onChange({ colorAlpha: v })} />
            </>
          )}
          <Check label="Grayscale" checked={settings.grayscale} onChange={(v) => onChange({ grayscale: v })} />
          <Check label="Inverted" checked={settings.inverted} onChange={(v) => onChange({ inverted: v })} />
        </>
      )}
    </ReaderSheet>
  );
}
