import { useState } from "react";
import { Link } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { ErrorBox } from "./ui";

/** Paste a magnet link, drop a magnet or a .torrent file: it downloads and imports as a book. */
export default function MagnetBox({ autoFocus = false }: { autoFocus?: boolean }) {
  const qc = useQueryClient();
  const [link, setLink] = useState("");
  const [dragging, setDragging] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);

  async function addMagnet(magnet: string) {
    setError(null);
    setNote(null);
    try {
      await api("/torrents/magnet", { body: { magnet: magnet.trim() } });
      setLink("");
      setNote("Sent to the download program.");
      qc.invalidateQueries({ queryKey: ["jobs"] });
    } catch (e) { setError(e); }
  }
  async function addFile(file: File) {
    setError(null);
    setNote(null);
    const form = new FormData();
    form.append("file", file);
    try {
      await api("/torrents/file", { form });
      setNote(`${file.name} sent to the download program.`);
      qc.invalidateQueries({ queryKey: ["jobs"] });
    } catch (e) { setError(e); }
  }
  function drop(e: React.DragEvent) {
    e.preventDefault();
    setDragging(false);
    const file = Array.from(e.dataTransfer.files).find((f) => f.name.endsWith(".torrent"));
    if (file) return addFile(file);
    const text = e.dataTransfer.getData("text/uri-list") || e.dataTransfer.getData("text/plain");
    if (text.trim().startsWith("magnet:")) return addMagnet(text.split("\n")[0]);
    setError(new Error("Drop a magnet link or a .torrent file here."));
  }
  async function fromClipboard() {
    setError(null);
    try {
      const text = (await navigator.clipboard.readText()).trim();
      if (text.startsWith("magnet:")) setLink(text);
      else setError(new Error("The clipboard does not hold a magnet link. Copy one from the website first."));
    } catch {
      setError(new Error("Your browser did not allow reading the clipboard. Paste into the box instead."));
    }
  }

  return (
    <div className={`dropzone${dragging ? " over" : ""}`} onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
      onDragLeave={() => setDragging(false)} onDrop={drop}>
      <form className="row" onSubmit={(e) => { e.preventDefault(); if (link.trim()) addMagnet(link); }}>
        <input value={link} onChange={(e) => setLink(e.target.value)} autoFocus={autoFocus}
          placeholder="Paste a magnet link, or drop one or a .torrent file here" aria-label="Magnet link" />
        {typeof navigator.clipboard?.readText === "function" && <button type="button" className="btn small" onClick={fromClipboard}>Paste</button>}
        <button className="btn small primary" disabled={!link.trim()}>Download</button>
        <label className="btn small">Choose .torrent
          <input type="file" accept=".torrent,application/x-bittorrent" hidden
            onChange={(e) => { const f = e.target.files?.[0]; if (f) addFile(f); e.target.value = ""; }} />
        </label>
      </form>
      {note && <p className="ok small">{note} <Link to="/downloads">Open Downloads</Link></p>}
      <ErrorBox error={error} />
    </div>
  );
}
