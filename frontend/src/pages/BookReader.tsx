import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import ePub, { type Book as EpubBook, type Rendition, type NavItem } from "epubjs";
import { api, deviceName, type ProgressState } from "../api";
import { ErrorBox, Icon, Spinner } from "../components/ui";
import { Check, Chips, FloatingBack, ReaderSeek, ReaderSheet, ReaderTop, Stepper, useFullscreen, useWakeLock } from "../components/readerkit";

type Theme = "light" | "sepia" | "dark";
type Prefs = { theme: Theme; size: number; spacing: number; font: string; flow: "paginated" | "scrolled"; spread: "auto" | "none"; align: "original" | "left" | "justify"; margins: boolean; keepAwake: boolean; showProgress: boolean };
type PanelTab = "toc" | "search" | "text" | "general";

const THEMES: Record<Theme, { bg: string; fg: string; link: string }> = {
  light: { bg: "#ffffff", fg: "#1d1d1f", link: "#2b5fd9" },
  sepia: { bg: "#f4ecd8", fg: "#5b4636", link: "#8a4b14" },
  dark: { bg: "#16171b", fg: "#d9d9de", link: "#8ab4ff" },
};

/** The look of the book text. Books bring their own styles for fonts, spacing and colours, so every rule is
 * !important: that is the only way the reader's settings win over them. */
function readerCss(p: Prefs): string {
  const t = THEMES[p.theme];
  const size = `calc(1rem * ${p.size / 100})`;
  return `
html, body { background: ${t.bg} !important; color: ${t.fg} !important; }
body { font-size: ${size} !important; }
body *:not(img):not(svg):not(svg *) { background-color: transparent !important; color: ${t.fg} !important; line-height: ${p.spacing} !important; }
p, li, blockquote, dd, dt, td, th, div:not(:has(*)) { font-size: ${size} !important; }
${p.font ? `body, body *:not(img):not(svg) { font-family: ${p.font} !important; }` : ""}
${p.align === "original" ? "" : `p, li, blockquote, dd, dt, div:not(:has(*)) { text-align: ${p.align} !important; ${p.align === "justify" ? "hyphens: auto !important; -webkit-hyphens: auto !important;" : ""} }`}
a, a * { color: ${t.link} !important; }
img, svg { max-width: 100% !important; height: auto !important; }
`;
}
function applyStyle(doc: Document, p: Prefs) {
  let el = doc.getElementById("honkura-style");
  if (!el) {
    el = doc.createElement("style");
    el.id = "honkura-style";
    doc.head.appendChild(el);
  }
  el.textContent = readerCss(p);
}

/** Contents entries can point (relative to the contents file, which may sit in another folder) at a spine file
 * the plain lookup does not find. Work out the real target, or fall back to matching on the file name. */
function resolveToc(book: EpubBook, href: string): string {
  const [path, hash] = href.split("#");
  const pk = book.packaging as unknown as { navPath?: string; ncxPath?: string };
  const navPath = pk?.navPath || pk?.ncxPath || "";
  const dir = navPath.includes("/") ? navPath.slice(0, navPath.lastIndexOf("/") + 1) : "";
  const norm = (u: string) => {
    const out: string[] = [];
    for (const part of u.split("/")) { if (part === "..") out.pop(); else if (part && part !== ".") out.push(part); }
    return out.join("/");
  };
  const tail = hash ? `#${hash}` : "";
  for (const c of [path, norm(dir + path), norm(path)]) {
    const item = book.spine.get(c) ?? book.spine.get(decodeURI(c));
    if (item) return item.href + tail;
  }
  const name = decodeURI(path.split("/").pop() ?? "");
  const items = (book.spine as unknown as { spineItems: { href: string }[] }).spineItems;
  const hit = items.find((i) => decodeURI(i.href.split("/").pop() ?? "") === name);
  return hit ? hit.href + tail : href;
}
const FONTS = [
  { value: "", label: "Book's own" },
  { value: "Georgia, 'Times New Roman', serif", label: "Serif" },
  { value: "system-ui, -apple-system, 'Segoe UI', sans-serif", label: "Sans serif" },
  { value: "'Atkinson Hyperlegible', Verdana, sans-serif", label: "Easy to read" },
];

function loadPrefs(): Prefs {
  const dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
  return { theme: dark ? "dark" : "light", size: 100, spacing: 1.5, font: "", flow: "paginated", spread: "auto", align: "original", margins: true, keepAwake: false, showProgress: true,
    ...JSON.parse(localStorage.getItem("honkura-book-prefs") ?? "{}") };
}

type SearchHit = { cfi: string; excerpt: string };

