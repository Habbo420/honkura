import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, formatSize, qs, type Release } from "../api";
import { Empty, ErrorBox, Icon, Spinner } from "./ui";

const CATEGORIES = [["ebooks", "E-books"], ["books", "All books"], ["comics", "Comics"], ["all", "Everything"]];

/** Search Prowlarr and send a result to qBittorrent. It then shows up in Downloads (T1, T2). */
export default function TorrentSearch() {
  const qc = useQueryClient();
  const [input, setInput] = useState("");
  const [q, setQ] = useState("");
  const [category, setCategory] = useState("ebooks");
  const [sent, setSent] = useState<Record<string, boolean>>({});
  const [error, setError] = useState<unknown>(null);
  const res = useQuery({
    queryKey: ["torrent-search", q, category],
    queryFn: () => api<Release[]>(`/torrents/search${qs({ q, category })}`),
    enabled: q.length >= 2,
    staleTime: 5 * 60_000,
    retry: false,
  });
  const [link, setLink] = useState("");
  const [dragging, setDragging] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  async function addMagnet(magnet: string) {
    setError(null);
    setNote(null);
    try {
      await api("/torrents/magnet", { body: { magnet: magnet.trim() } });
      setLink("");
      setNote("Sent to qBittorrent. Follow it on the Downloads page.");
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
      setNote(`${file.name} sent to qBittorrent. Follow it on the Downloads page.`);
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

  const send = useMutation({
    mutationFn: (r: Release) => api("/torrents", { body: { token: r.token } }),
    onSuccess: (_d, r) => { setSent((s) => ({ ...s, [r.token]: true })); qc.invalidateQueries({ queryKey: ["jobs"] }); },
    onError: setError,
  });

  return (
    <>
      <div className={`dropzone${dragging ? " over" : ""}`} onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)} onDrop={drop}>
        <form className="row" onSubmit={(e) => { e.preventDefault(); if (link.trim()) addMagnet(link); }}>
          <input value={link} onChange={(e) => setLink(e.target.value)} placeholder="Paste a magnet link, or drop one or a .torrent file here"
            aria-label="Magnet link" />
          <button className="btn small primary" disabled={!link.trim()}>Download</button>
          <label className="btn small">Choose .torrent
            <input type="file" accept=".torrent,application/x-bittorrent" hidden
              onChange={(e) => { const f = e.target.files?.[0]; if (f) addFile(f); e.target.value = ""; }} />
          </label>
        </form>
        {note && <p className="ok small">{note} <Link to="/downloads">Open Downloads</Link></p>}
      </div>
      <div className="toolbar">
        <form className="search" onSubmit={(e) => { e.preventDefault(); setQ(input.trim()); }}>
          <Icon name="search" size={18} />
          <input type="search" placeholder="Search for a book by title or author" value={input}
            onChange={(e) => setInput(e.target.value)} aria-label="Search torrents" autoFocus />
        </form>
        <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category">
          {CATEGORIES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      </div>
      <ErrorBox error={res.error ?? error} />

      {res.isFetching ? <Spinner /> : !q ? (
        <Empty title="Find a book on your indexers">Pick a result and Honkura downloads it, reads its details and adds it to
          your library. Files it can't identify wait in the Import inbox on the Downloads page.</Empty>
      ) : res.data && !res.data.length ? <Empty title="Nothing found">Try fewer words, or another category.</Empty> : (
        <ul className="ext-list torrent-list">
          {res.data?.map((r) => (
            <li key={r.token}>
              <div className="ext-text">
                <strong>{r.title}</strong>
                <span className="muted small">
                  {[formatSize(r.size), `${r.seeders ?? "?"} seeders`, r.indexer, r.published ? r.published.slice(0, 10) : null].filter(Boolean).join(" · ")}
                </span>
              </div>
              {sent[r.token] ? <Link className="btn small" to="/downloads">Sent · see Downloads</Link>
                : <button className="btn small primary" disabled={send.isPending} onClick={() => { setError(null); send.mutate(r); }}>Download</button>}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
