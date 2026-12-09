import { useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, qs, type RemotePage, type Series, type SourceInfo } from "../api";
import { Cover, ErrorBox, Icon, Modal, Spinner } from "./ui";

/** The sources a series downloads from, in order: the first is used, the others are fallbacks (D4). */
export function SeriesSources({ series, onChange }: { series: Series; onChange: () => void }) {
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const links = series.sources;

  async function run(fn: () => Promise<unknown>) {
    setError(null);
    try { await fn(); onChange(); } catch (e) { setError(e); }
  }
  const move = (i: number, d: number) => run(() => {
    const ids = links.map((l) => l.source_id);
    const [x] = ids.splice(i, 1);
    ids.splice(i + d, 0, x);
    return api(`/series/${series.id}/sources/order`, { method: "PUT", body: { source_ids: ids } });
  });
  const unlink = (sourceId: number, name: string) => {
    if (!window.confirm(`Stop using ${name} for this series? Chapters already on the server stay.`)) return;
    run(() => api(`/series/${series.id}/sources/${sourceId}`, { method: "DELETE" }));
  };

  return (
    <section className="series-sources">
      <div className="list-head">
        <h2>Sources</h2>
        <button className="btn ghost small" onClick={() => setAdding(true)}><Icon name="plus" size={16} /> {links.length ? "Add a fallback source" : "Link to a source"}</button>
      </div>
      <p className="muted small">Downloads use the first source. If a chapter fails there, Downloads offers the others.</p>
      <ErrorBox error={error} />
      {links.length === 0 ? <p className="muted small">None: this series was uploaded by hand.</p> : (
        <ol className="link-list">
          {links.map((l, i) => (
            <li key={l.source_id}>
              <span>{l.name}</span>
              {i === 0 && <span className="pill">used first</span>}
              <span className="grow" />
              <button className="icon-btn small" disabled={i === 0} onClick={() => move(i, -1)} aria-label={`Move ${l.name} up`}>↑</button>
              <button className="icon-btn small" disabled={i === links.length - 1} onClick={() => move(i, 1)} aria-label={`Move ${l.name} down`}>↓</button>
              <button className="btn ghost small danger" onClick={() => unlink(l.source_id, l.name)}>Remove</button>
            </li>
          ))}
        </ol>
      )}
      {adding && <FindSource series={series} onClose={() => setAdding(false)} onLinked={() => { setAdding(false); onChange(); }} />}
    </section>
  );
}

function FindSource({ series, onClose, onLinked }: { series: Series; onClose: () => void; onLinked: () => void }) {
  const sources = useQuery({ queryKey: ["sources"], queryFn: () => api<SourceInfo[]>("/sources") });
  const linked = new Set(series.sources.map((s) => s.source_id));
  const choices = (sources.data ?? []).filter((s) => s.enabled && !linked.has(s.id));
  const [sourceId, setSourceId] = useState<number | null>(null);
  const [q, setQ] = useState(series.title);
  const [query, setQuery] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const current = sourceId ?? choices[0]?.id ?? null;

  const results = useQuery({
    queryKey: ["browse", current, "search", query],
    queryFn: () => api<RemotePage>(`/sources/${current}/search${qs({ q: query })}`),
    enabled: !!current && !!query,
  });

  async function link(remoteId: string) {
    setBusy(remoteId);
    setError(null);
    try {
      await api(`/series/${series.id}/sources`, { body: { source_id: current, remote_id: remoteId } });
      onLinked();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  }

  return (
    <Modal title="Add a fallback source" onClose={onClose} wide>
      {sources.isLoading ? <Spinner /> : !choices.length ? <p>Every source that is turned on is already linked.</p> : (
        <>
          <form className="inline-form" onSubmit={(e: FormEvent) => { e.preventDefault(); setQuery(q.trim()); }}>
            <label>Source
              <select value={current ?? ""} onChange={(e) => { setSourceId(Number(e.target.value)); setQuery(null); }}>
                {choices.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select>
            </label>
            <label>Title <input value={q} onChange={(e) => setQ(e.target.value)} /></label>
            <button className="btn small primary">Search</button>
          </form>
          <ErrorBox error={results.error ?? error} />
          {results.isFetching ? <Spinner /> : results.data && (
            results.data.items.length === 0 ? <p className="muted">Nothing found. Try another title.</p> : (
              <ul className="pick-list">
                {results.data.items.map((r) => (
                  <li key={r.remote_id}>
                    <Cover url={r.cover_url} title={r.title} className="pick-cover" />
                    <div className="ext-text">
                      <strong>{r.title}</strong>
                      {r.author && <span className="muted small">{r.author}</span>}
                      {r.series_id && r.series_id !== series.id && <span className="error-text small">Already linked to another series</span>}
                    </div>
                    <button className="btn small" disabled={!!busy || (!!r.series_id && r.series_id !== series.id)} onClick={() => link(r.remote_id)}>
                      {busy === r.remote_id ? "Linking…" : "This one"}
                    </button>
                  </li>
                ))}
              </ul>
            )
          )}
        </>
      )}
    </Modal>
  );
}
