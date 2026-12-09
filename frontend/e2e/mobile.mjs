// Phone check: opens every main screen on emulated phones and reports horizontal scrolling and
// touch targets smaller than 44 px. Usage (server running with a few titles in it):
//   HONKURA_URL=http://127.0.0.1:8000 HONKURA_USER=name HONKURA_PASS=password node e2e/mobile.mjs
// Needs:  npm i --no-save playwright && npx playwright install chromium
import { chromium, devices } from "playwright";

const URL = process.env.HONKURA_URL ?? "http://127.0.0.1:8000";
const USER = process.env.HONKURA_USER ?? "boss";
const PASS = process.env.HONKURA_PASS ?? "adminpass1";
const SHOTS = process.env.SHOTS_DIR ?? "";
const PHONES = ["iPhone 13", "Pixel 7", "iPhone SE"];
const MIN = 44;

const problems = [];
const note = (phone, page, msg) => problems.push(`${phone} · ${page}: ${msg}`);

async function audit(p, phone, name) {
  await p.waitForTimeout(500);
  const r = await p.evaluate((MIN) => {
    const vw = window.innerWidth;
    const over = document.documentElement.scrollWidth - vw;
    const small = [];
    for (const el of document.querySelectorAll("button, a[href], input:not([type=hidden]), select, [role=tab], [role=menuitem], summary")) {
      const cs = getComputedStyle(el);
      if (cs.visibility === "hidden" || cs.display === "none" || el.closest("[hidden]")) continue;
      const b = el.getBoundingClientRect();
      if (!b.width || !b.height) continue;
      // Text links inside a sentence are not tap targets of their own.
      if (el.tagName === "A" && cs.display === "inline" && el.closest("p, li > span, .byline, .muted")) continue;
      if (el.type === "checkbox" || el.type === "radio") { if (el.closest("label")) continue; }
      if (b.height < MIN - 0.5 || b.width < MIN - 0.5) {
        const label = (el.getAttribute("aria-label") || el.textContent || el.placeholder || el.tagName).trim().slice(0, 30);
        small.push(`${el.tagName.toLowerCase()} “${label}” ${Math.round(b.width)}×${Math.round(b.height)}`);
      }
    }
    return { over, small: [...new Set(small)].slice(0, 8) };
  }, MIN);
  if (r.over > 1) note(phone, name, `scrolls sideways by ${r.over}px`);
  for (const s of r.small) note(phone, name, `small tap target: ${s}`);
  if (SHOTS) await p.screenshot({ path: `${SHOTS}/${phone.replace(/ /g, "-")}-${name.replace(/\W+/g, "-")}.png` });
}

const browser = await chromium.launch();
for (const phone of PHONES) {
  const ctx = await browser.newContext({ ...devices[phone] });
  const p = await ctx.newPage();
  const errors = [];
  p.on("pageerror", (e) => errors.push(String(e)));
  await p.goto(URL + "/");
  await p.getByLabel("Username").fill(USER);
  await p.getByLabel("Password", { exact: true }).fill(PASS);
  await audit(p, phone, "login");
  await p.getByLabel("Password", { exact: true }).press("Enter");
  await p.getByRole("link", { name: "Library" }).first().waitFor();

  const api = (path) => p.evaluate(async (u) => (await fetch(u)).json(), `/api/v1${path}`);
  const lib = await api("/library?scope=all");
  const series = lib.items.find((i) => i.kind === "series");
  const book = lib.items.find((i) => i.kind === "book");
  const sites = await api("/websites");
  const pages = [["library", "/"], ["browse", "/browse"], ...(sites.length ? [["website", `/browse?source=site-${sites[0].id}`]] : []), ["downloads", "/downloads"], ["torrents", "/torrents"], ["settings", "/settings"], ["extensions", "/extensions"]];
  if (series) pages.push(["series", `/series/${series.id}`]);
  if (book) pages.push(["book", `/books/${book.id}`]);
  for (const [name, path] of pages) {
    await p.goto(URL + path);
    await p.waitForLoadState("networkidle");
    await audit(p, phone, name);
  }

  // Bottom tab bar is reachable on a phone.
  await p.goto(URL + "/");
  const tabs = p.getByRole("navigation", { name: "Main" });
  const box = await tabs.boundingBox();
  const vh = p.viewportSize().height;
  if (!box || box.y + box.height < vh - 2 || box.y < vh / 2) note(phone, "navigation", "tab bar is not at the bottom of the screen");

  // Manga reader: tap zones turn pages.
  if (series) {
    const chapters = await api(`/series/${series.id}/chapters`);
    await p.goto(URL + `/read/chapter/${chapters[0].id}`);
    await p.waitForSelector("img.manga-page, .webtoon img");
    await audit(p, phone, "manga reader");
    const counter = async () => (await p.locator("body").innerText()).match(/(\d+)\s*\/\s*(\d+)/)?.[0] ?? "";
    const before = await counter();
    const vp = p.viewportSize();
    await p.touchscreen.tap(vp.width * 0.1, vp.height / 2);   // one side goes forward, the other back
    await p.waitForTimeout(500);
    let after = await counter();
    if (before === after) { await p.touchscreen.tap(vp.width * 0.9, vp.height / 2); await p.waitForTimeout(500); after = await counter(); }
    if (before && before === after) note(phone, "manga reader", `tapping the sides did not turn the page (still ${before})`);
  }
  if (book) {
    await p.goto(URL + `/books/${book.id}`);
    const read = p.getByRole("link", { name: /Read|Continue/ }).first();
    if (await read.count()) {
      await read.click();
      await p.waitForTimeout(2500);
      await audit(p, phone, "book reader");
    }
  }
  if (errors.length) note(phone, "scripts", `errors: ${errors.join(" | ").slice(0, 200)}`);
  await ctx.close();
}
await browser.close();

if (problems.length) {
  console.log(`${problems.length} problem(s):\n- ${problems.join("\n- ")}`);
  process.exitCode = 1;
} else {
  console.log(`All screens fit and all tap targets are at least ${MIN} px on: ${PHONES.join(", ")}.`);
}
