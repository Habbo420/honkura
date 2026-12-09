// Saving titles on this device for reading without the server (R6).
// Files go into the browser's Cache Storage; the service worker (public/offline-sw.js) serves them when
// the server can't be reached. Needs https (or localhost): browsers only allow offline storage there.

import { useSyncExternalStore } from "react";
import { api, type Book, type Chapter, type Series } from "./api";

const CACHE = "honkura-offline-v1";
const KEY = "honkura.offline.v1";

export type Saved = {
  kind: "book" | "series";
  id: number;
  title: string;
  subtitle: string;
  cover: string | null;
  size: number;
  savedAt: string;
  urls: string[];
  chapters?: number;  // series: how many chapters are saved
  chapterIds?: number[];
};

const listeners = new Set<() => void>();
let snapshot: Saved[] | null = null;

function load(): Saved[] {
  if (!snapshot) {
    try { snapshot = JSON.parse(localStorage.getItem(KEY) ?? "[]"); } catch { snapshot = []; }
  }
  return snapshot!;
}
function store(list: Saved[]) {
  snapshot = list;
  localStorage.setItem(KEY, JSON.stringify(list));
  listeners.forEach((l) => l());
}

export function useSaved(): Saved[] {
  return useSyncExternalStore((cb) => { listeners.add(cb); return () => listeners.delete(cb); }, load);
}

export function useOnline(): boolean {
  return useSyncExternalStore(
    (cb) => { window.addEventListener("online", cb); window.addEventListener("offline", cb); return () => { window.removeEventListener("online", cb); window.removeEventListener("offline", cb); }; },
    () => navigator.onLine,
  );
}

/** Offline saving works only where the browser allows it (https or localhost, with a service worker). */
export function offlineSupported(): boolean {
  return typeof window !== "undefined" && window.isSecureContext && "caches" in window && "serviceWorker" in navigator;
}

export const savedItem = (list: Saved[], kind: Saved["kind"], id: number) => list.find((s) => s.kind === kind && s.id === id);

type Progress = (done: number, total: number) => void;

async function keep(cache: Cache, url: string, seen: string[]): Promise<number> {
  const res = await fetch(url, { credentials: "same-origin", cache: "no-store" });
  if (!res.ok) throw new Error(`The server refused ${url} (${res.status}).`);
  const blob = await res.blob();
  await cache.put(url, new Response(blob, { status: 200, headers: { "Content-Type": res.headers.get("Content-Type") ?? "application/octet-stream" } }));
  seen.push(url);
  return blob.size;
}

async function run(urls: string[], cache: Cache, seen: string[], onProgress: Progress, base = 0, total = urls.length): Promise<number> {
  let size = 0, done = base;
  let next = 0;
  async function worker() {
    while (next < urls.length) {
      const u = urls[next++];
      size += await keep(cache, u, seen);
      onProgress(++done, total);
    }
  }
  await Promise.all([worker(), worker(), worker()]);
  return size;
}

export async function saveBook(book: Book, onProgress: Progress): Promise<void> {
  const cache = await caches.open(CACHE);
  const urls = [`/api/v1/books/${book.id}`, `/api/v1/progress/books/${book.id}`, ...(book.cover_url ? [book.cover_url] : []), ...book.files.map((f) => f.url)];
  const seen: string[] = [];
  try {
    const size = await run(urls, cache, seen, onProgress);
    record({ kind: "book", id: book.id, title: book.title, subtitle: book.authors.join(", "), cover: book.cover_url, size, savedAt: new Date().toISOString(), urls: seen });
  } catch (e) {
    await Promise.all(seen.map((u) => cache.delete(u)));
    throw e;
  }
}

export async function saveSeries(series: Series, chapters: Chapter[], onProgress: Progress): Promise<void> {
  const cache = await caches.open(CACHE);
  const seen: string[] = [];
  const base = [`/api/v1/series/${series.id}`, `/api/v1/series/${series.id}/chapters`, `/api/v1/progress/series/${series.id}`,
    ...(series.cover_url ? [series.cover_url] : [])];
  try {
    let size = await run(base, cache, seen, () => undefined);
    // Chapters one at a time: the list of pages comes first, then the page images.
    let done = 0;
    onProgress(0, chapters.length);
    for (const c of chapters) {
      if (series.media === "novel") {  // a novel chapter is one block of text
        size += await run([`/api/v1/chapters/${c.id}`, `/api/v1/chapters/${c.id}/text`], cache, seen, () => undefined);
        onProgress(++done, chapters.length);
        continue;
      }
      const urls = [`/api/v1/chapters/${c.id}`, `/api/v1/chapters/${c.id}/pages`];
      size += await run(urls, cache, seen, () => undefined);
      const pages = await api<{ urls: string[] }>(`/chapters/${c.id}/pages`);
      size += await run(pages.urls, cache, seen, () => undefined);
      onProgress(++done, chapters.length);
    }
    record({
      kind: "series", id: series.id, title: series.title, subtitle: series.author ?? "", cover: series.cover_url, size,
      savedAt: new Date().toISOString(), urls: seen, chapters: chapters.length, chapterIds: chapters.map((c) => c.id),
    });
  } catch (e) {
    await Promise.all(seen.map((u) => cache.delete(u)));
    throw e;
  }
}

function record(item: Saved) {
  store([item, ...load().filter((s) => !(s.kind === item.kind && s.id === item.id))]);
}

export async function removeSaved(item: Saved): Promise<void> {
  const cache = await caches.open(CACHE);
  await Promise.all(item.urls.map((u) => cache.delete(u)));
  store(load().filter((s) => !(s.kind === item.kind && s.id === item.id)));
}

/** Signing out forgets everything saved on this device, so the next person does not see it. */
export async function forgetAll(): Promise<void> {
  localStorage.removeItem(KEY);
  localStorage.removeItem("honkura.pending.v1");
  snapshot = [];
  listeners.forEach((l) => l());
  if (typeof caches !== "undefined") await caches.delete(CACHE).catch(() => undefined);
}

export async function storageUsage(): Promise<{ used: number; quota: number } | null> {
  const e = await navigator.storage?.estimate?.();
  return e ? { used: e.usage ?? 0, quota: e.quota ?? 0 } : null;
}
