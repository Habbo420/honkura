import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api";
import { Icon } from "./ui";

/** "Add to library" / "In library" toggle for a series or book. */
export default function LibraryButton({ kind, id, inLibrary, queryKey }: {
  kind: "series" | "book";
  id: number;
  inLibrary: boolean;
  queryKey: unknown[];
}) {
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  async function toggle() {
    setBusy(true);
    try {
      if (inLibrary) await api(`/library/${kind === "series" ? "series" : "books"}/${id}`, { method: "DELETE" });
      else await api("/library", { body: kind === "series" ? { series_id: id } : { book_id: id } });
      await qc.invalidateQueries({ queryKey });
      qc.invalidateQueries({ queryKey: ["library"] });
      qc.invalidateQueries({ queryKey: ["facets"] });
    } finally {
      setBusy(false);
    }
  }
  return (
    <button className={`btn ${inLibrary ? "" : "primary"}`} onClick={toggle} disabled={busy}>
      <Icon name={inLibrary ? "check" : "plus"} size={18} /> {inLibrary ? "In library" : "Add to library"}
    </button>
  );
}