export default function BookReader() {
  const bookId = Number(useParams().bookId);
  const navigate = useNavigate();
  const qc = useQueryClient();
  const viewer = useRef<HTMLDivElement>(null);
  const bookRef = useRef<EpubBook | null>(null);
  const rendition = useRef<Rendition | null>(null);
  const prefsRef = useRef<Prefs>(null as unknown as Prefs);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [prefs, setPrefs] = useState<Prefs>(loadPrefs);
  prefsRef.current = prefs;
  const [panel, setPanel] = useState<PanelTab | null>(null);
  const [full, toggleFull] = useFullscreen();
  const [drag, setDrag] = useState<number | null>(null);
  useWakeLock(prefs.keepAwake);
  const [controls, setControls] = useState(false);
  const [toc, setToc] = useState<NavItem[]>([]);
  const [percent, setPercent] = useState<number | null>(null);
  const [chapterLabel, setChapterLabel] = useState("");
  const [title, setTitle] = useState("");
  const locationsReady = useRef(false);
  const saveTimer = useRef<number | undefined>(undefined);

  const exit = useCallback(() => navigate(`/books/${bookId}`, { replace: true }), [navigate, bookId]);

  // Open the book once (and again if the page flow changes).
  useEffect(() => {
    let cancelled = false;
    const book = ePub(`/api/v1/books/${bookId}/file/epub`, { openAs: "epub", requestCredentials: true } as never);
    bookRef.current = book;
    const r = book.renderTo(viewer.current!, {
      width: "100%", height: "100%", flow: prefs.flow, spread: prefs.spread, allowScriptedContent: false,
    } as never);
    rendition.current = r;
    r.hooks.content.register((contents: { document: Document }) => applyStyle(contents.document, prefsRef.current));

    (async () => {
      try {
        await book.ready;
        const progress = await api<ProgressState>(`/progress/books/${bookId}`).catch(() => null);
        if (cancelled) return;
        setTitle(book.packaging?.metadata?.title ?? "");
        const nav = await book.loaded.navigation;
        setToc(nav.toc);
        await r.display(progress?.latest?.cfi ?? undefined);
        setReady(true);
        // Page percentages need the whole book measured; do it after the first page shows.
        book.locations.generate(1600).then(() => {
          locationsReady.current = true;
          const loc = r.currentLocation() as unknown as { start?: { cfi: string } };
          if (loc?.start) setPercent(book.locations.percentageFromCfi(loc.start.cfi) * 100);
        }).catch(() => undefined);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e : new Error("This EPUB could not be opened."));
      }
    })();

    r.on("relocated", (loc: { start: { cfi: string; href: string } }) => {
      const p = locationsReady.current ? book.locations.percentageFromCfi(loc.start.cfi) * 100 : null;
      if (p !== null) setPercent(p);
      const item = findToc(book.navigation?.toc ?? [], loc.start.href);
      setChapterLabel(item?.label.trim() ?? "");
      window.clearTimeout(saveTimer.current);
      saveTimer.current = window.setTimeout(() => {
        api(`/progress/books/${bookId}`, {
          method: "PUT",
          body: { device: deviceName(), cfi: loc.start.cfi, percent: p ?? undefined, updated_at: new Date().toISOString() },
        }).then(() => {
          qc.invalidateQueries({ queryKey: ["progress", "book", bookId] });
          qc.invalidateQueries({ queryKey: ["library"] });
        }).catch(() => undefined);
      }, 800);
    });
    // Taps inside the book: left third back, right third forward, middle shows the controls.
    r.on("click", (e: MouseEvent) => {
      // The page text sits in one very wide strip of columns; only the position within the visible page matters.
      const w = viewer.current?.clientWidth || window.innerWidth;
      const x = (((e.clientX % w) + w) % w) / w;
      if (x < 0.3) r.prev(); else if (x > 0.7) r.next(); else setControls((c) => !c);
    });
    r.on("keydown", (e: KeyboardEvent) => handleKey(e));

    return () => {
      cancelled = true;
      window.clearTimeout(saveTimer.current);
      book.destroy();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bookId, prefs.flow]);

  // Apply look-and-feel settings.
  useEffect(() => {
    const r = rendition.current;
    if (!r) return;
    for (const c of r.getContents() as unknown as { document: Document }[]) applyStyle(c.document, prefs);
    try { (r as unknown as { spread: (s: string, min?: number) => void }).spread(prefs.spread, 800); } catch { /* not displayed yet */ }
    // Different spacing or font changes how the text flows into pages: measure the pages again.
    const t = window.setTimeout(() => { try { r.resize(viewer.current?.clientWidth ?? 800, viewer.current?.clientHeight ?? 600); } catch { /* not displayed yet */ } }, 80);
    localStorage.setItem("honkura-book-prefs", JSON.stringify(prefs));
    return () => window.clearTimeout(t);
  }, [prefs, ready]);

  useEffect(() => {
    const el = viewer.current;
    if (!el || !ready) return;
    let t: number | undefined;
    const obs = new ResizeObserver(() => {
      window.clearTimeout(t);
      t = window.setTimeout(() => { try { rendition.current?.resize(el.clientWidth, el.clientHeight); } catch { /* ignore */ } }, 120);
    });
    obs.observe(el);
    return () => { obs.disconnect(); window.clearTimeout(t); };
  }, [ready, prefs.flow, prefs.margins]);

  const handleKey = useCallback((e: KeyboardEvent) => {
    const r = rendition.current;
    if (!r || e.target instanceof HTMLInputElement) return;
    if (e.key === "ArrowRight" || e.key === "PageDown" || (e.key === " " && prefs.flow === "paginated")) { e.preventDefault(); r.next(); }
    else if (e.key === "ArrowLeft" || e.key === "PageUp") { e.preventDefault(); r.prev(); }
    else if (e.key === "Escape") { if (panel) setPanel(null); else exit(); }
  }, [prefs.flow, panel, exit]);
  useEffect(() => {
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [handleKey]);

  const go = (target: string, fromToc = false) => {
    const book = bookRef.current;
    const where = fromToc && book ? resolveToc(book, target) : target;
    rendition.current?.display(where).catch(() => undefined);
    setPanel(null);
  };

  const seek = (pct: number) => {
    const book = bookRef.current;
    setDrag(null);
    if (!book || !locationsReady.current) return;
    const cfi = book.locations.cfiFromPercentage(pct / 100);
    if (cfi) rendition.current?.display(cfi).catch(() => undefined);
  };

  const PANEL_TABS: { id: PanelTab; label: string }[] = [
    { id: "toc", label: "Contents" }, { id: "search", label: "Search" }, { id: "text", label: "Text" }, { id: "general", label: "General" },
  ];
  const open = (t: PanelTab) => setPanel(panel === t ? null : t);

  return (
    <div className={`reader book theme-${prefs.theme}`}>
      <div className="book-layout">
        <div className="book-main">
          <div ref={viewer} className={`epub-viewer${prefs.margins ? "" : " tight"}`} />
          {!ready && !error && <Spinner full />}
          {error ? <div className="reader-error"><ErrorBox error={error} /><button className="btn" onClick={exit}>Back</button></div> : null}
          {prefs.flow === "paginated" && ready && (
            <>
              <button className="edge prev" onClick={() => rendition.current?.prev()} aria-label="Previous page"><Icon name="back" /></button>
              <button className="edge next" onClick={() => rendition.current?.next()} aria-label="Next page"><Icon name="chevron" /></button>
            </>
          )}
        </div>
      </div>

      {controls && (
        <>
          <ReaderTop title={title || "Book"} subtitle={chapterLabel} onBack={exit} backLabel="Back to book">
            <button className="icon-btn" onClick={() => open("toc")} aria-label="Contents"><Icon name="toc" /></button>
            <button className="icon-btn" onClick={() => open("search")} aria-label="Search"><Icon name="search" /></button>
            <button className="icon-btn" onClick={toggleFull} aria-label={full ? "Leave full screen" : "Full screen"}><Icon name={full ? "close" : "expand"} /></button>
            <button className="icon-btn" onClick={() => open("text")} aria-label="Display settings"><Icon name="settings" /></button>
          </ReaderTop>
          <div className="reader-bar bottom">
            <ReaderSeek label="Position in book" min={0} max={100} value={Math.round(drag ?? percent ?? 0)} onChange={setDrag} onCommit={seek}
              text={percent === null && drag === null ? "…" : `${Math.round(drag ?? percent ?? 0)}%`} />
          </div>
        </>
      )}
      {!controls && !panel && <FloatingBack onBack={exit} label="Back to book" />}
      {prefs.showProgress && !controls && <div className="book-status">{chapterLabel && <span>{chapterLabel}</span>}{percent !== null && <span>{Math.round(percent)}%</span>}</div>}
      {panel && (
        <ReaderSheet label="Book settings" tab={panel} onTab={setPanel} onClose={() => setPanel(null)} tabs={PANEL_TABS} tall={panel === "toc" || panel === "search"}>
          {panel === "toc" && <TocList items={toc} onPick={(h) => go(h, true)} />}
          {panel === "search" && <SearchPanel book={bookRef.current} onPick={go} />}
          {panel === "text" && <DisplaySettings prefs={prefs} setPrefs={setPrefs} />}
          {panel === "general" && (
            <>
              <Check label="Fullscreen" checked={full} onChange={toggleFull} />
              <Check label="Keep screen on" checked={prefs.keepAwake} onChange={(v) => setPrefs({ ...prefs, keepAwake: v })} />
              <Check label="Show reading progress" checked={prefs.showProgress} onChange={(v) => setPrefs({ ...prefs, showProgress: v })} />
            </>
          )}
        </ReaderSheet>
      )}
    </div>
  );
}

function findToc(items: NavItem[], href: string): NavItem | undefined {
  const base = href.split("#")[0];
  for (const it of items) {
    if (it.href.split("#")[0].endsWith(base) || base.endsWith(it.href.split("#")[0])) return it;
    const sub = it.subitems && findToc(it.subitems, href);
    if (sub) return sub;
  }
  return undefined;
}

function TocList({ items, onPick, depth = 0 }: { items: NavItem[]; onPick: (href: string) => void; depth?: number }) {
  if (!items.length) return depth === 0 ? <p className="muted small">This book has no table of contents.</p> : null;
  return (
    <ul className="toc">
      {items.map((it) => (
        <li key={it.id ?? it.href}>
          <button style={{ paddingLeft: 8 + depth * 14 }} onClick={() => onPick(it.href)}>{it.label.trim()}</button>
          {it.subitems && it.subitems.length > 0 && <TocList items={it.subitems} onPick={onPick} depth={depth + 1} />}
        </li>
      ))}
    </ul>
  );
}

function SearchPanel({ book, onPick }: { book: EpubBook | null; onPick: (cfi: string) => void }) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<SearchHit[] | null>(null);
  const [busy, setBusy] = useState(false);
  async function search(e: React.FormEvent) {
    e.preventDefault();
    if (!book || q.trim().length < 2) return;
    setBusy(true);
    const found: SearchHit[] = [];
    const items = (book.spine as unknown as { spineItems: { load: (f: unknown) => Promise<unknown>; find: (q: string) => SearchHit[]; unload: () => void }[] }).spineItems;
    for (const item of items) {
      try {
        await item.load(book.load.bind(book));
        found.push(...item.find(q.trim()));
        item.unload();
      } catch { /* skip parts that fail to load */ }
      if (found.length >= 200) break;
    }
    setHits(found);
    setBusy(false);
  }
  return (
    <div className="search-panel">
      <form onSubmit={search} className="row">
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find in book" autoFocus />
        <button className="btn small" disabled={busy}>Find</button>
      </form>
      {busy && <Spinner />}
      {hits && <p className="muted small">{hits.length === 0 ? "No matches." : `${hits.length}${hits.length >= 200 ? "+" : ""} matches`}</p>}
      <ul className="hits">
        {hits?.map((h, i) => <li key={i}><button onClick={() => onPick(h.cfi)}>{h.excerpt.trim()}</button></li>)}
      </ul>
    </div>
  );
}

