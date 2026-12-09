import { useState, type FormEvent } from "react";
import { ErrorBox, Modal } from "./ui";

export type Field = { key: string; label: string; type?: "text" | "textarea" | "list" | "number"; value: unknown };

/** Metadata edit form (admin). Lists are typed as comma-separated text. */
export default function EditDialog({ title, fields, onSave, onClose }: {
  title: string;
  fields: Field[];
  onSave: (values: Record<string, unknown>) => Promise<unknown>;
  onClose: () => void;
}) {
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(fields.map((f) => [f.key, Array.isArray(f.value) ? f.value.join(", ") : f.value == null ? "" : String(f.value)])),
  );
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    const out: Record<string, unknown> = {};
    for (const f of fields) {
      const raw = values[f.key].trim();
      if (f.type === "list") out[f.key] = raw ? raw.split(",").map((s) => s.trim()).filter(Boolean) : [];
      else if (f.type === "number") out[f.key] = raw === "" ? null : Number(raw);
      else out[f.key] = raw === "" && f.key !== "title" ? null : raw;
    }
    setBusy(true);
    try {
      await onSave(out);
      onClose();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title={title} onClose={onClose}>
      <form onSubmit={submit} className="form">
        {fields.map((f) => (
          <label key={f.key}>
            {f.label}{f.type === "list" && <span className="muted small"> (comma separated)</span>}
            {f.type === "textarea" ? (
              <textarea rows={6} value={values[f.key]} onChange={(e) => setValues({ ...values, [f.key]: e.target.value })} />
            ) : (
              <input type={f.type === "number" ? "number" : "text"} step="any" value={values[f.key]}
                required={f.key === "title"} onChange={(e) => setValues({ ...values, [f.key]: e.target.value })} />
            )}
          </label>
        ))}
        <ErrorBox error={error} />
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" disabled={busy}>Save</button>
        </div>
      </form>
    </Modal>
  );
}
