// Runs LNReader-style novel plugins for Honkura.
//
// The Honkura server starts this program and talks to it through standard input and output, one JSON
// message per line. Nothing listens on the network. Plugins are third-party JavaScript: each one runs
// in its own sandbox that only has the helper libraries below (no files, no processes), and it may
// only fetch public internet addresses, never your home network.
import readline from "node:readline";
import vm from "node:vm";
import fs from "node:fs";
import dns from "node:dns/promises";
import net from "node:net";
import crypto from "node:crypto";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const plugins = new Map(); // id -> { instance, meta }

// ---------- safe fetching ----------

function privateAddress(ip) {
  if (net.isIPv4(ip)) {
    const [a, b] = ip.split(".").map(Number);
    return a === 10 || a === 127 || a === 0 || (a === 169 && b === 254) || (a === 172 && b >= 16 && b <= 31) ||
      (a === 192 && b === 168) || (a === 100 && b >= 64 && b <= 127) || a >= 224;
  }
  const v = ip.toLowerCase();
  if (v.startsWith("::ffff:")) return privateAddress(v.slice(7));
  return v === "::1" || v === "::" || v.startsWith("fc") || v.startsWith("fd") || v.startsWith("fe8") || v.startsWith("fe9") || v.startsWith("fea") || v.startsWith("feb");
}

async function assertPublic(url) {
  const u = new URL(url);
  if (u.protocol !== "http:" && u.protocol !== "https:") throw new Error(`Only http and https addresses are allowed (${u.protocol}).`);
  const host = u.hostname.replace(/^\[|\]$/g, "");
  const addrs = net.isIP(host) ? [host] : (await dns.lookup(host, { all: true })).map((a) => a.address);
  if (addrs.some(privateAddress)) throw new Error(`Plugins may not reach private network addresses (${host}).`);
}

const UA = "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36";

function makeInit(init) {
  const defaults = { Connection: "keep-alive", Accept: "*/*", "Accept-Language": "*", "Sec-Fetch-Mode": "cors", "User-Agent": UA };
  init = { ...(init || {}) };
  if (init.headers instanceof Headers) {
    const h = new Headers(init.headers);
    for (const [k, v] of Object.entries(defaults)) if (!h.get(k)) h.set(k, v);
    init.headers = h;
  } else {
    init.headers = { ...defaults, ...(init.headers || {}) };
  }
  return init;
}

async function safeFetch(url, init) {
  init = { ...init };
  for (let hop = 0; hop < 10; hop++) {
    await assertPublic(url);
    const res = await fetch(url, { signal: AbortSignal.timeout(30000), ...init, redirect: "manual" });
    if (res.status >= 300 && res.status < 400 && res.headers.get("location")) {
      url = new URL(res.headers.get("location"), url).toString();
      if (res.status !== 307 && res.status !== 308) { init.method = "GET"; delete init.body; }
      continue;
    }
    return res;
  }
  throw new Error("Too many redirects.");
}

const fetchApi = async (url, init) => safeFetch(url, makeInit(init));
const fetchText = async (url, init, encoding) => {
  try {
    const res = await safeFetch(url, makeInit(init));
    if (!res.ok) return "";
    return new TextDecoder(encoding).decode(await res.arrayBuffer());
  } catch { return ""; }
};
const fetchFile = async (url, init) => {
  try {
    const res = await safeFetch(url, makeInit(init));
    if (!res.ok) return "";
    return Buffer.from(await res.arrayBuffer()).toString("base64");
  } catch { return ""; }
};
const fetchProto = async (protoInit, url, init) => {
  const { parse } = require("protobufjs");
  const root = parse(protoInit.proto).root;
  const Req = root.lookupType(protoInit.requestType);
  if (Req.verify(protoInit.requestData || {})) throw new Error("Invalid Proto");
  const body = Req.encode(protoInit.requestData || {}).finish();
  const framed = new Uint8Array(5 + body.length);
  new DataView(framed.buffer).setUint32(1, body.length);
  framed.set(body, 5);
  const res = await safeFetch(url, { method: "POST", ...makeInit(init), body: framed });
  const payload = new Uint8Array(await res.arrayBuffer());
  const length = new DataView(payload.buffer, payload.byteOffset).getUint32(1);
  return root.lookupType(protoInit.responseType).decode(payload.slice(5, 5 + length));
};
const fetchViaWebview = async () => ({ ok: false, html: "" });

// ---------- helper libraries LNReader plugins expect ----------

