// Offline reading (R6). Loaded by the app's service worker.
// Titles the person saved on this device live in the "honkura-offline-v1" cache. This script answers
// requests for them from that cache when the server can't be reached. When the server answers,
// it wins for small data (so reading positions stay fresh) and the saved copy is refreshed.
const OFFLINE_CACHE = "honkura-offline-v1";
// Big, never-changing files: use the saved copy straight away (saves data and time on a bad connection).
const FILES = /^\/api\/v1\/(books\/\d+\/(file\/[a-z0-9]+|cover)|series\/\d+\/cover|chapters\/\d+\/(pages\/\d+|text))$/;
const SLOW_MS = 5000;

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin || !url.pathname.startsWith("/api/v1/")) return;
  event.respondWith(answer(req, url));
});

async function answer(req, url) {
  const cache = await caches.open(OFFLINE_CACHE);
  const key = url.pathname + url.search;
  const saved = await cache.match(key, { ignoreVary: true });
  const range = req.headers.get("range");
  if (saved && FILES.test(url.pathname)) return slice(saved, range);
  try {
    const res = saved ? await Promise.race([fetch(req), slow()]) : await fetch(req);
    // The login check is kept too, so the app knows who you are when you open it offline.
    if (res.status === 200 && !range && (saved || url.pathname === "/api/v1/auth/me")) cache.put(key, res.clone());
    return res;
  } catch (e) {
    if (saved) return slice(saved, range);
    throw e;
  }
}

function slow() {
  return new Promise((_, reject) => setTimeout(() => reject(new Error("slow")), SLOW_MS));
}

// Cached files come back whole; readers (PDF) ask for parts, so cut the part out.
async function slice(res, header) {
  const m = header && /^bytes=(\d*)-(\d*)$/.exec(header);
  if (!m) return res;
  const blob = await res.blob();
  const size = blob.size;
  const start = m[1] === "" ? Math.max(0, size - Number(m[2])) : Number(m[1]);
  const end = m[1] === "" || m[2] === "" ? size - 1 : Math.min(Number(m[2]), size - 1);
  if (start >= size || start > end) return new Response(null, { status: 416, headers: { "Content-Range": `bytes */${size}` } });
  return new Response(blob.slice(start, end + 1), {
    status: 206,
    headers: {
      "Content-Type": res.headers.get("Content-Type") || "application/octet-stream",
      "Content-Range": `bytes ${start}-${end}/${size}`,
      "Content-Length": String(end - start + 1),
      "Accept-Ranges": "bytes",
    },
  });
}