function DisplaySettings({ prefs, setPrefs }: { prefs: Prefs; setPrefs: (p: Prefs) => void }) {
  const set = (patch: Partial<Prefs>) => setPrefs({ ...prefs, ...patch });
  const r1 = (n: number) => Math.round(n * 10) / 10;
  return (
    <>
      <Chips label="Page flipping" value={prefs.flow} onChange={(v) => set({ flow: v })} options={[["paginated", "Pages"], ["scrolled", "Scroll"]]} />
      {prefs.flow === "paginated" && (
        <Chips label="Page layout" value={prefs.spread} onChange={(v) => set({ spread: v })} options={[["auto", "Two pages (wide screens)"], ["none", "Single page"]]} />
      )}
      <Chips label="Color mode" value={prefs.theme} onChange={(v) => set({ theme: v })} options={[["light", "Light"], ["sepia", "Sepia"], ["dark", "Dark"]]} />
      <Chips label="Font face" value={prefs.font} onChange={(v) => set({ font: v })} options={FONTS.map((f) => [f.value, f.label] as [string, string])} />
      <Stepper label="Font size" text={`${prefs.size}%`} minusDisabled={prefs.size <= 70} plusDisabled={prefs.size >= 250}
        onMinus={() => set({ size: Math.max(70, prefs.size - 10) })} onPlus={() => set({ size: Math.min(250, prefs.size + 10) })} />
      <Stepper label="Line spacing" text={`${Math.round(prefs.spacing * 100)}%`} minusDisabled={prefs.spacing <= 1} plusDisabled={prefs.spacing >= 2.4}
        onMinus={() => set({ spacing: Math.max(1, r1(prefs.spacing - 0.1)) })} onPlus={() => set({ spacing: Math.min(2.4, r1(prefs.spacing + 0.1)) })} />
      <Chips label="Text align" value={prefs.align} onChange={(v) => set({ align: v })} options={[["original", "Original"], ["left", "Left"], ["justify", "Justified"]]} />
      <Check label="Page margins" checked={prefs.margins} onChange={(v) => set({ margins: v })} />
    </>
  );
}