const FilterTypes = { TextInput: "Text", Picker: "Picker", CheckboxGroup: "Checkbox", Switch: "Switch", ExcludableCheckboxGroup: "XCheckbox", MultiText: "MultiText" };
const NovelStatus = { Unknown: "Unknown", Ongoing: "Ongoing", Completed: "Completed", Licensed: "Licensed", PublishingFinished: "Publishing Finished", Cancelled: "Cancelled", OnHiatus: "On Hiatus", STUB: "STUB", Inactive: "Inactive" };
const PluginError = {
  Captcha: "Captcha error, please open in webview", Cloudflare: "Cloudflare is blocking requests. Try again later.",
  RateLimited: "Too many requests (429). Please try again later.", NotFound: "Not found (404).", NovelNotFound: "Novel not found (404).",
  ChapterNotFound: "Chapter not found (404).", AuthRequired: "Authentication required. Please log in via WebView.",
  EmptyContent: "No readable content was found.", InvalidResponse: "Invalid response from source.",
  NetworkError: "Could not reach site, please try to open in webview.",
};
const STATUS_TO_CODE = { 401: PluginError.AuthRequired, 403: PluginError.Cloudflare, 404: PluginError.NotFound, 429: PluginError.RateLimited, 503: PluginError.Cloudflare };
const CHALLENGE = ["bot verification", "you are being redirected...", "un instant...", "one moment...", "just a moment...", "redirecting...", "attention required! | cloudflare"];

