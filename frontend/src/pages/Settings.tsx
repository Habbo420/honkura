import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { formatSize, api, deviceName, type Page, type ServerSettings, type SourceInfo, type SuwayomiStatus, type TorrentStatus, type BackupInfo, type User } from "../api";
import { useAuth } from "../auth";
import { ErrorBox, Icon, Modal, Spinner } from "../components/ui";

export default function SettingsPage() {
  const { user, logout } = useAuth();
  return (
    <div className="page settings">
      <h1>Settings</h1>
      <section className="card">
        <h2>Your account</h2>
        <p>Logged in as <strong>{user?.username}</strong>{user?.role === "admin" && " (admin)"}.</p>
        <DeviceName />
        <ChangePassword />
        <button className="btn" onClick={logout}>Log out</button>
      </section>
      {user?.role === "admin" && <UsersAdmin me={user} />}
      {user?.role === "admin" && <SourcesAdmin />}
      <ReaderApps />
      {user?.role === "admin" && <SuwayomiAdmin />}
      {user?.role === "admin" && <ChecksAdmin />}
      {user?.role === "admin" && <TorrentsAdmin />}
      {user?.role === "admin" && <BackupsAdmin />}
      <section className="card">
        <h2>About</h2>
        <p className="muted">Honkura · <a className="hit-link" href="/api/docs" target="_blank" rel="noreferrer">API documentation</a></p>
      </section>
    </div>
  );
}

function DeviceName() {
  const [name, setName] = useState(deviceName());
  const [saved, setSaved] = useState(false);
  return (
    <form className="inline-form" onSubmit={(e) => { e.preventDefault(); localStorage.setItem("honkura-device", name.trim() || deviceName()); setSaved(true); }}>
      <label>
        This device's name <span className="muted small">(reading positions are kept per device)</span>
        <input value={name} maxLength={64} onChange={(e) => { setName(e.target.value); setSaved(false); }} />
      </label>
      <button className="btn">{saved ? "Saved" : "Save"}</button>
    </form>
  );
}

function ChangePassword() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await api("/auth/password", { body: { current_password: current, new_password: next } });
      setMsg("Password changed. Your other devices were logged out.");
      setCurrent("");
      setNext("");
    } catch (err) {
      setError(err);
    }
  }
  return (
    <details>
      <summary>Change password</summary>
      <form className="form" onSubmit={submit}>
        <label>Current password<input type="password" value={current} onChange={(e) => setCurrent(e.target.value)} required autoComplete="current-password" /></label>
        <label>New password (8 or more characters)<input type="password" value={next} onChange={(e) => setNext(e.target.value)} required minLength={8} autoComplete="new-password" /></label>
        <ErrorBox error={error} />
        {msg && <p className="ok">{msg}</p>}
        <button className="btn primary">Change password</button>
      </form>
    </details>
  );
}

const FLAGS: { key: "can_download" | "can_add_sources" | "can_torrent"; label: string }[] = [
  { key: "can_download", label: "Download and convert" },
  { key: "can_add_sources", label: "Add sources" },
  { key: "can_torrent", label: "Use torrents" },
];

