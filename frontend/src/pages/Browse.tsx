import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { api, qs, type Website, type RemotePage, type RemoteSeries, type SourceInfo, type SourceResults } from "../api";
import TorrentSearch from "../components/TorrentSearch";
import { AddWebsite, WebsiteView } from "../components/Websites";
import { useAuth } from "../auth";
import { Cover, Empty, ErrorBox, Icon, Sentinel, Spinner } from "../components/ui";

type Tab = "popular" | "latest" | "search";

/** Browse a source: Popular, Latest and search, like Mihon's Browse tab (B1). */
export default function BrowsePage() {
  const [params, setParams] = useSearchParams();
  const sources = useQuery({ queryKey: ["sources"], queryFn: () => api<SourceInfo[]>("/sources") });
  const enabled = (sources.data ?? []).filter((s) => s.enabled);
  // Pasting a magnet link or .torrent file needs only the download engine; searching indexers also needs Prowlarr.
  const torrent = useQuery({ queryKey: ["torrents-available"], queryFn: () => api<{ enabled: boolean; search: boolean }>("/torrents/available"), retry: false });
  const hasTorrents = !!torrent.data?.enabled;
  const { user } = useAuth();
  const websites = useQuery({ queryKey: ["websites"], queryFn: () => api<Website[]>("/websites") });
  const sites = websites.data ?? [];
  const site = sites.find((w) => params.get("source") === `site-${w.id}`);
  const canEditSites = user?.role === "admin" || !!user?.can_add_sources;
  const [adding, setAdding] = useState(false);
  const torrents = !site && hasTorrents && (params.get("source") === "torrents" || (!enabled.length && !sites.length));
  const all = params.get("source") === "all" && enabled.length > 1;
  const sourceId = Number(params.get("source")) || enabled[0]?.id;
  const q = params.get("q") ?? "";
  const tab: Tab = q ? "search" : ((params.get("tab") as Tab) || "popular");
  const [input, setInput] = useState(q);
  useEffect(() => setInput(q), [q]);

  const set = (changes: Record<string, string | null>) =>
    setParams((p) => {
      const n = new URLSearchParams(p);
      for (const [k, v] of Object.entries(changes)) if (v) n.set(k, v); else n.delete(k);
      return n;
    }, { replace: true });

  if (sources.isLoading || torrent.isLoading || websites.isLoading) return <Spinner />;
  if (!enabled.length && !hasTorrents && !sites.length && !canEditSites) {
    return (
      <div className="page">
          <h1>Browse</h1>
        <Empty title="No sources turned on">An admin can turn sources on in Settings, or add some under Extensions.</Empty>
      </div>
    );
  }
  const source = enabled.find((s) => s.id === sourceId) ?? enabled[0];
  const onSource = !all && !torrents && !site && !!source;

  return (
    <div className="browse">
      <header className="browse-head">
        <h1>Browse</h1>
        <div className="source-tabs" role="tablist" aria-label="Sources">
          {enabled.length > 1 && (
            <button role="tab" aria-selected={all} className={all ? "on" : ""} onClick={() => set({ source: "all", tab: null })}>
              <Icon name="search" size={16} /> All sources
            </button>
          )}
          {enabled.map((s) => (
            <button key={s.id} role="tab" aria-selected={onSource && s.id === source.id} className={onSource && s.id === source.id ? "on" : ""}
              onClick={() => set({ source: String(s.id), q: null })}>
              <span className={`health-dot ${s.health}`} title={healthText(s)} /> {s.name}
            </button>
          ))}
          {sites.map((w) => (
            <button key={w.id} role="tab" aria-selected={site?.id === w.id} className={site?.id === w.id ? "on" : ""}
              onClick={() => set({ source: `site-${w.id}`, q: null })}>
              <Icon name="compass" size={16} /> {w.name}
            </button>
          ))}
          {hasTorrents && (
            <button role="tab" aria-selected={torrents} className={torrents ? "on" : ""} onClick={() => set({ source: "torrents", q: null })}>
              <Icon name="download" size={16} /> Torrents
            </button>
          )}
          {canEditSites && <button role="tab" aria-selected={false} onClick={() => setAdding(true)} title="Add a website">
            <Icon name="plus" size={16} /> Website
          </button>}
        </div>
      </header>
      {adding && <AddWebsite onClose={() => setAdding(false)} />}
      {site ? <WebsiteView key={site.id} site={site} torrents={hasTorrents} canEdit={canEditSites} /> : torrents ? <TorrentSearch search={!!torrent.data?.search} /> : !source ? (
        <Empty title="Nothing to browse yet">Add a website with “+ Website”, or ask an admin to turn on sources under Extensions.</Empty>
      ) : all ? (
        <>
          <div className="toolbar">
            <form className="search" onSubmit={(e) => { e.preventDefault(); set({ q: input.trim() || null }); }}>
              <Icon name="search" size={18} />
              <input type="search" placeholder="Search every source" value={input} onChange={(e) => setInput(e.target.value)}
                aria-label="Search every source" autoFocus />
            </form>
          </div>
          {q ? <AllResults key={q} q={q} /> : <Empty title="Search every source at once">Results are grouped by source.</Empty>}
        </>
      ) : <>
      {source.health !== "ok" && (
        <div className="warn-box">
          {source.name} is having trouble, so some results may be missing. Last error: {source.last_error ?? "unknown"}
        </div>
      )}
      <div className="toolbar">
        <form className="search" onSubmit={(e) => { e.preventDefault(); set({ q: input.trim() || null }); }}>
          <Icon name="search" size={18} />
          <input type="search" placeholder={`Search ${source.name}`} value={input} onChange={(e) => setInput(e.target.value)}
            aria-label={`Search ${source.name}`} />
        </form>
        <div className="segmented">
          <button className={tab === "popular" ? "on" : ""} onClick={() => set({ tab: null, q: null })}>Popular</button>
          <button className={tab === "latest" ? "on" : ""} onClick={() => set({ tab: "latest", q: null })}>Latest</button>
        </div>
      </div>
      <Results key={`${source.id}-${tab}-${q}`} source={source} tab={tab} q={q} />
      </>}
    </div>
  );
}

