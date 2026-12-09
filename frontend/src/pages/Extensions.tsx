import { useMemo, useState, type FormEvent } from "react";

// "Hide 18+" is remembered in this browser. On by default.
function useHideAdult(): [boolean, (v: boolean) => void] {
  const [hide, set] = useState(() => localStorage.getItem("honkura.hideAdult") !== "false");
  return [hide, (v) => { localStorage.setItem("honkura.hideAdult", String(v)); set(v); }];
}

function HideAdultToggle({ hide, set }: { hide: boolean; set: (v: boolean) => void }) {
  return (
    <label className="toggle">
      <input type="checkbox" checked={hide} onChange={(e) => set(e.target.checked)} /> Hide 18+
    </label>
  );
}
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type NovelPlugin as NovelPluginT, type Extension, type SuwayomiSource, type SuwayomiStatus } from "../api";
import { useAuth } from "../auth";
import { Empty, ErrorBox, Icon, Spinner } from "../components/ui";

type Tab = "extensions" | "sources" | "repos";

/** Two kinds of add-ons: manga extensions (run by Suwayomi) and novel plugins (run by Honkura's Node.js host). */
export default function ExtensionsPage() {
  const { user } = useAuth();
  const [kind, setKind] = useState<"manga" | "novel">(() => (localStorage.getItem("honkura.extKind") === "novel" ? "novel" : "manga"));
  if (user?.role !== "admin") return <div className="page"><Empty title="Admins only" /></div>;
  const pick = (k: "manga" | "novel") => { localStorage.setItem("honkura.extKind", k); setKind(k); };
  return (
    <div className="page extensions">
      <h1>Extensions</h1>
      <div className="segmented" role="tablist" aria-label="Kind of extension">
        <button role="tab" aria-selected={kind === "manga"} className={kind === "manga" ? "on" : ""} onClick={() => pick("manga")}>Manga extensions</button>
        <button role="tab" aria-selected={kind === "novel"} className={kind === "novel" ? "on" : ""} onClick={() => pick("novel")}>Novel plugins</button>
      </div>
      {kind === "manga" ? <MangaExtensions /> : <NovelPlugins />}
    </div>
  );
}

