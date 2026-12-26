"use strict";
// Shared by every screen: requests, money and dates, building elements, icons, the top bar and messages.
// Text always goes into the page as text, never as HTML.

const $ = (id) => document.getElementById(id);
const rupees = (x) => x == null ? "—" : "₹" + Number(x).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const wholeRupees = (x) => x == null ? "—" : "₹" + Math.round(Number(x)).toLocaleString("en-IN");
const signedRupees = (x) => (x < 0 ? "−" : "+") + rupees(Math.abs(x));
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function niceDate(iso) {
  if (!iso) return "—";
  const [y, m, d] = String(iso).slice(0, 10).split("-").map(Number);
  return `${d} ${MONTHS[m - 1]} ${y}`;
}

async function api(path, body) {
  const res = await fetch(path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  return [res.ok, await res.json()];
}

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value == null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat(Infinity).filter((c) => c != null && c !== false));
  return node;
}

function list(target, items, render = (x) => x) {
  target.replaceChildren(...items.map((item) => el("li", { text: render(item) })));
}

const CIRCLE = "M21 12a9 9 0 1 1-18 0a9 9 0 1 1 18 0";
const ICONS = {
  check: [CIRCLE, "M8 12.5l2.5 2.5L16 9.5"],
  fail: [CIRCLE, "M9 9l6 6", "M15 9l-6 6"],
  buy: ["M7 17L17 7", "M9 7h8v8"],
  sell: ["M7 7l10 10", "M17 9v8H9"],
  wait: ["M8.5 3h7L21 8.5v7L15.5 21h-7L3 15.5v-7z", "M12 8v5", "M12 16h.01"],
  alert: ["M10.3 4.2a2 2 0 0 1 3.4 0l7.5 13A2 2 0 0 1 19.5 20h-15a2 2 0 0 1-1.7-2.8z", "M12 10v4", "M12 17h.01"],
  info: [CIRCLE, "M12 11v5", "M12 8h.01"],
  lock: ["M7 11V8a5 5 0 0 1 10 0v3", "M5 11h14v10H5z"],
  calendar: ["M4 6h16v14H4z", "M4 10h16", "M9 3v4", "M15 3v4"],
  flask: ["M9 3h6", "M10 3v6L4.5 18.5A1.6 1.6 0 0 0 6 21h12a1.6 1.6 0 0 0 1.5-2.5L14 9V3"],
  chart: ["M4 19h16", "M6 15l4-4 3 3 5-6"],
  close: ["M6 6l12 12", "M18 6L6 18"],
  chevron: ["M9 6l6 6-6 6"],
  book: ["M4 4h6a3 3 0 0 1 3 3v13a2 2 0 0 0-2-2H4z", "M20 4h-6a3 3 0 0 0-3 3v13a2 2 0 0 1 2-2h7z"],
};

function icon(name) {
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  for (const d of ICONS[name] || ICONS.info) {
    const path = document.createElementNS(NS, "path");
    path.setAttribute("d", d);
    svg.appendChild(path);
  }
  return svg;
}

// Icons named in the page itself: <span data-icon="calendar"></span>
document.querySelectorAll("[data-icon]").forEach((slot) => slot.replaceWith(icon(slot.dataset.icon)));

// The top bar: LIVE or SAMPLE DATA, and the market's state when the page knows it.
function topbar({ mode, sample, market_open: open, lost }) {
  const pill = $("mode");
  pill.className = "pill " + (sample ? "sample" : "live");
  pill.lastChild.textContent = mode;
  const market = $("market");
  if (!market) return;
  market.hidden = open === undefined && !lost;
  market.className = "pill " + (lost ? "lost" : open ? "open" : "");
  market.lastChild.textContent = lost ? "Disconnected" : sample ? "Sample market: always open" : open ? "Market open" : "Market closed";
}

function banner(text) {
  const box = $("sample-banner");
  if (!box) return;
  box.hidden = !text;
  if (text) box.firstElementChild.replaceChildren(icon("flask"), el("span", { text }));
}

let toastTimer = null;
function toast(text, bad = false) {
  if (!text) return;
  const box = $("toast");
  box.textContent = text;
  box.className = "toast show" + (bad ? " bad" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => box.classList.remove("show"), 6000);
}

// Your limits in use, for the "Before you trade" card on Today and the Check a trade screen.
function limitRows(g) {
  const row = (ok, label, value) => el("li", { class: ok ? "" : "over" },
    el("span", { class: ok ? "ok" : "no" }, icon(ok ? "check" : "fail")),
    el("span", { text: label }), el("span", { class: "num", text: value }));
  return [
    row(g.emergency.ok, "Emergency fund", g.emergency.ok ? "Full" : g.plan ? "Short" : "No plan yet"),
    row(true, "Risk per trade", "Up to " + wholeRupees(g.risk_per_trade) + " at the stop"),
    row(g.daily.used < g.daily.limit, "In use today", `${wholeRupees(g.daily.used)} of ${wholeRupees(g.daily.limit)}`),
    row(g.total.used < g.total.limit, "Lost since your last review", `${wholeRupees(g.total.used)} of ${wholeRupees(g.total.limit)}`),
    row(g.streak.count < g.streak.pause_at, "Losing trades in a row", `${g.streak.count} of ${g.streak.pause_at}`),
    row(g.cap.cap != null && g.cap.in_trades <= g.cap.cap, "Money in trades",
      g.cap.cap == null ? "Needs your plan" : `${wholeRupees(g.cap.in_trades)} of ${wholeRupees(g.cap.cap)}`),
  ];
}

// A link to a lesson, from the {slug, title, href} the server sends.
function learnLink(learn, text) {
  return el("a", { class: "learn-link", href: learn.href }, icon("book"), text || learn.title);
}
