import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { api, qs, type Facets, type LibraryItem, type Page } from "../api";
import { useAuth } from "../auth";
import { DRAG_TYPE, FolderTree, useFolders } from "../components/Folders";
import UploadDialog from "../components/UploadDialog";
import { Cover, Empty, ErrorBox, Icon, Sentinel, Spinner } from "../components/ui";

const PAGE_SIZE = 60;
const FACETS: { key: keyof Facets; param: string; label: string }[] = [
  { key: "authors", param: "author", label: "Authors" },
  { key: "series", param: "series", label: "Series" },
  { key: "tags", param: "tag", label: "Tags" },
  { key: "formats", param: "format", label: "Formats" },
  { key: "languages", param: "language", label: "Languages" },
  { key: "publishers", param: "publisher", label: "Publisher" },
  { key: "ratings", param: "rating", label: "Rating" },
];
const FILTER_PARAMS = ["folder", ...FACETS.map((f) => f.param)];

export default function LibraryPage() {
  const [params, setParams] = useSearchParams();
  const [search, setSearch] = useState(params.get("q") ?? "");
  const [showPanel, setShowPanel] = useState(false);
  const [uploading, setUploading] = useState(false);

  const { user } = useAuth();
  const showManga = user?.show_manga !== false, showBooks = user?.show_books !== false;
  // Someone who turned one type off only ever sees the other; with both on, the tabs choose.
  const kind = !showBooks ? "series" : !showManga ? "book" : (params.get("kind") ?? "");
  const scope = params.get("scope") ?? "library";
  const sort = params.get("sort") ?? "title";
  const unread = params.get("unread") === "1";
  const folder = params.get("folder") ? Number(params.get("folder")) : null;

  const set = useCallback((changes: Record<string, string | null>) => {
    setParams((p) => {
      const n = new URLSearchParams(p);
      for (const [k, v] of Object.entries(changes)) if (v === null || v === "") n.delete(k); else n.set(k, v);
      return n;
    }, { replace: true });
  }, [setParams]);

  // Search as you type, after a short pause.
  useEffect(() => {
    const t = setTimeout(() => { if ((params.get("q") ?? "") !== search) set({ q: search }); }, 300);
    return () => clearTimeout(t);
  }, [search, params, set]);

  const query = useMemo(() => ({
    scope, kind: kind || undefined, sort, q: params.get("q") || undefined, unread: unread ? true : undefined,
    folder_id: folder ?? undefined,
    ...Object.fromEntries(FACETS.map((f) => [f.param, params.get(f.param) ?? undefined])),
  }), [scope, kind, sort, params, unread, folder]);

  const list = useInfiniteQuery({
    queryKey: ["library", query],
    queryFn: ({ pageParam }) => api<Page<LibraryItem>>(`/library${qs({ ...query, page: pageParam, page_size: PAGE_SIZE })}`),
    initialPageParam: 1,
    getNextPageParam: (last) => (last.page * last.page_size < last.total ? last.page + 1 : undefined),
    placeholderData: (prev) => prev,
  });
  const facets = useQuery({
    queryKey: ["facets", scope, kind],
    queryFn: () => api<Facets>(`/library/facets${qs({ scope, kind: kind || undefined })}`),
  });
  const titles = useQuery({
    queryKey: ["titles", scope, kind],
    queryFn: () => api<{ kind: "series" | "book"; id: number; title: string }[]>(`/library/titles${qs({ scope, kind: kind || undefined })}`),
  });
  const folders = useFolders();

  // Come back to the same scroll position after opening a title.
  useEffect(() => {
    const key = `scroll:${params.toString()}`;
    const saved = sessionStorage.getItem(key);
    const box = document.querySelector<HTMLElement>(".shell > .content");
    const inner = !!box && getComputedStyle(box).overflowY === "auto";  // phones scroll inside .content, wide screens scroll the page
    const target: HTMLElement | Window = inner ? box! : window;
    const pos = () => (inner ? box!.scrollTop : window.scrollY);
    if (saved && list.data) target.scrollTo(0, Number(saved));
    const save = () => sessionStorage.setItem(key, String(pos()));
    target.addEventListener("scroll", save, { passive: true });
    return () => target.removeEventListener("scroll", save);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params.toString(), !!list.data]);

  const items = list.data?.pages.flatMap((p) => p.items) ?? [];
  const total = list.data?.pages[0]?.total ?? 0;
  const activeFilters = FILTER_PARAMS.filter((p) => params.get(p));
  const folderName = folders.data?.find((f) => f.id === folder)?.name;
  const loadMore = useCallback(() => { if (list.hasNextPage && !list.isFetchingNextPage) list.fetchNextPage(); }, [list]);

  return (
    <div className="library">
      <aside className={`browse-panel ${showPanel ? "show" : ""}`}>
        <div className="panel-mobile-head">
          <h2>Filters</h2>
          <button className="icon-btn" onClick={() => setShowPanel(false)} aria-label="Close filters"><Icon name="close" /></button>
        </div>
        <div className="panel-section show-options">
          <label className="toggle"><input type="checkbox" checked={unread} onChange={(e) => set({ unread: e.target.checked ? "1" : null })} /> Unread only</label>
          <label className="toggle" title="Also show titles other people added that are not in your library">
            <input type="checkbox" checked={scope === "all"} onChange={(e) => set({ scope: e.target.checked ? "all" : null })} /> Whole server
          </label>
        </div>
        <FolderTree selected={folder} onSelect={(id) => set({ folder: id ? String(id) : null })} />
        {!!titles.data?.length && (
          <details className="panel-section facet titles">
            <summary><h3>Titles</h3><span className="count">{titles.data.length}</span></summary>
            <ul>
              {titles.data.map((t) => (
                <li key={`${t.kind}-${t.id}`}>
                  <Link to={t.kind === "series" ? `/series/${t.id}` : `/books/${t.id}`} title={t.title}>
                    <span>{t.title}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </details>
        )}
        {FACETS.map((f) => {
          const values = facets.data?.[f.key] ?? [];
          if (!values.length) return null;
          return (
            <details key={f.key} className="panel-section facet" open={!!params.get(f.param)}>
              <summary><h3>{f.label}</h3><span className="count">{values.length}</span></summary>
              <ul>
                {values.map((v) => {
                  const active = params.get(f.param) === v.value;
                  return (
                    <li key={v.value}>
                      <button className={active ? "active" : ""} onClick={() => set({ [f.param]: active ? null : v.value })}>
                        <span>{f.key === "ratings" ? `${"★".repeat(Math.round(Number(v.value) / 2))} (${v.value}/10)` : v.value}</span>
                        <span className="count">{v.count}</span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </details>
          );
        })}
      </aside>
      {showPanel && <div className="scrim" onClick={() => setShowPanel(false)} />}

      <section className="library-main">
        <header className="toolbar">
          <div className="search">
            <Icon name="search" size={18} />
            <input type="search" placeholder="Search title, author, tag" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search" />
          </div>
          <button className="btn panel-toggle" onClick={() => setShowPanel(true)}>
            <Icon name="filter" size={18} /> Filters{activeFilters.length ? ` (${activeFilters.length})` : ""}
          </button>
          <select value={sort} onChange={(e) => set({ sort: e.target.value === "title" ? null : e.target.value })} aria-label="Sort">
            <option value="title">Title</option>
            <option value="recently_read">Recently read</option>
            <option value="recently_added">Recently added</option>
            <option value="author">Author</option>
          </select>
          <button className="btn primary" onClick={() => setUploading(true)}><Icon name="upload" size={18} /> Upload</button>
        </header>

        <div className="chips-row">
          {showManga && showBooks && (
            <div className="segmented" role="tablist" aria-label="Show">
              {[["", "All"], ["series", "Manga/Comic"], ["book", "Books"]].map(([v, label]) => (
                <button key={v} role="tab" aria-selected={kind === v} className={kind === v ? "on" : ""} onClick={() => set({ kind: v || null })}>{label}</button>
              ))}
            </div>
          )}
          {activeFilters.map((p) => (
            <button key={p} className="chip" onClick={() => set({ [p]: null })}>
              {p === "folder" ? `Folder: ${folderName ?? "…"}` : `${p}: ${params.get(p)}`} <Icon name="close" size={14} />
            </button>
          ))}
        </div>

        <ErrorBox error={list.error} />
        {list.isLoading ? <Spinner /> : items.length === 0 ? (
          <LibraryEmpty filtered={activeFilters.length > 0 || !!params.get("q") || unread || !!kind} scope={scope}
            onUpload={() => setUploading(true)} />
        ) : (
          <>
            <p className="muted small count-line">{total} {total === 1 ? "title" : "titles"}</p>
            <div className="grid">
              {items.map((it) => <ItemCard key={`${it.kind}-${it.id}`} item={it} />)}
            </div>
            <Sentinel onVisible={loadMore} active={!!list.hasNextPage} />
            {list.isFetchingNextPage && <Spinner />}
          </>
        )}
      </section>
      {uploading && <UploadDialog onClose={() => setUploading(false)} />}
    </div>
  );
}

function LibraryEmpty({ filtered, scope, onUpload }: { filtered: boolean; scope: string; onUpload: () => void }) {
  if (filtered) return <Empty title="Nothing matches">Try fewer filters or another search.</Empty>;
  return (
    <Empty title={scope === "all" ? "The server is empty" : "Your library is empty"}>
      <p>Upload EPUB, PDF, CBZ or CBR files to get started{scope === "library" ? ", or turn on “Whole server” to add what others uploaded" : ""}.</p>
      <button className="btn primary" onClick={onUpload}><Icon name="upload" size={18} /> Upload files</button>
    </Empty>
  );
}

function ItemCard({ item }: { item: LibraryItem }) {
  const href = item.kind === "series" ? `/series/${item.id}` : `/books/${item.id}`;
  const ref = item.kind === "series" ? { series_id: item.id } : { book_id: item.id };
  return (
    <Link to={href} className="item-card" draggable
      onDragStart={(e) => { e.dataTransfer.setData(DRAG_TYPE, JSON.stringify(ref)); e.dataTransfer.effectAllowed = "copy"; }}>
      <div className="cover-wrap">
        <Cover url={item.cover_url} title={item.title} />
        {item.kind === "series" && item.unread_count > 0 && <span className="badge">{item.unread_count}</span>}
        {item.kind === "series" && item.media === "novel" && <span className="format-tag">NOVEL</span>}
        {item.kind === "book" && <span className="format-tag">{item.formats.join(" · ").toUpperCase()}</span>}
        {!item.in_library && <span className="not-in-lib" title="Not in your library">+</span>}
        {item.kind === "book" && item.progress_percent ? (
          <div className="read-bar"><div style={{ width: `${Math.min(100, item.progress_percent)}%` }} /></div>
        ) : null}
      </div>
      <div className="item-title" title={item.title}>{item.title}</div>
      {item.authors.length > 0 && <div className="item-sub">{item.authors.join(", ")}</div>}
    </Link>
  );
}
