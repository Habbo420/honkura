// Talks to the Honkura server. Every call goes to /api/v1 with the login cookie.

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
  }
}

type Options = { method?: string; body?: unknown; form?: FormData; signal?: AbortSignal };

export async function api<T = unknown>(path: string, opts: Options = {}): Promise<T> {
  const init: RequestInit = { method: opts.method ?? (opts.body || opts.form ? "POST" : "GET"), signal: opts.signal };
  if (opts.form) init.body = opts.form;
  else if (opts.body !== undefined) {
    init.body = JSON.stringify(opts.body);
    init.headers = { "Content-Type": "application/json" };
  }
  let res: Response;
  try {
    res = await fetch(`/api/v1${path}`, { credentials: "same-origin", ...init });
  } catch {
    // Reading positions and "read" marks made offline are kept and sent when the server is back.
    if (init.method !== "GET" && PENDING_OK.test(path) && typeof init.body === "string") {
      queuePending({ path, method: init.method!, body: init.body });
      return undefined as T;
    }
    throw new ApiError(0, "offline", "Can't reach the Honkura server.");
  }
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    throw new ApiError(res.status, data?.code ?? "error", data?.message ?? `Request failed (${res.status}).`);
  }
  return data as T;
}

// ---------- changes made while offline ----------

const PENDING_KEY = "honkura.pending.v1";
const PENDING_OK = /^\/(progress\/|chapters\/read)/;
type Pending = { path: string; method: string; body: string };

function readPending(): Pending[] {
  try { return JSON.parse(localStorage.getItem(PENDING_KEY) ?? "[]"); } catch { return []; }
}

function queuePending(p: Pending) {
  const list = readPending().filter((x) => !(x.path === p.path && x.method === p.method && p.path.startsWith("/progress/")));
  list.push(p);  // a newer reading position replaces the older one
  localStorage.setItem(PENDING_KEY, JSON.stringify(list.slice(-200)));
}

let flushing = false;
/** Send what was saved while offline. Stops at the first failure and tries again next time. */
export async function flushPending(): Promise<void> {
  if (flushing) return;
  flushing = true;
  try {
    for (const p of readPending()) {
      let res: Response;
      try {
        res = await fetch(`/api/v1${p.path}`, { method: p.method, credentials: "same-origin", body: p.body, headers: { "Content-Type": "application/json" } });
      } catch { return; }
      if (res.status === 401) return;  // not signed in yet: keep it
      localStorage.setItem(PENDING_KEY, JSON.stringify(readPending().filter((x) => !(x.path === p.path && x.body === p.body))));
    }
  } finally { flushing = false; }
}

export function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}

// ---------- shapes ----------

export type User = {
  id: number;
  username: string;
  role: "admin" | "user";
  can_download: boolean;
  can_add_sources: boolean;
  can_torrent: boolean;
  show_manga: boolean;
  show_books: boolean;
  disabled: boolean;
  created_at: string;
};

export type Page<T> = { items: T[]; page: number; page_size: number; total: number };

export type Kind = "series" | "book";

export type LibraryItem = {
  kind: Kind;
  id: number;
  title: string;
  authors: string[];
  cover_url: string | null;
  tags: string[];
  language: string | null;
  status: string | null;
  series_name: string | null;
  series_index: number | null;
  publisher: string | null;
  rating: number | null;
  formats: string[];
  media: string | null;
  chapter_count: number;
  unread_count: number;
  progress_percent: number | null;
  in_library: boolean;
  added_at: string;
  last_read_at: string | null;
};

export type FacetValue = { value: string; count: number };
export type Facets = Record<"authors" | "series" | "tags" | "formats" | "languages" | "publishers" | "ratings", FacetValue[]>;

export type Series = {
  id: number;
  title: string;
  alt_titles: string[];
  author: string | null;
  summary: string | null;
  status: string | null;
  language: string | null;
  tags: string[];
  cover_url: string | null;
  media: string;
  chapter_count: number;
  unread_count: number;
  in_library: boolean;
  follow_new_chapters: boolean;
  sources: { source_id: number; name: string; remote_id: string }[];
};

export type Chapter = {
  downloadable: boolean;
  download_state: "queued" | "running" | "paused" | "failed" | null;
  group: string | null;
  id: number;
  series_id: number;
  number: number;
  title: string | null;
  language: string;
  page_count: number | null;
  size: number | null;
  downloaded: boolean;
  read: boolean;
  last_page: number | null;
};

export type ChapterDetail = Chapter & { media: string; series_title: string; prev_id: number | null; next_id: number | null };

export type Book = {
  id: number;
  title: string;
  authors: string[];
  series_name: string | null;
  series_index: number | null;
  summary: string | null;
  publisher: string | null;
  language: string | null;
  isbn: string | null;
  rating: number | null;
  tags: string[];
  cover_url: string | null;
  files: { format: string; size: number; url: string }[];
  in_library: boolean;
};

export type Folder = { id: number; parent_id: number | null; name: string; position: number; item_count: number };

export type Job = {
  id: number;
  kind: string;
  label: string | null;
  state: "queued" | "running" | "paused" | "done" | "failed" | "cancelled";
  book_id: number | null;
  series_id: number | null;
  progress: number;
  message: string | null;
  error: string | null;
  created_at: string;
  finished_at: string | null;
  source_id: number | null;
  source_name: string | null;
  alternatives: { source_id: number; name: string }[];
};

