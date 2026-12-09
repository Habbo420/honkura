import { useEffect, useState, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { api, type Website } from "../api";
import MagnetBox from "./MagnetBox";
import { ErrorBox, Icon, Modal } from "./ui";

/** A website you read books from, shown inside Honkura, with a box to paste its magnet links into. */
export function WebsiteView({ site, torrents, canEdit }: { site: Website; torrents: boolean; canEdit: boolean }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [error, setError] = useState<unknown>(null);
  const [registered, setRegistered] = useState(false);
  const canRegister = window.isSecureContext && typeof navigator.registerProtocolHandler === "function";

  async function remove() {
    if (!window.confirm(`Remove ${site.name} from the list?`)) return;
    try {
      await api(`/websites/${site.id}`, { method: "DELETE" });
      await qc.invalidateQueries({ queryKey: ["websites"] });
      navigate("/browse", { replace: true });
    } catch (e) { setError(e); }
  }
  function register() {
    try {
      navigator.registerProtocolHandler("magnet", `${window.location.origin}/?magnet=%s`);
      setRegistered(true);
    } catch (e) { setError(e); }
  }

  return (
    <>
      <div className="site-bar">
        <a className="btn small" href={site.url} target="_blank" rel="noreferrer noopener">Open {site.name} in a new tab</a>
        {canRegister && !registered && torrents && (
          <button className="btn small" onClick={register} title="Then clicking a magnet link on any website sends it to Honkura">
            Let Honkura open magnet links
          </button>
        )}
        {canEdit && <button className="btn ghost small danger" onClick={remove}>Remove</button>}
      </div>
      {torrents ? (
        <>
          <MagnetBox />
          <p className="muted small">Find a book on the site, right-click its magnet link, choose “Copy link address”, then paste it above.</p>
        </>
      ) : (
        <p className="muted small">Torrent downloads are not set up for your account, so this site is just a shortcut.</p>
      )}
      <ErrorBox error={error} />
      <iframe className="site-frame" src={site.url} title={site.name} referrerPolicy="no-referrer"
        sandbox="allow-scripts allow-forms allow-same-origin allow-popups allow-popups-to-escape-sandbox" />
      <p className="muted small">If the page stays empty, the site does not allow being shown inside another page. Use “Open in a new tab”
        and paste the magnet link here.</p>
    </>
  );
}

export function AddWebsite({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setBusy(true);
    setError(null);
    try {
      await api<Website>("/websites", { body: { name: String(f.get("name")), url: String(f.get("url")) } });
      await qc.invalidateQueries({ queryKey: ["websites"] });
      onClose();
    } catch (err) { setError(err); } finally { setBusy(false); }
  }
  return (
    <Modal title="Add a website" onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <p className="muted small">A website you read books from. You open it inside Honkura, copy a magnet link from it and paste it
          into the torrent box. Honkura never visits the site itself.</p>
        <label>Name <input name="name" required maxLength={80} placeholder="My book site" autoFocus /></label>
        <label>Address <input name="url" required placeholder="https://example.com" inputMode="url" /></label>
        <ErrorBox error={error} />
        <div className="row"><button className="btn primary" disabled={busy}>Add</button><button type="button" className="btn" onClick={onClose}>Cancel</button></div>
      </form>
    </Modal>
  );
}

/** A magnet link the browser handed to Honkura (see "Let Honkura open magnet links"): ask, then download. */
export function MagnetPrompt() {
  const [params, setParams] = useSearchParams();
  const qc = useQueryClient();
  const magnet = params.get("magnet");
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState(false);
  useEffect(() => { setError(null); setDone(false); }, [magnet]);
  if (!magnet || !magnet.startsWith("magnet:")) return null;
  const close = () => setParams((p) => { const n = new URLSearchParams(p); n.delete("magnet"); return n; }, { replace: true });
  const name = new URLSearchParams(magnet.slice(8)).get("dn") ?? "this torrent";
  return (
    <Modal title="Download this torrent?" onClose={close}>
      <p>{name}</p>
      <ErrorBox error={error} />
      {done ? <p className="ok">Sent. Follow it on the Downloads page.</p> : (
        <div className="row">
          <button className="btn primary" onClick={async () => {
            try { await api("/torrents/magnet", { body: { magnet } }); setDone(true); qc.invalidateQueries({ queryKey: ["jobs"] }); } catch (e) { setError(e); }
          }}><Icon name="download" size={18} /> Download</button>
          <button className="btn" onClick={close}>Cancel</button>
        </div>
      )}
      {done && <button className="btn" onClick={close}>Close</button>}
    </Modal>
  );
}
