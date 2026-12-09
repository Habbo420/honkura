import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { api, qs, type RemotePage, type SourceInfo } from "../api";
import { Cover, Empty, ErrorBox, Icon, Sentinel, Spinner } from "../components/ui";

type Tab = "popular" | "latest" | "search";

/** Browse a source: Popular, Latest and search, like Mihon's Browse tab (B1). */
export default function BrowsePage() {
  const [params, setParams] = useSearchParams();
  const sources = useQuery({ queryKey: ["sources"], queryFn: () => api<SourceInfo[]>("/sources") });
  const enabled = (sources.data ?? []).filter((s) => s.enabled);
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

  if (sources.isLoading) return <Spinner />;
  if (!enabled.length) {
    return (
      <div className="page">
        <h1>Browse</h1>
        <Empty title="No sources turned on">An admin can turn sources on in Settings.</Empty>
      </div>
    );
  }
  const source = enabled.find((s) => s.id === sourceId) ?? enabled[0];

  return (
    <div className="browse">
      <header className="browse-head">
        <h1>Browse</h1>
        <div className="source-tabs" role="tablist" aria-label="Sources">
          {enabled.map((s) => (
            <button key={s.id} role="tab" aria-selected={s.id === source.id} className={s.id === source.id ? "on" : ""}
              onClick={() => set({ source: String(s.id), q: null })}>
              <span className={`health-dot ${s.health}`} title={healthText(s)} /> {s.name}
            </button>
          ))}
        </div>
      </header>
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
    </div>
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
      <div className="grid">
        {items.map((s) => (
          <Link key={s.remote_id} className="item-card"
            to={`/browse/${source.id}/series?remote_id=${encodeURIComponent(s.remote_id)}`}>
            <div className="cover-wrap">
              <Cover url={s.cover_url} title={s.title} />
              {s.series_id && <span className="on-server" title="Already on the server">✓</span>}
            </div>
            <div className="item-title" title={s.title}>{s.title}</div>
            {s.author && <div className="item-sub">{s.author}</div>}
          </Link>
        ))}
      </div>
      <Sentinel onVisible={loadMore} active={!!list.hasNextPage} />
      {list.isFetchingNextPage && <Spinner />}
    </>
  );
}
