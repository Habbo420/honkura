import { useState, type FormEvent } from "react";
import { api, deviceName } from "../api";
import { useAuth } from "../auth";
import { ErrorBox } from "../components/ui";

/** First start: create the admin account. Afterwards: log in. */
export default function LoginPage() {
  const { needsSetup, refresh } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [password2, setPassword2] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (needsSetup && password !== password2) {
      setError(new Error("The two passwords are different."));
      return;
    }
    setBusy(true);
    try {
      if (needsSetup) await api("/auth/register", { body: { username, password } });
      else await api("/auth/login", { body: { username, password, device: deviceName() } });
      await refresh();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login">
      <form className="card login-card" onSubmit={submit}>
        <img src="/icon.svg" alt="" width={56} height={56} />
        <h1>{needsSetup ? "Welcome to Honkura" : "Log in to Honkura"}</h1>
        {needsSetup && <p className="muted">Create the admin account. You can add accounts for others afterwards.</p>}
        <label>
          Username
          <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username"
            autoCapitalize="none" required minLength={needsSetup ? 3 : 1} pattern={needsSetup ? "[A-Za-z0-9_.\\-]{3,32}" : undefined}
            title="3 to 32 letters, numbers, dots, dashes or underscores" />
        </label>
        <label>
          Password
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)}
            autoComplete={needsSetup ? "new-password" : "current-password"} required minLength={needsSetup ? 8 : 1} />
        </label>
        {needsSetup && (
          <label>
            Password again
            <input type="password" value={password2} onChange={(e) => setPassword2(e.target.value)} autoComplete="new-password" required />
          </label>
        )}
        <ErrorBox error={error} />
        <button className="btn primary" disabled={busy}>{needsSetup ? "Create admin account" : "Log in"}</button>
      </form>
    </div>
  );
}
