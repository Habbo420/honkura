import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, deviceName, formatNumber, type ChapterDetail } from "../api";
import { ErrorBox, Icon, Spinner } from "../components/ui";
import { Check, Chips, FloatingBack, ReaderSeek, ReaderSheet, ReaderTop, Stepper, useFullscreen, useWakeLock } from "../components/readerkit";

type Theme = "light" | "sepia" | "dark";
type Settings = { size: number; theme: Theme; serif: boolean; width: number; spacing: number; keepAwake: boolean; showProgress: boolean };
const DEFAULTS: Settings = { size: 19, theme: "dark", serif: true, width: 42, spacing: 1.75, keepAwake: false, showProgress: true };

function load(): Settings {
  try { return { ...DEFAULTS, ...JSON.parse(localStorage.getItem("honkura-novel") ?? "{}") }; } catch { return DEFAULTS; }
}

/** Reads a novel chapter as text. Position is kept as a percentage, so it survives a font change. */
export default function NovelReader({ chapterId }: { chapterId: number }) {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const chapter = useQuery({ queryKey: ["chapter", chapterId], queryFn: () => api<ChapterDetail>(`/chapters/${chapterId}`) });
  const text = useQuery({
    queryKey: ["chapter-text", chapterId],
    queryFn: async () => {
      const r = await fetch(`/api/v1/chapters/${chapterId}/text`, { credentials: "same-origin" });
      if (!r.ok) {
        let message = `The server answered ${r.status}.`;
        try { message = (await r.json()).message ?? message; } catch { /* not JSON */ }
        throw new Error(message);
      }
      return r.text();
    },
    retry: false,
  });
  const [settings, setSettings] = useState<Settings>(load);
  const [controls, setControls] = useState(false);
  const [sheet, setSheet] = useState(false);
  const [tab, setTab] = useState<"text" | "general">("text");
  const [full, toggleFull] = useFullscreen();
  const [percent, setPercent] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const restored = useRef(false);
  const marked = useRef(false);
  const seriesId = chapter.data?.series_id;
  const lastPage = chapter.data?.last_page;

  useEffect(() => { restored.current = false; marked.current = false; setPercent(0); box.current?.scrollTo(0, 0); }, [chapterId]);

  // Go back to where you stopped (once the text is on screen).
  useEffect(() => {
    const el = box.current;
    if (!el || !text.data || restored.current || chapter.data === undefined) return;
    restored.current = true;
    if (lastPage && lastPage > 1 && lastPage < 98) el.scrollTop = ((el.scrollHeight - el.clientHeight) * lastPage) / 100;
  }, [text.data, chapter.data, lastPage]);

  const save = useCallback((p: number) => {
    if (!seriesId) return;
    api(`/progress/series/${seriesId}`, {
      method: "PUT",
      body: { device: deviceName(), chapter_id: chapterId, page: Math.max(1, Math.round(p)), percent: p, updated_at: new Date().toISOString() },
    }).then(() => { qc.invalidateQueries({ queryKey: ["progress", "series", seriesId] }); qc.invalidateQueries({ queryKey: ["chapters", seriesId] }); }).catch(() => undefined);
  }, [seriesId, chapterId, qc]);

  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  function onScroll() {
    const el = box.current;
    if (!el || !restored.current) return;
    const max = el.scrollHeight - el.clientHeight;
    const p = max <= 0 ? 100 : Math.min(100, (el.scrollTop / max) * 100);
    setPercent(p);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => save(p), 1000);
    if (p >= 97 && !marked.current && seriesId) {
      marked.current = true;
      api("/chapters/read", { body: { chapter_ids: [chapterId], read: true } }).then(() => {
        qc.invalidateQueries({ queryKey: ["chapters", seriesId] });
        qc.invalidateQueries({ queryKey: ["series", seriesId] });
        qc.invalidateQueries({ queryKey: ["library"] });
      }).catch(() => undefined);
    }
  }
  useEffect(() => () => clearTimeout(timer.current), []);

  const go = (id: number | null | undefined) => { if (id) navigate(`/read/chapter/${id}`, { replace: true }); };
  const exit = () => { if (seriesId) navigate(`/series/${seriesId}`, { replace: true }); else navigate(-1); };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement) return;
      if (e.key === "Escape") { if (sheet) setSheet(false); else exit(); }
      else if (e.key === "m") setControls((c) => !c);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  useWakeLock(settings.keepAwake);
  function change(next: Settings) { setSettings(next); localStorage.setItem("honkura-novel", JSON.stringify(next)); }

  if (chapter.error || text.error) return <div className="reader-error"><ErrorBox error={chapter.error ?? text.error} /><button className="btn" onClick={exit}>Back</button></div>;
  if (!chapter.data || text.data === undefined) return <div className="reader"><Spinner full /></div>;
  const c = chapter.data;

  return (
    <div className={`reader novel theme-${settings.theme}`}>
      <div className="novel-scroll" ref={box} onScroll={onScroll}
        onClick={(e) => { if (!(e.target as HTMLElement).closest("a")) setControls((v) => !v); }}>
        <article className="novel-text" style={{ fontSize: `${settings.size}px`, lineHeight: settings.spacing, maxWidth: `${settings.width}rem`, fontFamily: settings.serif ? "Georgia, 'Times New Roman', serif" : "system-ui, sans-serif" }}>
          <h2 className="novel-title">{c.title || `Chapter ${formatNumber(c.number)}`}</h2>
          <div dangerouslySetInnerHTML={{ __html: text.data }} />
          <div className="novel-end">
            <button className="btn" disabled={!c.prev_id} onClick={(e) => { e.stopPropagation(); go(c.prev_id); }}>Previous chapter</button>
            <button className="btn primary" disabled={!c.next_id} onClick={(e) => { e.stopPropagation(); go(c.next_id); }}>Next chapter</button>
            <button className="btn ghost" onClick={(e) => { e.stopPropagation(); exit(); }}>Back to the novel</button>
          </div>
        </article>
      </div>
      {!controls && !sheet && <FloatingBack onBack={exit} label="Back to series" />}
      {!controls && settings.showProgress && <div className="page-pill">{Math.round(percent)}%</div>}
      {controls && (
        <>
          <ReaderTop title={c.series_title} subtitle={`Chapter ${formatNumber(c.number)}${c.title ? ` · ${c.title}` : ""}`} onBack={exit} backLabel="Back to series">
            <button className="icon-btn" onClick={toggleFull} aria-label={full ? "Leave full screen" : "Full screen"}><Icon name={full ? "close" : "expand"} /></button>
            <button className="icon-btn" onClick={() => setSheet(true)} aria-label="Reader settings"><Icon name="settings" /></button>
          </ReaderTop>
          <div className="reader-bar bottom">
            <ReaderSeek label="Position in chapter" min={0} max={100} value={Math.round(percent)} text={`${Math.round(percent)}%`}
              onChange={(v) => { const el = box.current; if (el) el.scrollTop = ((el.scrollHeight - el.clientHeight) * v) / 100; }} />
            <div className="row">
              <button className="btn ghost small grow" disabled={!c.prev_id} onClick={() => go(c.prev_id)}>Previous chapter</button>
              <button className="btn ghost small grow" disabled={!c.next_id} onClick={() => go(c.next_id)}>Next chapter</button>
            </div>
          </div>
        </>
      )}
      {sheet && (
        <ReaderSheet label="Reader settings" tab={tab} onTab={setTab} onClose={() => setSheet(false)}
          tabs={[{ id: "text", label: "Text" }, { id: "general", label: "General" }]}>
          {tab === "text" && (
            <>
              <Chips label="Color mode" value={settings.theme} onChange={(v) => change({ ...settings, theme: v })} options={[["light", "Light"], ["sepia", "Sepia"], ["dark", "Dark"]]} />
              <Chips label="Font face" value={settings.serif ? "serif" : "sans"} onChange={(v) => change({ ...settings, serif: v === "serif" })} options={[["serif", "Serif"], ["sans", "Sans serif"]]} />
              <Stepper label="Font size" text={`${settings.size}`} minusDisabled={settings.size <= 12} plusDisabled={settings.size >= 34}
                onMinus={() => change({ ...settings, size: Math.max(12, settings.size - 1) })} onPlus={() => change({ ...settings, size: Math.min(34, settings.size + 1) })} />
              <Stepper label="Line spacing" text={`${Math.round(settings.spacing * 100)}%`} minusDisabled={settings.spacing <= 1.2} plusDisabled={settings.spacing >= 2.4}
                onMinus={() => change({ ...settings, spacing: Math.max(1.2, Math.round((settings.spacing - 0.1) * 10) / 10) })}
                onPlus={() => change({ ...settings, spacing: Math.min(2.4, Math.round((settings.spacing + 0.1) * 10) / 10) })} />
              <Chips label="Text width" value={settings.width} onChange={(v) => change({ ...settings, width: v })} options={[[32, "Narrow"], [42, "Medium"], [56, "Wide"]]} />
            </>
          )}
          {tab === "general" && (
            <>
              <Check label="Fullscreen" checked={full} onChange={toggleFull} />
              <Check label="Keep screen on" checked={settings.keepAwake} onChange={(v) => change({ ...settings, keepAwake: v })} />
              <Check label="Show reading progress" checked={settings.showProgress} onChange={(v) => change({ ...settings, showProgress: v })} />
            </>
          )}
        </ReaderSheet>
      )}
    </div>
  );
}
