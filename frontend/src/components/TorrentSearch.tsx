import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, formatSize, qs, type Release } from "../api";
import MagnetBox from "./MagnetBox";
import { Empty, ErrorBox, Icon, Spinner } from "./ui";

const CATEGORIES = [["ebooks", "E-books"], ["books", "All books"], ["comics", "Comics"], ["all", "Everything"]];

/** Search Prowlarr and send a result to the download program. It then shows up in Downloads (T1, T2). */
export default function TorrentSearch({ search = true }: { search?: boolean }) {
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
  const send = useMutation({
    mutationFn: (r: Release) => api("/torrents", { body: { token: r.token } }),
    onSuccess: (_d, r) => { setSent((s) => ({ ...s, [r.token]: true })); qc.invalidateQueries({ queryKey: ["jobs"] }); },
    onError: setError,
  });

  return (
    <>
      <MagnetBox />
      {search && <div className="toolbar">
        <form className="search" onSubmit={(e) => { e.preventDefault(); setQ(input.trim()); }}>
          <Icon name="search" size={18} />
          <input type="search" placeholder="Search for a book by title or author" value={input}
            onChange={(e) => setInput(e.target.value)} aria-label="Search torrents" autoFocus />
        </form>
        <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category">
          {CATEGORIES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      </div>}
      {!search && <Empty title="Paste a magnet link or drop a .torrent file">Open one of your website tabs, copy a magnet link
        there, and paste it above. Honkura downloads it and adds the book to your library.</Empty>}
      {search && <ErrorBox error={res.error ?? error} />}

      {!search ? null : res.isFetching ? <Spinner /> : !q ? (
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
