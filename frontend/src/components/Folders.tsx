import { useState, type DragEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Folder } from "../api";
import { Icon } from "./ui";

export const DRAG_TYPE = "application/x-honkura-item";

export function useFolders() {
  return useQuery({ queryKey: ["folders"], queryFn: () => api<Folder[]>("/folders") });
}

export function useAddToFolder() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ folderId, ref }: { folderId: number; ref: { series_id?: number; book_id?: number } }) =>
      api(`/folders/${folderId}/items`, { method: "PUT", body: { add: [ref] } }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["folders"] });
      qc.invalidateQueries({ queryKey: ["library"] });
    },
  });
}

/** Folder tree for the left panel. Items can be dropped onto a folder (desktop). */
export function FolderTree({ selected, onSelect }: { selected: number | null; onSelect: (id: number | null) => void }) {
  const qc = useQueryClient();
  const folders = useFolders();
  const add = useAddToFolder();
  const [open, setOpen] = useState<Set<number>>(new Set());
  const [dropTarget, setDropTarget] = useState<number | null>(null);

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["folders"] });
    qc.invalidateQueries({ queryKey: ["library"] });
  };

  async function create(parentId: number | null) {
    const name = window.prompt(parentId ? "Name of the new subfolder" : "Name of the new folder");
    if (!name?.trim()) return;
    await api("/folders", { body: { name: name.trim(), parent_id: parentId } });
    if (parentId) setOpen((s) => new Set(s).add(parentId));
    refresh();
  }
  async function rename(f: Folder) {
    const name = window.prompt("New name", f.name);
    if (!name?.trim() || name === f.name) return;
    await api(`/folders/${f.id}`, { method: "PATCH", body: { name: name.trim() } });
    refresh();
  }
  async function remove(f: Folder) {
    if (!window.confirm(`Delete the folder "${f.name}" and its subfolders? The books and manga in it stay in your library.`)) return;
    await api(`/folders/${f.id}`, { method: "DELETE" });
    if (selected === f.id) onSelect(null);
    refresh();
  }

  function onDrop(e: DragEvent, folderId: number) {
    e.preventDefault();
    setDropTarget(null);
    const raw = e.dataTransfer.getData(DRAG_TYPE);
    if (raw) add.mutate({ folderId, ref: JSON.parse(raw) });
  }

  const all = folders.data ?? [];
  const children = (parent: number | null) =>
    all.filter((f) => f.parent_id === parent).sort((a, b) => a.position - b.position || a.name.localeCompare(b.name));

  const render = (f: Folder, depth: number) => {
    const kids = children(f.id);
    const isOpen = open.has(f.id);
    return (
      <li key={f.id}>
        <div className={`folder-row ${selected === f.id ? "active" : ""} ${dropTarget === f.id ? "drop" : ""}`}
          style={{ paddingLeft: 4 + depth * 14 }}
          onDragOver={(e) => { if (e.dataTransfer.types.includes(DRAG_TYPE)) { e.preventDefault(); setDropTarget(f.id); } }}
          onDragLeave={() => setDropTarget(null)}
          onDrop={(e) => onDrop(e, f.id)}>
          <button className={`twisty ${kids.length ? "" : "hidden"} ${isOpen ? "open" : ""}`} aria-label={isOpen ? "Collapse" : "Expand"}
            onClick={() => setOpen((s) => { const n = new Set(s); if (n.has(f.id)) n.delete(f.id); else n.add(f.id); return n; })}>
            <Icon name="chevron" size={14} />
          </button>
          <button className="folder-name" onClick={() => onSelect(selected === f.id ? null : f.id)}>
            <Icon name="folder" size={16} /> <span>{f.name}</span> <span className="count">{f.item_count}</span>
          </button>
        </div>
        {selected === f.id && (
          <div className="folder-actions" style={{ paddingLeft: 26 + depth * 14 }}>
            <button onClick={() => create(f.id)}>New subfolder</button>
            <button onClick={() => rename(f)}>Rename</button>
            <button onClick={() => remove(f)}>Delete</button>
          </div>
        )}
        {isOpen && kids.length > 0 && <ul>{kids.map((k) => render(k, depth + 1))}</ul>}
      </li>
    );
  };

  return (
    <section className="panel-section">
      <div className="panel-head">
        <h3>Folders</h3>
        <button className="icon-btn small" onClick={() => create(null)} aria-label="New folder"><Icon name="plus" size={18} /></button>
      </div>
      {all.length === 0 ? (
        <p className="muted small">No folders yet. Create one with +, then drag covers onto it.</p>
      ) : (
        <ul className="folder-tree">{children(null).map((f) => render(f, 0))}</ul>
      )}
    </section>
  );
}

/** A dropdown for adding one item to a folder (used on series and book pages, and on phones). */
export function AddToFolder({ refItem }: { refItem: { series_id?: number; book_id?: number } }) {
  const folders = useFolders();
  const add = useAddToFolder();
  const [done, setDone] = useState<string | null>(null);
  if (!folders.data?.length) return null;
  const byId = new Map(folders.data.map((f) => [f.id, f]));
  const path = (f: Folder): string => (f.parent_id && byId.get(f.parent_id) ? `${path(byId.get(f.parent_id)!)} / ` : "") + f.name;
  const options = folders.data.map((f) => ({ id: f.id, label: path(f) })).sort((a, b) => a.label.localeCompare(b.label));
  return (
    <span className="add-folder">
      <select value="" aria-label="Add to folder" onChange={(e) => {
        const id = Number(e.target.value);
        if (!id) return;
        add.mutate({ folderId: id, ref: refItem }, { onSuccess: () => setDone(byId.get(id)?.name ?? "") });
      }}>
        <option value="">Add to folder…</option>
        {options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
      </select>
      {done && <span className="muted small"> Added to {done}</span>}
    </span>
  );
}
