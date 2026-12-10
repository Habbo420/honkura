import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, type Job, type Page } from "../api";
import MagnetBox from "../components/MagnetBox";
import { Empty, Spinner } from "../components/ui";

/** Drop a magnet link or a .torrent file; Honkura downloads it and adds the book to the library. */
export default function TorrentsPage() {
  const available = useQuery({ queryKey: ["torrents-available"], queryFn: () => api<{ enabled: boolean }>("/torrents/available"), retry: false });
  const jobs = useQuery({
    queryKey: ["jobs", "torrent"],
    queryFn: () => api<Page<Job>>("/jobs?kind=torrent&page_size=15"),
    refetchInterval: 4000,
  });
  return (
    <div className="page">
      <h1>Torrents</h1>
      <p className="muted small">Copy a magnet link from a website (your website tabs are in <Link className="hit-link" to="/browse">Browse</Link>)
        and paste it here, or drop a <code>.torrent</code> file. Honkura downloads it and adds the book to your library.</p>
      {available.error ? <Empty title="Torrents are turned off for you">Ask an admin to tick “Use torrents” for your account.</Empty>
        : available.isLoading ? <Spinner />
        : !available.data?.enabled ? <Empty title="No torrent program set up">The server needs a torrent program (Transmission is included in compose.yaml).
            An admin can set its address under Settings → Torrents.</Empty>
        : <MagnetBox autoFocus />}
      <h2 className="section-title">Recent</h2>
      {jobs.isLoading ? <Spinner /> : !jobs.data?.items.length ? <p className="muted small">Nothing yet.</p> : (
        <ul className="ext-list">
          {jobs.data.items.map((j) => (
            <li key={j.id}>
              <div className="ext-text">
                <strong>{j.label ?? "Torrent"}</strong>
                <span className="muted small">{j.state === "failed" ? j.error : j.state === "done" ? j.message : `${j.state} · ${Math.round(j.progress)}% · ${j.message ?? ""}`}</span>
              </div>
            </li>
          ))}
        </ul>
      )}
      <p className="small"><Link className="hit-link" to="/downloads">Open Downloads</Link> for the full list and the Import inbox.</p>
    </div>
  );
}
