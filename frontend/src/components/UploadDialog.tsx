import { useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import type { UploadResult } from "../api";
import { ErrorBox, Icon, Modal } from "./ui";

const ACCEPT = ".epub,.pdf,.cbz,.cbr";

/** Upload own EPUB, PDF, CBZ and CBR files, with a progress bar and a result per file. */
export default function UploadDialog({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [seriesTitle, setSeriesTitle] = useState("");
  const [progress, setProgress] = useState<number | null>(null);
  const [results, setResults] = useState<UploadResult[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [dragging, setDragging] = useState(false);

  const comics = files.some((f) => /\.(cbz|cbr)$/i.test(f.name));

  function pick(list: FileList | null) {
    if (!list) return;
    const ok = Array.from(list).filter((f) => /\.(epub|pdf|cbz|cbr)$/i.test(f.name));
    setFiles((prev) => [...prev, ...ok]);
    setResults(null);
  }

  function upload() {
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    if (seriesTitle.trim()) form.append("series_title", seriesTitle.trim());
    setError(null);
    setProgress(0);
    // XMLHttpRequest instead of fetch, because it reports upload progress.
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/v1/uploads");
    xhr.upload.onprogress = (e) => e.lengthComputable && setProgress(Math.round((e.loaded / e.total) * 100));
    xhr.onload = () => {
      setProgress(null);
      try {
        const data = JSON.parse(xhr.responseText);
        if (xhr.status !== 200) throw new Error(data.message ?? `Upload failed (${xhr.status}).`);
        setResults(data.results);
        setFiles([]);
        qc.invalidateQueries({ queryKey: ["library"] });
        qc.invalidateQueries({ queryKey: ["facets"] });
      } catch (e) {
        setError(e);
      }
    };
    xhr.onerror = () => {
      setProgress(null);
      setError(new Error("The upload was interrupted. Check the connection to the server."));
    };
    xhr.send(form);
  }

  const busy = progress !== null;
  return (
    <Modal title="Upload books and manga" onClose={() => !busy && onClose()}>
      <div className={`dropzone ${dragging ? "over" : ""}`}
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => { e.preventDefault(); setDragging(false); pick(e.dataTransfer.files); }}
        onClick={() => input.current?.click()}>
        <Icon name="upload" size={32} />
        <p><strong>Choose files</strong> or drop them here</p>
        <p className="muted small">EPUB, PDF, CBZ or CBR. Each CBZ/CBR file is one chapter.</p>
        <input ref={input} type="file" accept={ACCEPT} multiple hidden onChange={(e) => { pick(e.target.files); e.target.value = ""; }} />
      </div>

      {files.length > 0 && (
        <ul className="file-list">
          {files.map((f, i) => (
            <li key={i}>
              <span>{f.name}</span>
              <button className="icon-btn small" disabled={busy} aria-label="Remove" onClick={() => setFiles(files.filter((_, j) => j !== i))}>
                <Icon name="close" size={16} />
              </button>
            </li>
          ))}
        </ul>
      )}

      {comics && (
        <label>
          Series name (optional)
          <input value={seriesTitle} onChange={(e) => setSeriesTitle(e.target.value)} placeholder="Guessed from the file names if empty" />
        </label>
      )}

      {busy && <div className="progress"><div style={{ width: `${progress}%` }} /><span>{progress < 100 ? `Uploading ${progress}%` : "Importing…"}</span></div>}
      <ErrorBox error={error} />

      {results && (
        <ul className="results">
          {results.map((r, i) => (
            <li key={i} className={r.status}>
              <strong>{r.status === "imported" ? "Added" : r.status === "duplicate" ? "Already there" : "Failed"}</strong>{" "}
              {r.message}{" "}
              {r.kind === "series" && r.series_id && <Link to={`/series/${r.series_id}`} onClick={onClose}>Open</Link>}
              {r.kind === "book" && r.book_id && <Link to={`/books/${r.book_id}`} onClick={onClose}>Open</Link>}
              <div className="muted small">{r.filename}</div>
            </li>
          ))}
        </ul>
      )}

      <div className="modal-actions">
        <button className="btn" onClick={onClose} disabled={busy}>{results ? "Done" : "Cancel"}</button>
        <button className="btn primary" onClick={upload} disabled={busy || files.length === 0}>
          Upload {files.length > 0 ? `${files.length} file${files.length > 1 ? "s" : ""}` : ""}
        </button>
      </div>
    </Modal>
  );
}
