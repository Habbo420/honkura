import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import * as pdfjs from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { api, deviceName, type Book, type ProgressState } from "../api";
import { ErrorBox, Icon, Spinner } from "../components/ui";

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;

/** PDF reader: pages in one scrolling column, drawn only when they come into view. */
export default function PdfReader() {
  const bookId = Number(useParams().bookId);
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [doc, setDoc] = useState<PDFDocumentProxy | null>(null);
  const [title, setTitle] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [page, setPage] = useState(1);
  const [zoom, setZoom] = useState(() => Number(localStorage.getItem("honkura-pdf-zoom")) || 1);
  const [ratio, setRatio] = useState(1.414); // height / width of page 1
  const container = useRef<HTMLDivElement>(null);
  const startPage = useRef(1);

  const exit = useCallback(() => navigate(`/books/${bookId}`, { replace: true }), [navigate, bookId]);

  useEffect(() => {
    let task: ReturnType<typeof pdfjs.getDocument> | null = null;
    let cancelled = false;
    (async () => {
      try {
        const [book, progress] = await Promise.all([
          api<Book>(`/books/${bookId}`),
          api<ProgressState>(`/progress/books/${bookId}`).catch(() => null),
        ]);
        setTitle(book.title);
        startPage.current = progress?.latest?.page ?? 1;
        // Range requests: big PDFs start showing before the whole file has arrived.
        task = pdfjs.getDocument({ url: `/api/v1/books/${bookId}/file/pdf`, withCredentials: true });
        const d = await task.promise;
        if (cancelled) return;
        const first = await d.getPage(1);
        const vp = first.getViewport({ scale: 1 });
        setRatio(vp.height / vp.width);
        setDoc(d);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e : new Error("This PDF could not be opened."));
      }
    })();
    return () => { cancelled = true; task?.destroy(); };
  }, [bookId]);

  // Jump to the saved page once the pages exist.
  useEffect(() => {
    if (doc && startPage.current > 1) document.getElementById(`pdf-p${startPage.current}`)?.scrollIntoView();
  }, [doc]);

  // Save the page a moment after it changes.
  useEffect(() => {
    if (!doc) return;
    const t = setTimeout(() => {
      api(`/progress/books/${bookId}`, {
        method: "PUT",
        body: { device: deviceName(), page, percent: (page / doc.numPages) * 100, updated_at: new Date().toISOString() },
      }).then(() => {
          qc.invalidateQueries({ queryKey: ["progress", "book", bookId] });
          qc.invalidateQueries({ queryKey: ["library"] });
        }).catch(() => undefined);
    }, 800);
    return () => clearTimeout(t);
  }, [page, doc, bookId]);

  useEffect(() => {
    localStorage.setItem("honkura-pdf-zoom", String(zoom));
  }, [zoom]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") exit();
      else if (e.key === "+" || e.key === "=") setZoom((z) => Math.min(3, +(z + 0.1).toFixed(1)));
      else if (e.key === "-") setZoom((z) => Math.max(0.5, +(z - 0.1).toFixed(1)));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [exit]);

  // Track which page is in the middle of the screen.
  useEffect(() => {
    if (!doc || !container.current) return;
    const obs = new IntersectionObserver((entries) => {
      for (const e of entries) if (e.isIntersecting) setPage(Number((e.target as HTMLElement).dataset.n));
    }, { rootMargin: "-45% 0px -45% 0px" });
    container.current.querySelectorAll(".pdf-page").forEach((el) => obs.observe(el));
    return () => obs.disconnect();
  }, [doc, zoom]);

  if (error) return <div className="reader-error"><ErrorBox error={error} /><button className="btn" onClick={exit}>Back</button></div>;
  const width = Math.min(window.innerWidth - 16, 900) * zoom;

  return (
    <div className="reader pdf">
      <div className="reader-bar top fixed">
        <button className="icon-btn" onClick={exit} aria-label="Back to book"><Icon name="back" /></button>
        <div className="reader-title"><strong>{title}</strong><span>{doc ? `Page ${page} of ${doc.numPages}` : "Loading…"}</span></div>
        <button className="icon-btn" onClick={() => setZoom((z) => Math.max(0.5, +(z - 0.1).toFixed(1)))} aria-label="Zoom out">−</button>
        <span className="small">{Math.round(zoom * 100)}%</span>
        <button className="icon-btn" onClick={() => setZoom((z) => Math.min(3, +(z + 0.1).toFixed(1)))} aria-label="Zoom in">+</button>
      </div>
      <div className="pdf-pages" ref={container}>
        {!doc ? <Spinner full /> : Array.from({ length: doc.numPages }, (_, i) => (
          <PdfPage key={`${i}-${zoom}`} doc={doc} n={i + 1} width={width} height={width * ratio} />
        ))}
      </div>
    </div>
  );
}

function PdfPage({ doc, n, width, height }: { doc: PDFDocumentProxy; n: number; width: number; height: number }) {
  const holder = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const obs = new IntersectionObserver((e) => { if (e[0].isIntersecting) setVisible(true); }, { rootMargin: "800px" });
    if (holder.current) obs.observe(holder.current);
    return () => obs.disconnect();
  }, []);

  useEffect(() => {
    if (!visible) return;
    type RenderTask = { cancel: () => void; promise: Promise<void> };
    let task: RenderTask | null = null;
    let cancelled = false;
    doc.getPage(n).then((p) => {
      if (cancelled || !canvas.current) return;
      const base = p.getViewport({ scale: 1 });
      const dpr = window.devicePixelRatio || 1;
      const vp = p.getViewport({ scale: (width / base.width) * dpr });
      const c = canvas.current;
      c.width = vp.width;
      c.height = vp.height;
      c.style.width = `${width}px`;
      c.style.height = `${(vp.height / dpr)}px`;
      const t = p.render({ canvas: c, viewport: vp } as never) as unknown as RenderTask;
      task = t;
      t.promise.catch(() => undefined);
    });
    return () => { cancelled = true; task?.cancel(); };
  }, [visible, doc, n, width]);

  return (
    <div ref={holder} id={`pdf-p${n}`} data-n={n} className="pdf-page" style={{ width, minHeight: height }}>
      <canvas ref={canvas} />
    </div>
  );
}
