import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, deviceName, type Page, type User } from "../api";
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
      <section className="card">
        <h2>About</h2>
        <p className="muted">Honkura · <a href="/api/docs" target="_blank" rel="noreferrer">API documentation</a></p>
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
                  <td><input type="checkbox" aria-label="Admin" checked={u.role === "admin"} onChange={(e) => update(u, { role: e.target.checked ? "admin" : "user" })} /></td>
                  {FLAGS.map((f) => (
                    <td key={f.key}>
                      <input type="checkbox" aria-label={f.label} checked={u.role === "admin" || u[f.key]} disabled={u.role === "admin"}
                        onChange={(e) => update(u, { [f.key]: e.target.checked })} />
                    </td>
                  ))}
                  <td><input type="checkbox" aria-label="Active" checked={!u.disabled} onChange={(e) => update(u, { disabled: !e.target.checked })} /></td>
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