function AllResults({ q }: { q: string }) {
  const res = useQuery({
    queryKey: ["search-all", q],
    queryFn: () => api<SourceResults[]>(`/search${qs({ q })}`),
    staleTime: 5 * 60_000,
  });
  if (res.isLoading) return <Spinner />;
  if (res.error) return <ErrorBox error={res.error} />;
  return (
    <div className="search-groups">
      {res.data?.map((g) => (
        <section key={g.source_id}>
          <div className="panel-head">
            <h2 className="section-title">{g.name} {!g.error && <span className="muted small">({g.items.length})</span>}</h2>
            {g.items.length > 0 && <Link className="btn ghost small" to={`/browse?source=${g.source_id}&q=${encodeURIComponent(q)}`}>More from {g.name}</Link>}
          </div>
          {g.error ? <p className="error-text small">{g.error}</p>
            : !g.items.length ? <p className="muted small">Nothing found.</p>
            : <CardRow sourceId={g.source_id} items={g.items.slice(0, 12)} />}
        </section>
      ))}
    </div>
  );
}

function CardRow({ sourceId, items }: { sourceId: number; items: RemoteSeries[] }) {
  return (
    <div className="grid">
      {items.map((s) => <Card key={s.remote_id} sourceId={sourceId} s={s} />)}
    </div>
  );
}

function Card({ sourceId, s }: { sourceId: number; s: RemoteSeries }) {
  return (
    <Link className="item-card" to={`/browse/${sourceId}/series?remote_id=${encodeURIComponent(s.remote_id)}`}>
      <div className="cover-wrap">
        <Cover url={s.cover_url} title={s.title} />
        {s.series_id && <span className="on-server" title="Already on the server">✓</span>}
      </div>
      <div className="item-title" title={s.title}>{s.title}</div>
      {s.author && <div className="item-sub">{s.author}</div>}
    </Link>
  );
}

function healthText(s: SourceInfo) {
  return s.health === "ok" ? "Working" : `Having trouble: ${s.last_error ?? ""}`;
}

function Results({ source, tab, q }: { source: SourceInfo; tab: Tab; q: string }) {
  const list = useInfiniteQuery({
    queryKey: ["browse", source.id, tab, q],
    queryFn: ({ pageParam }) => api<RemotePage>(
      tab === "search" ? `/sources/${source.id}/search${qs({ q, page: pageParam })}` : `/sources/${source.id}/${tab}${qs({ page: pageParam })}`),
    initialPageParam: 1,
    getNextPageParam: (last) => (last.has_next ? last.page + 1 : undefined),
    staleTime: 5 * 60_000,
  });
  const loadMore = useCallback(() => { if (list.hasNextPage && !list.isFetchingNextPage) list.fetchNextPage(); }, [list]);
  const items = list.data?.pages.flatMap((p) => p.items) ?? [];

  if (list.isLoading) return <Spinner />;
  if (list.error) return <><ErrorBox error={list.error} /><button className="btn" onClick={() => list.refetch()}>Try again</button></>;
  if (!items.length) return <Empty title="Nothing found">{tab === "search" ? "Try other words." : ""}</Empty>;
  return (
    <>
      <CardRow sourceId={source.id} items={items} />
      <Sentinel onVisible={loadMore} active={!!list.hasNextPage} />
      {list.isFetchingNextPage && <Spinner />}
    </>
  );
}
