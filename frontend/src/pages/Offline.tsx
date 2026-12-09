import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { formatSize } from "../api";
import { Cover, Empty } from "../components/ui";
import { offlineSupported, removeSaved, storageUsage, useOnline, useSaved } from "../offline";

/** What is saved on this device. Works with no connection. */
export default function OfflinePage() {
  const saved = useSaved();
  const online = useOnline();
  const [usage, setUsage] = useState<{ used: number; quota: number } | null>(null);
  useEffect(() => { storageUsage().then(setUsage); }, [saved.length]);

  return (
    <div className="page">
      <h1>Saved on this device</h1>
      {!online && <p className="muted">You're offline. These titles still work.</p>}
      {!offlineSupported() && (
        <p className="warn-box">This browser can't keep titles for offline use at this address. Open Honkura over https
          (for example with <code>tailscale serve</code>) and try again.</p>
      )}
      {!saved.length ? (
        <Empty title="Nothing saved yet">Open a book or a series and press “Save offline”, while you are connected.</Empty>
      ) : (
        <ul className="ext-list">
          {saved.map((s) => (
            <li key={`${s.kind}-${s.id}`}>
              <div className="ext-icon" style={{ width: 44, height: 64 }}><Cover url={s.cover} title={s.title} /></div>
              <div className="ext-text">
                <Link to={s.kind === "book" ? `/books/${s.id}` : `/series/${s.id}`}><strong>{s.title}</strong></Link>
                <span className="muted small">
                  {[s.subtitle, s.kind === "series" ? `${s.chapters} chapters` : "Book", formatSize(s.size)].filter(Boolean).join(" · ")}
                </span>
              </div>
              <button className="btn ghost small danger" onClick={() => removeSaved(s)}>Remove</button>
            </li>
          ))}
        </ul>
      )}
      {usage && saved.length > 0 && <p className="muted small">This browser is using {formatSize(usage.used)} of about {formatSize(usage.quota)} for Honkura.</p>}
    </div>
  );
}