function UsersAdmin({ me }: { me: User }) {
  const qc = useQueryClient();
  const users = useQuery({ queryKey: ["users"], queryFn: () => api<Page<User>>("/users?page_size=200") });
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function update(u: User, body: Partial<User> & { password?: string }) {
    setError(null);
    try {
      await api(`/users/${u.id}`, { method: "PATCH", body });
      qc.invalidateQueries({ queryKey: ["users"] });
    } catch (e) {
      setError(e);
    }
  }
  async function remove(u: User) {
    if (!window.confirm(`Delete the account "${u.username}"? Their library, folders and reading positions are deleted. Files stay on the server.`)) return;
    setError(null);
    try {
      await api(`/users/${u.id}`, { method: "DELETE" });
      qc.invalidateQueries({ queryKey: ["users"] });
    } catch (e) {
      setError(e);
    }
  }
  function resetPassword(u: User) {
    const pw = window.prompt(`New password for ${u.username} (8 or more characters):`);
    if (pw && pw.length >= 8) update(u, { password: pw });
    else if (pw) setError(new Error("The password must be at least 8 characters."));
  }

  return (
    <section className="card">
      <div className="panel-head">
        <h2>Accounts</h2>
        <button className="btn primary small" onClick={() => setCreating(true)}><Icon name="plus" size={16} /> New account</button>
      </div>
      <ErrorBox error={error} />
      {users.isLoading ? <Spinner /> : (
        <div className="table-wrap">
          <table className="users">
            <thead><tr><th>Name</th><th>Admin</th>{FLAGS.map((f) => <th key={f.key}>{f.label}</th>)}<th>Active</th><th /></tr></thead>
            <tbody>
              {users.data?.items.map((u) => (
                <tr key={u.id} className={u.disabled ? "disabled" : ""}>
                  <td>{u.username}{u.id === me.id && <span className="muted small"> (you)</span>}</td>
                  <td><label className="hit"><input type="checkbox" aria-label="Admin" checked={u.role === "admin"} onChange={(e) => update(u, { role: e.target.checked ? "admin" : "user" })} /></label></td>
                  {FLAGS.map((f) => (
                    <td key={f.key}>
                      <label className="hit"><input type="checkbox" aria-label={f.label} checked={u.role === "admin" || u[f.key]} disabled={u.role === "admin"}
                        onChange={(e) => update(u, { [f.key]: e.target.checked })} /></label>
                    </td>
                  ))}
                  <td><label className="hit"><input type="checkbox" aria-label="Active" checked={!u.disabled} onChange={(e) => update(u, { disabled: !e.target.checked })} /></label></td>
                  <td className="row-actions">
                    <button className="btn ghost small" onClick={() => resetPassword(u)}>Reset password</button>
                    {u.id !== me.id && <button className="btn ghost small danger" onClick={() => remove(u)}>Delete</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {creating && <CreateUser onClose={() => setCreating(false)} />}
    </section>
  );
}

function CreateUser({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const [form, setForm] = useState({ username: "", password: "", role: "user", can_download: true, can_add_sources: false, can_torrent: false });
  const [error, setError] = useState<unknown>(null);
  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      await api("/users", { body: form });
      qc.invalidateQueries({ queryKey: ["users"] });
      onClose();
    } catch (err) {
      setError(err);
    }
  }
  return (
    <Modal title="New account" onClose={onClose}>
      <form className="form" onSubmit={submit}>
        <label>Username<input value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} required
          pattern="[A-Za-z0-9_.\-]{3,32}" title="3 to 32 letters, numbers, dots, dashes or underscores" autoCapitalize="none" /></label>
        <label>Password (8 or more characters)<input type="password" value={form.password} minLength={8} required autoComplete="new-password"
          onChange={(e) => setForm({ ...form, password: e.target.value })} /></label>
        <label className="toggle"><input type="checkbox" checked={form.role === "admin"} onChange={(e) => setForm({ ...form, role: e.target.checked ? "admin" : "user" })} /> Admin (can do everything)</label>
        {FLAGS.map((f) => (
          <label key={f.key} className="toggle">
            <input type="checkbox" checked={form[f.key]} onChange={(e) => setForm({ ...form, [f.key]: e.target.checked })} /> {f.label}
          </label>
        ))}
        <ErrorBox error={error} />
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary">Create</button>
        </div>
      </form>
    </Modal>
  );
}

const RATINGS = ["safe", "suggestive", "erotica", "pornographic"];

/** Admin: turn sources on and off, order them, see their health, change their settings (B5). */
function SourcesAdmin() {
  const qc = useQueryClient();
  const sources = useQuery({ queryKey: ["sources"], queryFn: () => api<SourceInfo[]>("/sources") });
  const [error, setError] = useState<unknown>(null);
  const [checking, setChecking] = useState<number | null>(null);

  async function patch(s: SourceInfo, body: Record<string, unknown>) {
    setError(null);
    try {
      await api(`/sources/${s.id}`, { method: "PATCH", body });
      qc.invalidateQueries({ queryKey: ["sources"] });
    } catch (e) {
      setError(e);
    }
  }
  async function move(index: number, delta: number) {
    const list = [...(sources.data ?? [])];
    const [item] = list.splice(index, 1);
    list.splice(index + delta, 0, item);
    for (const [i, s] of list.entries()) if (s.position !== i) await patch(s, { position: i });
  }
  async function check(s: SourceInfo) {
    setChecking(s.id);
    try {
      await api(`/sources/${s.id}/check`, { method: "POST" });
      qc.invalidateQueries({ queryKey: ["sources"] });
    } finally {
      setChecking(null);
    }
  }

  return (
    <section className="card">
      <h2>Sources</h2>
      <p className="muted small">Where Browse finds manga. Honkura only ships with MangaDex's official API. You are responsible for any source you add.</p>
      <ErrorBox error={error} />
      {sources.isLoading ? <Spinner /> : (
        <ul className="source-admin">
          {sources.data?.map((s, i) => {
            const st = (s.settings ?? {}) as { languages?: string[]; content_ratings?: string[]; data_saver?: boolean };
            return (
              <li key={s.id}>
                <div className="row">
                  <span className={`health-dot ${s.health}`} />
                  <strong>{s.name}</strong>
                  <span className="muted small">{s.health === "ok" ? "Working" : s.health === "degraded" ? "Having trouble" : "Down"}</span>
                  <label className="toggle"><input type="checkbox" checked={s.enabled} onChange={(e) => patch(s, { enabled: e.target.checked })} /> On</label>
                  <button className="icon-btn small" disabled={i === 0} onClick={() => move(i, -1)} aria-label="Move up">↑</button>
                  <button className="icon-btn small" disabled={i === (sources.data?.length ?? 0) - 1} onClick={() => move(i, 1)} aria-label="Move down">↓</button>
                  <button className="btn ghost small" disabled={checking === s.id} onClick={() => check(s)}>{checking === s.id ? "Testing…" : "Test now"}</button>
                </div>
                {s.last_error && s.health !== "ok" && <p className="error-text small">Last error: {s.last_error}</p>}
                {st.languages && (
                  <form className="inline-form" onSubmit={(e) => {
                    e.preventDefault();
                    const v = (new FormData(e.currentTarget).get("languages") as string).split(",").map((x) => x.trim().toLowerCase()).filter(Boolean);
                    patch(s, { settings: { languages: v.length ? v : ["en"] } });
                  }}>
                    <label>Chapter languages <span className="muted small">(codes like en, es-la, fr; comma separated)</span>
                      <input name="languages" defaultValue={st.languages.join(", ")} />
                    </label>
                    <button className="btn small">Save</button>
                  </form>
                )}
                {st.content_ratings && (
                  <div className="row">
                    <span className="small">Content:</span>
                    {RATINGS.map((r) => (
                      <label key={r} className="toggle small">
                        <input type="checkbox" checked={st.content_ratings!.includes(r)} onChange={(e) => {
                          const next = e.target.checked ? [...st.content_ratings!, r] : st.content_ratings!.filter((x) => x !== r);
                          patch(s, { settings: { content_ratings: next.length ? next : ["safe"] } });
                        }} /> {r}
                      </label>
                    ))}
                  </div>
                )}
                {st.data_saver !== undefined && (
                  <label className="toggle small">
                    <input type="checkbox" checked={!!st.data_saver} onChange={(e) => patch(s, { settings: { data_saver: e.target.checked } })} />
                    Data saver (smaller, lower quality images)
                  </label>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

function useServerSettings() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["server-settings"], queryFn: () => api<ServerSettings>("/settings/server") });
  async function save(body: Record<string, unknown>) {
    const r = await api<ServerSettings>("/settings/server", { method: "PATCH", body });
    qc.setQueryData(["server-settings"], r);
    qc.invalidateQueries({ queryKey: ["suwayomi"] });
    return r;
  }
  return { ...q, save };
}

function SuwayomiAdmin() {
  const settings = useServerSettings();
  const status = useQuery({ queryKey: ["suwayomi", "status"], queryFn: () => api<SuwayomiStatus>("/suwayomi/status") });
  const [error, setError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    setSaved(false);
    const f = new FormData(e.currentTarget);
    const body: Record<string, string> = { url: String(f.get("url") ?? ""), username: String(f.get("username") ?? "") };
    const pw = String(f.get("password") ?? "");
    if (pw || !body.username) body.password = pw;  // empty keeps the saved one, unless the login is removed
    try {
      await settings.save({ suwayomi: body });
      setSaved(true);
      (e.target as HTMLFormElement).reset();
    } catch (err) {
      setError(err);
    }
  }

  const sw = settings.data?.suwayomi;
  return (
    <section className="card">
      <h2>Suwayomi (Mihon-style extensions)</h2>
      <p className="muted small">Suwayomi-Server runs Mihon-compatible extensions for Honkura. It runs as its own program
        (the suwayomi container in compose.yaml); people never use its own website.</p>
      {status.data && (
        <p className={status.data.reachable ? "ok" : "error-text"}>
          {status.data.reachable ? `Connected to Suwayomi ${status.data.version}.` : status.data.configured ? `Not connected: ${status.data.error}` : "Not set up yet."}
        </p>
      )}
      {settings.isLoading ? <Spinner /> : sw && (
        <form className="stack" onSubmit={submit} key={`${sw.url}|${sw.username}`}>
          <label>Address <input name="url" type="url" placeholder="http://suwayomi:4567" defaultValue={sw.url} /></label>
          <label>User name <span className="muted small">(only if Suwayomi asks for a login)</span>
            <input name="username" autoComplete="off" defaultValue={sw.username} /></label>
          <label>Password <span className="muted small">{sw.password_set ? "(saved; leave empty to keep it)" : ""}</span>
            <input name="password" type="password" autoComplete="new-password" /></label>
          <div className="row">
            <button className="btn primary small">Save</button>
            {status.data?.reachable && <Link className="btn small" to="/extensions">Manage extensions</Link>}
          </div>
          {saved && <p className="ok small">Saved.</p>}
          <ErrorBox error={error} />
        </form>
      )}
    </section>
  );
}

function ChecksAdmin() {
  const settings = useServerSettings();
  const [error, setError] = useState<unknown>(null);
  const hours = settings.data?.check_interval_hours;
  const options = [0, 1, 3, 6, 12, 24];
  return (
    <section className="card">
      <h2>New chapters</h2>
      <p className="muted small">Series that someone follows are checked for new chapters on a timer, and new chapters are
        downloaded for them.</p>
      {hours !== undefined && (
        <label>Check every{" "}
          <select value={options.includes(hours) ? hours : "custom"} onChange={async (e) => {
            setError(null);
            try { await settings.save({ check_interval_hours: Number(e.target.value) }); } catch (err) { setError(err); }
          }}>
            {!options.includes(hours) && <option value="custom">{hours} hours</option>}
            {options.map((h) => <option key={h} value={h}>{h === 0 ? "Never (off)" : h === 1 ? "hour" : `${h} hours`}</option>)}
          </select>
        </label>
      )}
      <ErrorBox error={error} />
    </section>
  );
}

function TorrentsAdmin() {
  const settings = useServerSettings();
  const [status, setStatus] = useState<TorrentStatus | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);
  const [testing, setTesting] = useState(false);

  async function test() {
    setTesting(true);
    setError(null);
    try { setStatus(await api<TorrentStatus>("/torrents/status")); } catch (e) { setError(e); } finally { setTesting(false); }
  }
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    setSaved(false);
    const f = new FormData(e.currentTarget);
    const text = (k: string) => String(f.get(k) ?? "");
    const prowlarr: Record<string, string> = { url: text("p_url") };
    if (text("p_key")) prowlarr.api_key = text("p_key");  // empty keeps the saved key
    const qbit: Record<string, unknown> = {
      engine: text("q_engine"), url: text("q_url"), username: text("q_user"), save_path: text("save_path"), path_from: text("path_from"), path_to: text("path_to"),
      only_book_files: f.get("only_book_files") === "on", remove_after_import: f.get("remove_after_import") === "on",
    };
    if (text("q_pass")) qbit.password = text("q_pass");
    try {
      await settings.save({ prowlarr, qbittorrent: qbit });
      setSaved(true);
      (e.target as HTMLFormElement).querySelectorAll<HTMLInputElement>("input[type=password]").forEach((i) => (i.value = ""));
      test();
    } catch (err) {
      setError(err);
    }
  }
  const dot = (s: { reachable: boolean; configured: boolean; version: string | null; error: string | null }, name: string) => (
    <p className={s.reachable ? "ok small" : "error-text small"}>
      {s.reachable ? `${name} ${s.version}: connected.` : s.configured ? `${name}: ${s.error}` : `${name}: not set up yet.`}
    </p>
  );

  const p = settings.data?.prowlarr, q = settings.data?.qbittorrent;
  return (
    <section className="card">
      <h2>Torrent downloads</h2>
      <p className="muted small">To download a torrent, open one of your website tabs in Browse, copy a magnet link (or save a
        .torrent file) and paste it into the box there. A download program called Transmission (free, open source, no account) does the actual downloading in the
        background; Honkura then adds the finished book to your library, and anything it can't identify waits in the Import inbox
        on the Downloads page. Turn it on per person with "Use torrents" under Users.</p>
      <details>
        <summary>Connection details (normally nothing to change)</summary>
      {settings.isLoading ? <Spinner /> : p && q && (
        <form className="stack" onSubmit={submit} key={JSON.stringify([p, { ...q }])}>
          <label>Download program
            <select name="q_engine" defaultValue={q.engine}>
              <option value="transmission">Transmission (no account needed)</option>
              <option value="qbittorrent">qBittorrent (needs a login)</option>
            </select></label>
          <label>Its address <input name="q_url" type="url" placeholder="http://transmission:9091" defaultValue={q.url} /></label>
          <label>User name <span className="muted small">(leave empty if it has none)</span> <input name="q_user" autoComplete="off" defaultValue={q.username} /></label>
          <label>Password <span className="muted small">{q.password_set ? "(saved; leave empty to keep it)" : ""}</span>
            <input name="q_pass" type="password" autoComplete="new-password" /></label>
          <p className="muted small">Optional: Prowlarr lets you search for books by name instead of pasting links. Leave empty if you don't use it.</p>
          <label>Prowlarr address <input name="p_url" type="url" placeholder="http://prowlarr:9696" defaultValue={p.url} /></label>
          <label>Prowlarr API key <span className="muted small">{p.api_key_set ? "(saved; leave empty to keep it)" : "(Prowlarr → Settings → General)"}</span>
            <input name="p_key" type="password" autoComplete="new-password" /></label>
          <details>
            <summary>Folders (only if the download program sees them under a different path)</summary>
            <label>Download folder, as the download program sees it <input name="save_path" defaultValue={q.save_path} placeholder="/data/staging" /></label>
            <label>Its path starts with <input name="path_from" defaultValue={q.path_from} placeholder="/data/staging" /></label>
            <label>…which is, for Honkura <input name="path_to" defaultValue={q.path_to} placeholder="/data/staging" /></label>
          </details>
          <label className="toggle"><input type="checkbox" name="only_book_files" defaultChecked={q.only_book_files} /> Download only the book files (skip scans, audio and extras)</label>
          <label className="toggle"><input type="checkbox" name="remove_after_import" defaultChecked={q.remove_after_import} /> Remove the torrent and its files after importing (stops seeding)</label>
          <div className="row">
            <button className="btn primary small">Save</button>
            <button type="button" className="btn small" onClick={test} disabled={testing}>{testing ? "Testing…" : "Test connection"}</button>
          </div>
          {saved && <p className="ok small">Saved.</p>}
          {status && <>{dot(status.prowlarr, "Prowlarr")}{dot(status.qbittorrent, "Download program")}</>}
          <ErrorBox error={error} />
        </form>
      )}
      </details>
    </section>
  );
}

function BackupsAdmin() {
  const qc = useQueryClient();
  const info = useQuery({ queryKey: ["backups"], queryFn: () => api<BackupInfo>("/backups") });
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  async function save(body: Record<string, unknown>) {
    setError(null);
    try { qc.setQueryData(["backups"], await api<BackupInfo>("/backups/settings", { method: "PATCH", body })); } catch (e) { setError(e); }
  }
  async function now() {
    setBusy(true);
    setError(null);
    try { qc.setQueryData(["backups"], await api<BackupInfo>("/backups", { method: "POST" })); } catch (e) { setError(e); } finally { setBusy(false); }
  }
  const b = info.data;
  return (
    <section className="card">
      <h2>Backups (optional)</h2>
      <p className="muted small">Your books and manga files are just files in the data folder, so your RAID array already keeps
        them safe from a failed disk. This only saves a small copy of Honkura's database (accounts, library, reading progress), which
        protects against mistakes and corruption, something RAID can't do. It is tiny and you can turn it off.
        To go back to one: stop Honkura, then run <code>honkura restore &lt;file&gt;</code>.</p>
      <details>
        <summary>Backup settings</summary>
      {info.isLoading ? <Spinner /> : b && (
        <>
          <div className="row">
            <label className="toggle"><input type="checkbox" checked={b.enabled} onChange={(e) => save({ enabled: e.target.checked })} /> Back up automatically</label>
            <label>every{" "}
              <select value={b.every_hours} onChange={(e) => save({ every_hours: Number(e.target.value) })}>
                {[...new Set([6, 12, 24, 48, 168, b.every_hours])].sort((x, y) => x - y).map((h) =>
                  <option key={h} value={h}>{h === 24 ? "day" : h === 168 ? "week" : `${h} hours`}</option>)}
              </select>
            </label>
            <label>keep the last{" "}
              <select value={b.keep} onChange={(e) => save({ keep: Number(e.target.value) })}>
                {[...new Set([3, 7, 14, 30, 60, b.keep])].sort((x, y) => x - y).map((n) => <option key={n} value={n}>{n}</option>)}
              </select>
            </label>
            <button className="btn small primary" onClick={now} disabled={busy}>{busy ? "Working…" : "Back up now"}</button>
          </div>
          {b.last_error && <p className="error-text small">The last backup failed: {b.last_error}</p>}
          {b.items.length === 0 ? <p className="muted small">No backups yet.</p> : (
            <ul className="ext-list">
              {b.items.slice(0, 5).map((i) => (
                <li key={i.name}>
                  <div className="ext-text"><strong>{new Date(i.created_at).toLocaleString()}</strong>
                    <span className="muted small">{formatSize(i.size)}</span></div>
                  <a className="btn small" href={`/api/v1/backups/${encodeURIComponent(i.name)}`} download>Download</a>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      <ErrorBox error={error} />
      </details>
    </section>
  );
}

function ReaderApps() {
  const url = `${window.location.origin}/opds`;
  return (
    <section className="card">
      <h2>Reader apps (OPDS)</h2>
      <p className="muted small">Book apps such as KOReader, Moon+ Reader or Librera can browse and download your books. Add a
        catalogue in the app with this address, and sign in with your Honkura user name and password. Books only.</p>
      <p><code>{url}</code>{" "}<button className="btn small" onClick={() => navigator.clipboard?.writeText(url)}>Copy</button></p>
    </section>
  );
}
