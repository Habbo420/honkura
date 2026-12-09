import { useState } from "react";
import { formatSize, type Book, type Chapter, type Series } from "../api";
import { offlineSupported, removeSaved, saveBook, saveSeries, savedItem, useSaved } from "../offline";
import { ErrorBox, Icon } from "./ui";

const HELP = "Saving for offline needs a secure address (https, for example through Tailscale), so this browser can't do it here.";

/** Keep this book on this device so it can be read without the server (R6). */
export function SaveBook({ book }: { book: Book }) {
  const saved = savedItem(useSaved(), "book", book.id);
  const [busy, setBusy] = useState<[number, number] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const size = book.files.reduce((n, f) => n + f.size, 0);
  if (!offlineSupported()) return <button className="btn ghost" disabled title={HELP}><Icon name="download" size={18} /> Save offline</button>;
  async function toggle() {
    setError(null);
    try {
      if (saved) { await removeSaved(saved); return; }
      setBusy([0, 1]);
      await saveBook(book, (d, t) => setBusy([d, t]));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  }
  return (
    <>
      <button className={`btn ${saved ? "on" : ""}`} onClick={toggle} disabled={!!busy} aria-pressed={!!saved}>
        <Icon name={saved ? "check" : "download"} size={18} />{" "}
        {busy ? `Saving… ${busy[0]}/${busy[1]}` : saved ? "Saved on this device" : `Save offline · ${formatSize(size)}`}
      </button>
      <ErrorBox error={error} />
    </>
  );
}

/** Keep some chapters of this series on this device. Only chapters already on the server can be saved. */
export function SaveSeries({ series, chapters }: { series: Series; chapters: Chapter[] }) {
  const saved = savedItem(useSaved(), "series", series.id);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState<[number, number] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const ready = chapters.filter((c) => c.downloaded || c.downloadable);  // online ones are fetched from the source while saving
  if (!offlineSupported()) return <button className="btn ghost" disabled title={HELP}><Icon name="download" size={18} /> Save offline</button>;
  if (!ready.length && !saved) return null;

  async function save(list: Chapter[]) {
    setOpen(false);
    setError(null);
    setBusy([0, list.length]);
    try {
      await saveSeries(series, list, (d, t) => setBusy([d, t]));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  }
  const byNumber = [...ready].sort((a, b) => a.number - b.number);
  const unread = byNumber.filter((c) => !c.read).slice(0, 10);
  return (
    <>
      <span className="menu-wrap">
        <button className={`btn ${saved ? "on" : ""}`} onClick={() => setOpen(!open)} disabled={!!busy} aria-expanded={open}>
          <Icon name={saved ? "check" : "download"} size={18} />{" "}
          {busy ? `Saving… ${busy[0]}/${busy[1]} chapters` : saved ? `Saved · ${saved.chapters} chapters` : "Save offline"}
        </button>
        {open && (
          <div className="menu" role="menu">
            {unread.length > 0 && <button role="menuitem" onClick={() => save(unread)}>Next {unread.length} unread chapter{unread.length === 1 ? "" : "s"}</button>}
            <button role="menuitem" onClick={() => save(byNumber)}>All {byNumber.length} chapters</button>
            {saved && <button role="menuitem" className="danger" onClick={() => { setOpen(false); removeSaved(saved); }}>Remove from this device</button>}
          </div>
        )}
      </span>
      <ErrorBox error={error} />
    </>
  );
}