export type UploadResult = {
  filename: string;
  status: "imported" | "duplicate" | "failed";
  message: string;
  kind: Kind | null;
  series_id: number | null;
  chapter_id: number | null;
  book_id: number | null;
};

export type ProgressEntry = {
  device: string;
  chapter_id: number | null;
  page: number | null;
  cfi: string | null;
  percent: number | null;
  updated_at: string;
};
export type ProgressState = { latest: ProgressEntry | null; devices: ProgressEntry[] };

// ---------- helpers ----------

/** A name for this browser, so progress can be kept per device. */
export function deviceName(): string {
  let name = localStorage.getItem("honkura-device");
  if (!name) {
    const ua = navigator.userAgent;
    const browser = /Firefox/.test(ua) ? "Firefox" : /Edg\//.test(ua) ? "Edge" : /Chrome/.test(ua) ? "Chrome" : /Safari/.test(ua) ? "Safari" : "Browser";
    const os = /Android/.test(ua) ? "Android" : /iPhone|iPad/.test(ua) ? "iOS" : /Windows/.test(ua) ? "Windows" : /Mac/.test(ua) ? "Mac" : /Linux/.test(ua) ? "Linux" : "device";
    name = `${browser} on ${os} ${Math.random().toString(36).slice(2, 6)}`;
    localStorage.setItem("honkura-device", name);
  }
  return name;
}

export function formatNumber(n: number): string {
  return Number.isInteger(n) ? String(n) : String(+n.toFixed(2));
}

export function formatSize(bytes: number | null | undefined): string {
  if (!bytes) return "";
  const units = ["B", "KB", "MB", "GB"];
  let i = 0;
  let v = bytes;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v.toFixed(i ? 1 : 0)} ${units[i]}`;
}

export type SourceInfo = {
  id: number;
  adapter: string;
  name: string;
  enabled: boolean;
  position: number;
  health: "ok" | "degraded" | "down";
  last_error: string | null;
  last_error_at: string | null;
  last_ok_at: string | null;
  settings: Record<string, unknown> | null;
};

export type RemoteSeries = {
  remote_id: string;
  title: string;
  cover_url: string | null;
  author: string | null;
  status: string | null;
  series_id: number | null;
};

export type RemotePage = { items: RemoteSeries[]; page: number; has_next: boolean };

export type RemoteChapter = {
  remote_id: string;
  number: number;
  title: string | null;
  language: string;
  volume: string | null;
  group: string | null;
  page_count: number | null;
  published_at: string | null;
  chapter_id: number | null;
  downloaded: boolean;
};

export type RemoteSeriesDetail = {
  source_id: number;
  remote_id: string;
  title: string;
  alt_titles: string[];
  author: string | null;
  summary: string | null;
  status: string | null;
  tags: string[];
  cover_url: string | null;
  url: string | null;
  series_id: number | null;
  in_library: boolean;
  chapters: RemoteChapter[];
};

export type SourceResults = { source_id: number; name: string; items: RemoteSeries[]; error: string | null };

export type CheckStatus = { interval_hours: number; running: boolean; followed: number };

export type ServerSettings = {
  check_interval_hours: number;
  suwayomi: { url: string; username: string; password_set: boolean };
  prowlarr: { url: string; api_key_set: boolean };
  qbittorrent: {
    engine: string;
    url: string; username: string; password_set: boolean; category: string; save_path: string;
    path_from: string; path_to: string; only_book_files: boolean; remove_after_import: boolean;
  };
};

export type ServiceStatus = { configured: boolean; reachable: boolean; version: string | null; error: string | null };
export type TorrentStatus = { prowlarr: ServiceStatus; qbittorrent: ServiceStatus };
export type Release = {
  token: string; title: string; size: number; seeders: number | null; leechers: number | null;
  indexer: string; published: string | null; categories: string[];
};
export type Candidate = {
  key: string; title: string; subtitle: string | null; authors: string[]; year: number | null; cover_id: number | null;
  isbn: string | null; language: string | null; subjects: string[]; score: number; cover_url: string | null;
};
export type InboxItem = {
  id: number; original_name: string; format: string; size: number; guessed_title: string | null;
  guessed_authors: string[]; reason: string | null; candidates: Candidate[]; created_at: string;
};

export type SuwayomiStatus = { configured: boolean; reachable: boolean; version: string | null; error: string | null };

export type Extension = {
  pkg_name: string;
  name: string;
  lang: string;
  version: string;
  installed: boolean;
  has_update: boolean;
  obsolete: boolean;
  nsfw: boolean;
  icon_url: string | null;
  store: string | null;
};

export type SuwayomiSource = {
  remote_source: string;
  name: string;
  display_name: string;
  lang: string;
  nsfw: boolean;
  extension: string;
  icon_url: string | null;
  source_id: number | null;
};

export type BackupInfo = {
  enabled: boolean; every_hours: number; keep: number; running: boolean; last_error: string | null;
  items: { name: string; size: number; created_at: string }[];
};

export type Website = { id: string; name: string; url: string };

export type NovelPlugin = {
  id: string; name: string; site: string | null; lang: string | null; version: string;
  installed: boolean; installed_version: string | null; update_available: boolean;
  repo_url: string | null; source_id: number | null;
};