function MangaExtensions() {
  const [tab, setTab] = useState<Tab>("extensions");
  const status = useQuery({ queryKey: ["suwayomi", "status"], queryFn: () => api<SuwayomiStatus>("/suwayomi/status") });
  return (
    <>
      {status.isLoading ? <Spinner /> : !status.data?.reachable ? (
        <div className="warn-box">
          {status.data?.configured
            ? <>Can't reach Suwayomi: {status.data.error}</>
            : <>Suwayomi isn't set up yet. Add its address under <Link className="hit-link" to="/settings">Settings → Suwayomi</Link>.</>}
        </div>
      ) : (
        <>
          <p className="muted small">Suwayomi {status.data.version} runs the extensions. Honkura ships with none: you choose
            the repositories, and you are responsible for what you add.</p>
          <div className="segmented" role="tablist">
            <button role="tab" aria-selected={tab === "extensions"} className={tab === "extensions" ? "on" : ""} onClick={() => setTab("extensions")}>Extensions</button>
            <button role="tab" aria-selected={tab === "sources"} className={tab === "sources" ? "on" : ""} onClick={() => setTab("sources")}>Sources in Browse</button>
            <button role="tab" aria-selected={tab === "repos"} className={tab === "repos" ? "on" : ""} onClick={() => setTab("repos")}>Repositories</button>
          </div>
          {tab === "extensions" && <ExtensionList onSources={() => setTab("sources")} />}
          {tab === "sources" && <SourceList />}
          {tab === "repos" && <Repos />}
        </>
      )}
    </>
  );
}

/** LNReader-style novel plugins: add a plugin list, install plugins, each becomes a source in Browse. */
function NovelPlugins() {
  const qc = useQueryClient();
  const [filter, setFilter] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [repo, setRepo] = useState("");
  const [refresh, setRefresh] = useState(false);
  const status = useQuery({ queryKey: ["novel", "status"], queryFn: () => api<{ available: boolean; message: string }>("/novel/status") });
  const repos = useQuery({ queryKey: ["novel", "repos"], queryFn: () => api<string[]>("/novel/repos") });
  const plugins = useQuery({
    queryKey: ["novel", "plugins", refresh],
    queryFn: () => api<NovelPluginT[]>(`/novel/plugins${refresh ? "?refresh=true" : ""}`),
    enabled: !!repos.data?.length || !!status.data?.available,
  });
  const shown = useMemo(() => {
    const f = filter.trim().toLowerCase();
    return (plugins.data ?? []).filter((p) => !f || p.name.toLowerCase().includes(f) || (p.lang ?? "").toLowerCase().includes(f));
  }, [plugins.data, filter]);

  async function run(fn: () => Promise<unknown>, key: string) {
    setBusy(key);
    setError(null);
    try {
      await fn();
      await qc.invalidateQueries({ queryKey: ["novel"] });
      await qc.invalidateQueries({ queryKey: ["sources"] });
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  }
  const act = (p: NovelPluginT, action: "install" | "uninstall") => {
    if (action === "uninstall" && !window.confirm(`Remove ${p.name}? Novels you already added keep their downloaded chapters.`)) return;
    return run(() => api(`/novel/plugins/${encodeURIComponent(p.id)}/${action}`, { method: "POST" }), p.id);
  };

  if (status.isLoading) return <Spinner />;
  if (!status.data?.available) return <div className="warn-box">Novel plugins can't run on this server: {status.data?.message}</div>;
  return (
    <>
      <p className="muted small">Novel plugins are small programs (the LNReader format) that read a novel website. Honkura ships with none and
        no list of them: add the address of a plugin list you trust. A plugin is other people's code, so it runs in a locked-down
        process on the server that can only reach the public internet. Sites protected by a "verify you are human" check won't work.</p>
      <form className="toolbar" onSubmit={(e: FormEvent) => { e.preventDefault(); if (repo.trim()) run(async () => { await api("/novel/repos", { body: { url: repo.trim() } }); setRepo(""); }, "repo"); }}>
        <div className="search">
          <input type="url" placeholder="Plugin list address (https://…/plugins.json)" value={repo} onChange={(e) => setRepo(e.target.value)} aria-label="Plugin list address" />
        </div>
        <button className="btn primary small" disabled={busy === "repo" || !repo.trim()}>Add list</button>
      </form>
      {repos.data?.map((url) => (
        <div key={url} className="row small">
          <span className="muted" style={{ flex: 1, overflowWrap: "anywhere" }}>{url}</span>
          <button className="btn ghost small" onClick={() => run(() => api(`/novel/repos?url=${encodeURIComponent(url)}`, { method: "DELETE" }), url)}>Remove list</button>
        </div>
      ))}
      <ErrorBox error={error ?? plugins.error} />
      {!repos.data?.length ? <Empty title="No plugin list yet">Paste the address of a plugin list above.</Empty> : (
        <>
          <div className="toolbar">
            <div className="search">
              <Icon name="search" size={18} />
              <input type="search" placeholder="Filter by name or language" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter plugins" />
            </div>
            <button className="btn small" onClick={() => { setRefresh(true); qc.invalidateQueries({ queryKey: ["novel", "plugins"] }); }}>Refresh</button>
          </div>
          {plugins.isLoading ? <Spinner /> : shown.length === 0 ? <Empty title="Nothing matches" /> : (
            <ul className="ext-list">
              {shown.map((p) => (
                <li key={p.id}>
                  <div className="ext-text">
                    <strong>{p.name}</strong>
                    <span className="muted small">{[p.lang, `v${p.installed_version ?? p.version}`, p.site?.replace(/^https?:\/\//, "")].filter(Boolean).join(" · ")}</span>
                  </div>
                  {p.installed ? (
                    <>
                      {p.update_available && <button className="btn small" disabled={busy === p.id} onClick={() => act(p, "install")}>Update</button>}
                      <button className="btn ghost small" disabled={busy === p.id} onClick={() => act(p, "uninstall")}>Remove</button>
                    </>
                  ) : <button className="btn primary small" disabled={busy === p.id} onClick={() => act(p, "install")}>{busy === p.id ? "Installing…" : "Install"}</button>}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </>
  );
}

function ExtensionList({ onSources }: { onSources: () => void }) {
  const qc = useQueryClient();
  const [filter, setFilter] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [refresh, setRefresh] = useState(false);
  const [hideAdult, setHideAdult] = useHideAdult();
  const list = useQuery({
    queryKey: ["suwayomi", "extensions", refresh],
    queryFn: () => api<Extension[]>(`/suwayomi/extensions${refresh ? "?refresh=true" : ""}`),
  });
  const shown = useMemo(() => {
    const f = filter.trim().toLowerCase();
    return (list.data ?? []).filter((e) =>
      (!f || e.name.toLowerCase().includes(f) || e.lang.toLowerCase() === f) &&
      !(hideAdult && e.nsfw && !e.installed));  // an installed one always stays visible so it can be removed
  }, [list.data, filter, hideAdult]);

  async function act(e: Extension, action: "install" | "update" | "uninstall") {
    if (action === "uninstall" && !window.confirm(`Remove ${e.name}? Its sources stop working until you install it again.`)) return;
    setBusy(e.pkg_name);
    setError(null);
    try {
      await api(`/suwayomi/extensions/${encodeURIComponent(e.pkg_name)}/${action}`, { method: "POST" });
      await qc.invalidateQueries({ queryKey: ["suwayomi"] });
    } catch (err) {
      setError(err);
    } finally {
      setBusy(null);
    }
  }

  const installed = shown.filter((e) => e.installed);
  const available = shown.filter((e) => !e.installed);
  return (
    <>
      <div className="toolbar">
        <div className="search">
          <Icon name="search" size={18} />
          <input type="search" placeholder="Filter by name or language code" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter extensions" />
        </div>
        <HideAdultToggle hide={hideAdult} set={setHideAdult} />
        <button className="btn small" onClick={() => { setRefresh(true); qc.invalidateQueries({ queryKey: ["suwayomi", "extensions"] }); }}>
          Check repositories for updates
        </button>
      </div>
      <ErrorBox error={list.error ?? error} />
      {list.isLoading ? <Spinner /> : !list.data?.length ? (
        <Empty title="No extensions yet">Add a repository first, on the Repositories tab.</Empty>
      ) : (
        <>
          {installed.length > 0 && <h2 className="section-title">Installed ({installed.length})</h2>}
          <ul className="ext-list">
            {installed.map((e) => (
              <ExtRow key={e.pkg_name} e={e} busy={busy === e.pkg_name}>
                {e.has_update && <button className="btn small primary" disabled={!!busy} onClick={() => act(e, "update")}>Update</button>}
                <button className="btn small" onClick={onSources}>Choose sources</button>
                <button className="btn ghost small danger" disabled={!!busy} onClick={() => act(e, "uninstall")}>Remove</button>
              </ExtRow>
            ))}
          </ul>
          {available.length > 0 && <h2 className="section-title">Available ({available.length})</h2>}
          <ul className="ext-list">
            {available.slice(0, 300).map((e) => (
              <ExtRow key={e.pkg_name} e={e} busy={busy === e.pkg_name}>
                <button className="btn small" disabled={!!busy} onClick={() => act(e, "install")}>Install</button>
              </ExtRow>
            ))}
          </ul>
          {available.length > 300 && <p className="muted small">Showing 300 of {available.length}. Filter to find others.</p>}
        </>
      )}
    </>
  );
}

function ExtRow({ e, busy, children }: { e: Extension; busy: boolean; children: React.ReactNode }) {
  return (
    <li>
      {e.icon_url ? <img className="ext-icon" src={e.icon_url} alt="" loading="lazy" /> : <span className="ext-icon" />}
      <div className="ext-text">
        <strong>{e.name}</strong>
        <span className="muted small">
          {[e.lang.toUpperCase(), `v${e.version}`, e.store, e.obsolete ? "no longer in its repository" : null].filter(Boolean).join(" · ")}
        </span>
      </div>
      {e.nsfw && <span className="pill warn">18+</span>}
      <div className="row">{busy ? <Spinner /> : children}</div>
    </li>
  );
}

function SourceList() {
  const qc = useQueryClient();
  const [filter, setFilter] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState<Record<string, boolean>>({});
  const [hideAdult, setHideAdult] = useHideAdult();
  const list = useQuery({ queryKey: ["suwayomi", "sources"], queryFn: () => api<SuwayomiSource[]>("/suwayomi/sources") });
  const shown = (list.data ?? []).filter((s) => {
    const f = filter.trim().toLowerCase();
    return (!f || s.display_name.toLowerCase().includes(f) || s.lang.toLowerCase() === f) &&
      !(hideAdult && s.nsfw && !s.source_id);  // one already in Browse stays visible
  });

  async function toggle(s: SuwayomiSource) {
    setError(null);
    setPending((p) => ({ ...p, [s.remote_source]: !s.source_id }));  // show the new state right away
    try {
      if (s.source_id) await api(`/suwayomi/sources/${s.source_id}`, { method: "DELETE" });
      else await api("/suwayomi/sources", { body: { remote_source: s.remote_source } });
      await qc.invalidateQueries({ queryKey: ["suwayomi", "sources"] });
      qc.invalidateQueries({ queryKey: ["sources"] });
    } catch (e) {
      setError(e);
    } finally {
      setPending((p) => { const n = { ...p }; delete n[s.remote_source]; return n; });
    }
  }

  return (
    <>
      <p className="muted small">One extension often has a source per language. Tick the ones you want in Browse.
        Taking one out keeps the chapters already downloaded from it.</p>
      <div className="toolbar">
        <div className="search">
          <Icon name="search" size={18} />
          <input type="search" placeholder="Filter by name or language code (en, es…)" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter sources" />
        </div>
        <HideAdultToggle hide={hideAdult} set={setHideAdult} />
      </div>
      <ErrorBox error={list.error ?? error} />
      {list.isLoading ? <Spinner /> : !shown.length ? <Empty title="No sources">Install an extension first.</Empty> : (
        <ul className="ext-list">
          {shown.map((s) => (
            <li key={s.remote_source}>
              {s.icon_url ? <img className="ext-icon" src={s.icon_url} alt="" loading="lazy" /> : <span className="ext-icon" />}
              <div className="ext-text">
                <strong>{s.display_name}</strong>
                <span className="muted small">{s.extension}</span>
              </div>
              {s.nsfw && <span className="pill warn">18+</span>}
              <label className="toggle">
                <input type="checkbox" checked={pending[s.remote_source] ?? !!s.source_id}
                  disabled={s.remote_source in pending} onChange={() => toggle(s)} /> In Browse
              </label>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function Repos() {
  const qc = useQueryClient();
  const [url, setUrl] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const stores = useQuery({ queryKey: ["suwayomi", "stores"], queryFn: () => api<{ name: string; index_url: string }[]>("/suwayomi/stores") });

  async function add(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await api("/suwayomi/stores", { body: { index_url: url.trim() } });
      setUrl("");
      qc.invalidateQueries({ queryKey: ["suwayomi"] });
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }
  async function remove(indexUrl: string) {
    if (!window.confirm("Remove this repository? Installed extensions stay installed.")) return;
    await api(`/suwayomi/stores?index_url=${encodeURIComponent(indexUrl)}`, { method: "DELETE" });
    qc.invalidateQueries({ queryKey: ["suwayomi"] });
  }

  return (
    <>
      <p className="muted small">A repository is a list of extensions, given by its index address (the same address Mihon uses,
        ending in index.min.json).</p>
      <form className="inline-form" onSubmit={add}>
        <label>Repository address
          <input type="url" required placeholder="https://…/index.min.json" value={url} onChange={(e) => setUrl(e.target.value)} />
        </label>
        <button className="btn small primary" disabled={busy}>{busy ? "Adding…" : "Add"}</button>
      </form>
      <ErrorBox error={stores.error ?? error} />
      {stores.isLoading ? <Spinner /> : !stores.data?.length ? <Empty title="No repositories" /> : (
        <ul className="ext-list">
          {stores.data.map((s) => (
            <li key={s.index_url}>
              <div className="ext-text"><strong>{s.name}</strong><span className="muted small break">{s.index_url}</span></div>
              <button className="btn ghost small danger" onClick={() => remove(s.index_url)}>Remove</button>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