function createPluginError(code, o = {}) {
  const e = new Error(o.message || code);
  e.name = "PluginError"; e.code = code;
  if (o.status !== undefined) e.status = o.status;
  if (o.url) e.url = o.url;
  return e;
}
function httpError(status, message, url) {
  const code = STATUS_TO_CODE[status] ?? PluginError.NetworkError;
  return createPluginError(code, { status, url, message: message || (code === PluginError.NetworkError && status ? `Could not reach site (${status}), please try to open in webview.` : code) });
}
function checkResponse(res, o = {}) {
  if (res.ok || (o.search && res.status === 404)) return res;
  if (res.status === 404 && o.notFoundCode) throw createPluginError(o.notFoundCode, { status: 404, message: o.message, url: res.url || undefined });
  throw httpError(res.status, o.message, res.url || undefined);
}
const hostBase = (u) => { const m = String(u).match(/^https?:\/\/([^/?#]+)/i); const h = (m ? m[1] : "").toLowerCase().replace(/^www\./, ""); const p = h.split("."); if (p.length > 1) p.pop(); return p.join("."); };
function isChallengeHtml(html, req, res) {
  if (res && /^https?:\/\/(?:play\.google\.com|apps\.apple\.com)(?:[/?#]|$)/i.test(res)) return false;
  if (req && res && hostBase(req) && hostBase(res) && hostBase(req) !== hostBase(res)) return true;
  const m = String(html).match(/<title[^>]*>([^<]*)<\/title>/i);
  const t = m ? m[1].trim().toLowerCase() : "";
  return !!t && (CHALLENGE.includes(t) || /\bcloudflare\b/i.test(t));
}
function assertNoChallenge(html, req, res, message) {
  if (res && /^https?:\/\/(?:play\.google\.com|apps\.apple\.com)(?:[/?#]|$)/i.test(res)) throw createPluginError(PluginError.InvalidResponse, { message: message || "Site redirected to an app store; content is unavailable on the web.", url: res });
  if (isChallengeHtml(html, req, res)) throw createPluginError(PluginError.Captcha, { status: 403, message, url: res || req });
}
const isPluginError = (e) => e instanceof Error && Object.values(PluginError).includes(e.code);

function isUrlAbsolute(url) {
  if (url) {
    if (url.indexOf("//") === 0) return true;
    if (url.indexOf("://") === -1) return false;
    if (url.indexOf(".") === -1) return false;
    if (url.indexOf("/") === -1) return false;
    if (url.indexOf(":") > url.indexOf("/")) return false;
    if (url.indexOf("://") < url.indexOf(".")) return true;
  }
  return false;
}

class Storage {
  constructor() { this.db = {}; }
  set(key, value, expires) { this.db[key] = { created: new Date(), value, expires: expires instanceof Date ? expires.getTime() : expires }; }
  get(key, raw) {
    const item = this.db[key];
    if (item?.expires && Date.now() > item.expires) { this.delete(key); return undefined; }
    return raw ? item : item?.value;
  }
  getAllKeys() { return Object.keys(this.db); }
  delete(key) { delete this.db[key]; }
  clearAll() { this.db = {}; }
}
class WebStore { constructor() { this.db = {}; } get() { return this.db; } }

const aes = {
  gcm(key, nonce, aad) {
    const algo = `aes-${key.length * 8}-gcm`;
    return {
      encrypt(data) {
        const c = crypto.createCipheriv(algo, key, nonce); if (aad) c.setAAD(aad);
        return new Uint8Array(Buffer.concat([c.update(data), c.final(), c.getAuthTag()]));
      },
      decrypt(data) {
        const d = crypto.createDecipheriv(algo, key, nonce); if (aad) d.setAAD(aad);
        d.setAuthTag(data.slice(data.length - 16));
        return new Uint8Array(Buffer.concat([d.update(data.slice(0, data.length - 16)), d.final()]));
      },
    };
  },
};
const utils = { utf8ToBytes: (s) => new TextEncoder().encode(s), bytesToUtf8: (b) => new TextDecoder().decode(b) };

function makeRequire(storage) {
  const libs = {
    cheerio: () => require("cheerio"), htmlparser2: () => require("htmlparser2"), dayjs: () => require("dayjs"), urlencode: () => require("urlencode"),
    "@libs/fetch": () => ({ fetchApi, fetchText, fetchProto, fetchFile, fetchViaWebview }),
    "@libs/filterInputs": () => ({ FilterTypes }), "@libs/novelStatus": () => ({ NovelStatus }),
    "@libs/isAbsoluteUrl": () => ({ isUrlAbsolute }), "@libs/storage": () => ({ storage, localStorage: new WebStore(), sessionStorage: new WebStore() }),
    "@libs/pluginError": () => ({ PluginError, checkResponse, createPluginError, httpError, isChallengeHtml, assertNoChallenge, isPluginError }),
    "@libs/defaultCover": () => ({ defaultCover: "" }), "@libs/aes": () => aes, "@libs/utils": () => utils,
  };
  return (name) => {
    if (!libs[name]) throw new Error(`This plugin needs "${name}", which Honkura does not provide.`);
    return libs[name]();
  };
}

// ---------- plugins ----------

function loadPlugin(id, file) {
  const code = fs.readFileSync(file, "utf8");
  const storage = new Storage();
  const sandbox = vm.createContext({
    console: { log() {}, warn() {}, error() {}, info() {}, debug() {} },
    URL, URLSearchParams, TextDecoder, TextEncoder, Buffer, setTimeout, clearTimeout, setInterval, clearInterval,
    Headers, FormData, AbortController, fetch: fetchApi, structuredClone, atob, btoa, encodeURIComponent, decodeURIComponent,
  }, { codeGeneration: { strings: false, wasm: false } });
  const module = { exports: {} };
  new vm.Script(`(function (exports, require, module) {${code}\n})`, { filename: `plugin-${id}.js` })
    .runInContext(sandbox, { timeout: 5000 })(module.exports, makeRequire(storage), module);
  const instance = module.exports.default ?? module.exports;
  if (!instance || typeof instance.popularNovels !== "function" || typeof instance.parseNovel !== "function" || typeof instance.parseChapter !== "function") {
    throw new Error("This file is not a novel plugin (it has no popularNovels, parseNovel or parseChapter).");
  }
  const meta = {
    id: instance.id, name: instance.name, site: instance.site, version: instance.version,
    imageRequestInit: instance.imageRequestInit ?? null, hasSearch: typeof instance.searchNovels === "function",
    hasParsePage: typeof instance.parsePage === "function",
  };
  plugins.set(id, { instance, meta });
  return meta;
}

function defaultFilters(instance) {
  // Plugins receive each filter as { type, value } (what the LNReader app passes).
  const out = {};
  for (const [k, f] of Object.entries(instance.filters || {})) out[k] = { type: f.type, value: structuredClone(f.value) };
  return out;
}

const get = (id) => {
  const p = plugins.get(id);
  if (!p) throw Object.assign(new Error("Plugin is not loaded."), { code: "not_loaded" });
  return p.instance;
};

const ops = {
  ping: async () => "pong",
  load: async ({ plugin_id, file }) => loadPlugin(plugin_id, file),
  unload: async ({ plugin_id }) => { plugins.delete(plugin_id); return true; },
  popular: async ({ plugin_id, page, latest }) =>
    get(plugin_id).popularNovels(page, { showLatestNovels: !!latest, filters: defaultFilters(get(plugin_id)) }),
  search: async ({ plugin_id, query, page }) => {
    const p = get(plugin_id);
    if (typeof p.searchNovels !== "function") return [];
    return p.searchNovels(query, page);
  },
  novel: async ({ plugin_id, path }) => {
    const p = get(plugin_id);
    const novel = await p.parseNovel(path);
    if (novel.totalPages > 1 && typeof p.parsePage === "function") {
      for (let i = 2; i <= Math.min(novel.totalPages, 300); i++) {
        const more = await p.parsePage(path, String(i));
        novel.chapters.push(...(more.chapters || []));
      }
    }
    return novel;
  },
  chapter: async ({ plugin_id, path }) => String(await get(plugin_id).parseChapter(path)),
};

// ---------- the line protocol ----------

const rl = readline.createInterface({ input: process.stdin });
const send = (m) => process.stdout.write(JSON.stringify(m) + "\n");
let pending = 0, closed = false;
const maybeExit = () => { if (closed && pending === 0) process.exit(0); };
rl.on("line", async (line) => {
  let msg;
  try { msg = JSON.parse(line); } catch { return; }
  pending++;
  try {
    if (!ops[msg.op]) throw new Error(`Unknown request ${msg.op}`);
    // Round-trip through JSON so only plain data leaves the sandbox.
    send({ id: msg.id, ok: true, result: JSON.parse(JSON.stringify((await ops[msg.op](msg)) ?? null)) });
  } catch (e) {
    send({ id: msg.id, ok: false, error: String(e?.message ?? e), code: e?.code ?? null, status: e?.status ?? null });
  }
  pending--;
  maybeExit();
});
rl.on("close", () => { closed = true; maybeExit(); });
process.on("unhandledRejection", () => {});
