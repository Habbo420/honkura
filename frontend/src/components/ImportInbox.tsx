import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, formatSize, qs, type Candidate, type InboxItem } from "../api";
import { ErrorBox } from "./ui";

/** Downloaded files Honkura could not match confidently: pick the right book, type it in, or throw the file away (T4). */
export default function ImportInbox() {
  const inbox = useQuery({ queryKey: ["inbox"], queryFn: () => api<InboxItem[]>("/import/inbox") });
  if (!inbox.data?.length) return null;
  return (
    <section className="inbox">
      <h2 className="section-title">Import inbox ({inbox.data.length})</h2>
      <p className="muted small">Honkura wasn't sure what these files are. Choose the right book, or fill in the title yourself.</p>
      <ul className="jobs">{inbox.data.map((i) => <InboxRow key={i.id} item={i} />)}</ul>
    </section>
  );
}

function InboxRow({ item }: { item: InboxItem }) {
  const qc = useQueryClient();
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [title, setTitle] = useState(item.guessed_title ?? "");
  const [author, setAuthor] = useState(item.guessed_authors.join(", "));
  const [found, setFound] = useState<Candidate[] | null>(null);
  const candidates = found ?? item.candidates;

  async function run(fn: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
      await qc.invalidateQueries({ queryKey: ["inbox"] });
      qc.invalidateQueries({ queryKey: ["library"] });
      qc.invalidateQueries({ queryKey: ["titles"] });
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  const resolve = (body: { title: string; authors: string[]; candidate?: Candidate }) =>
    run(() => api(`/import/inbox/${item.id}/resolve`, { body }));
  const authors = author.split(",").map((a) => a.trim()).filter(Boolean);

  async function search(e: FormEvent) {
    e.preventDefault();
    if (!title.trim()) return;
    run(async () => setFound(await api<Candidate[]>(`/import/inbox/${item.id}/lookup${qs({ q: title.trim(), author: authors[0] })}`)));
  }

  return (
    <li>
      <div className="job-top">
        <strong>{item.original_name}</strong>
        <span className="muted small">{item.format.toUpperCase()} · {formatSize(item.size)}</span>
      </div>
      {item.reason && <p className="muted small">{item.reason}</p>}
      {candidates.length > 0 && (
        <ul className="ext-list">
          {candidates.map((c) => (
            <li key={c.key}>
              {c.cover_url ? <img className="ext-icon" src={c.cover_url} alt="" loading="lazy" referrerPolicy="no-referrer" /> : <span className="ext-icon" />}
              <div className="ext-text">
                <strong>{c.title}</strong>
                <span className="muted small">{[c.authors.join(", "), c.year].filter(Boolean).join(" · ")}</span>
              </div>
              <button className="btn small primary" disabled={busy} onClick={() => resolve({ title: c.title, authors: c.authors, candidate: c })}>This one</button>
            </li>
          ))}
        </ul>
      )}
      <form className="row" onSubmit={search}>
        <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Title" aria-label="Title" />
        <input value={author} onChange={(e) => setAuthor(e.target.value)} placeholder="Author" aria-label="Author" />
        <button className="btn small" disabled={busy || !title.trim()}>Look up</button>
        <button type="button" className="btn small" disabled={busy || !title.trim()} onClick={() => resolve({ title: title.trim(), authors })}>Import as typed</button>
        <button type="button" className="btn ghost small danger" disabled={busy}
          onClick={() => window.confirm("Throw this file away?") && run(() => api(`/import/inbox/${item.id}`, { method: "DELETE" }))}>Discard</button>
      </form>
      <ErrorBox error={error} />
    </li>
  );
}
