"use strict";
// The detailed screen: chart, rules checked, past record, upcoming setups and the journal.

const SVG_NS = "http://www.w3.org/2000/svg";
const TOP = 14, BOTTOM = 30;
const PATTERNS = { breakout: "Breakout", hammer: "Hammer at support" };
const STATUS_TONES = { shown: "info", bought: "good", cancelled: "warn" };
let selected = new URLSearchParams(location.search).get("symbol");
let drawn = null;  // the detail last drawn, so an unchanged one is not redrawn
let view = null;  // what the hover readout needs from the last chart
let latest = null;  // the last state, for filtering the watchlist without asking again
let shownDetail = null;  // the detail on screen, to redraw the chart when the window changes size

function svg(tag, attrs, text) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (text) node.textContent = text;
  return node;
}

function row(cells, classes = []) {
  return el("tr", {}, cells.map((cell, i) =>
    el("td", { class: classes[i] }, cell instanceof Node ? cell : String(cell ?? "—"))));
}

function emptyRow(columns, text) {
  return el("tr", {}, el("td", { colspan: columns, class: "empty", text }));
}

function niceTicks(lo, hi, count = 5) {
  const raw = (hi - lo) / count || 1;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const n = raw / magnitude;
  const step = (n < 1.5 ? 1 : n < 3 ? 2 : n < 7 ? 5 : 10) * magnitude;
  const ticks = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-6; v += step) ticks.push(v);
  return { ticks, step };
}

// --- the chart ------------------------------------------------------------------

function levelsOf(d) {
  const lines = [
    ...d.support.map((price) => ({ price, kind: "support", label: "Support" })),
    ...d.resistance.map((price) => ({ price, kind: "resistance", label: "Resistance" })),
  ];
  const sig = d.signal;
  if (sig) {
    lines.push({ price: sig.trigger, kind: "trigger", label: "Trigger" }, { price: sig.stop, kind: "stop", label: "Stop" },
               { price: sig.target, kind: "target", label: "Target" });
  }
  return lines;
}

function legend(lines) {
  const names = { support: "Support", resistance: "Resistance", trigger: "Trigger (entry)", stop: "Stop", target: "Target" };
  const kinds = [...new Set(lines.map((l) => l.kind))];
  $("legend").replaceChildren(...kinds.map((kind) => el("span", {},
    el("i", { class: `key k-${kind}` + (kind === "support" || kind === "resistance" ? " dash" : "") }), names[kind])));
}

// The chart is drawn at its width on screen, so its text stays 11px on a phone as on a desktop.
function chartSize() {
  const W = Math.max(300, Math.round($("chart-box").clientWidth || 900));
  return { W, H: Math.round(Math.min(400, Math.max(260, W * 0.42))), LEFT: W < 560 ? 46 : 60 };
}

// `right` is the margin for the level labels: a first guess, then redrawn to fit the widest label.
function chart(d, right = null) {
  const { W, H, LEFT } = chartSize();
  $("chart").setAttribute("viewBox", `0 0 ${W} ${H}`);
  const candles = d.candles;
  const lines = levelsOf(d);
  const RIGHT = lines.length ? right ?? 140 : 16;
  legend(lines);
  const prices = candles.flatMap((c) => [c.high, c.low]).concat(lines.map((l) => l.price));
  let hi = Math.max(...prices), lo = Math.min(...prices);
  const pad = (hi - lo) * 0.04 || hi * 0.01 || 1;
  hi += pad;
  lo -= pad;
  const plotH = H - TOP - BOTTOM;
  const y = (p) => TOP + (hi - p) / (hi - lo) * plotH;
  const step = (W - LEFT - RIGHT) / Math.max(candles.length, 1);
  const x = (i) => LEFT + i * step + step / 2;
  const { ticks, step: tickStep } = niceTicks(lo, hi);
  const digits = tickStep < 1 ? 2 : 0;
  const price = (v) => v.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  const grid = svg("g", { class: "grid" });
  const axis = svg("g", { class: "axis" });
  for (const v of ticks) {
    grid.append(svg("line", { x1: LEFT, x2: W - RIGHT, y1: y(v), y2: y(v) }));
    axis.append(svg("text", { x: LEFT - 8, y: y(v) + 4, "text-anchor": "end" },
      v.toLocaleString("en-IN", { minimumFractionDigits: digits, maximumFractionDigits: digits })));
  }
  let lastLabel = -Infinity, labelled = 0;
  candles.forEach((c, i) => {
    if (i === 0 || c.date.slice(0, 7) === candles[i - 1].date.slice(0, 7) || x(i) - lastLabel < 56) return;
    lastLabel = x(i);
    const [year, month] = c.date.split("-").map(Number);
    axis.append(svg("text", { x: x(i), y: H - 10, "text-anchor": "middle" },
      month === 1 || labelled++ === 0 ? `${MONTHS[month - 1]} ${year}` : MONTHS[month - 1]));
  });
  const baseline = svg("line", { x1: LEFT, x2: W - RIGHT, y1: H - BOTTOM, y2: H - BOTTOM, class: "baseline" });

  const levels = svg("g", {});
  for (const l of lines) levels.append(svg("line", { x1: LEFT, x2: W - RIGHT, y1: y(l.price), y2: y(l.price), class: "lvl " + l.kind }));
  // Labels in the right margin, top to bottom, pushed apart and joined to their line by a short leader.
  let lastY = -Infinity;
  [...lines].sort((a, b) => y(a.price) - y(b.price)).forEach((l) => {
    const at = Math.min(H - BOTTOM, Math.max(y(l.price), lastY + 14));
    lastY = at;
    levels.append(svg("polyline", { points: `${W - RIGHT},${y(l.price)} ${W - RIGHT + 8},${at} ${W - RIGHT + 18},${at}`, class: "lvl " + l.kind }));
    levels.append(svg("text", { x: W - RIGHT + 22, y: at + 4, class: "lvl-label" }, `${l.label} ${price(l.price)}`));
  });

  const marks = svg("g", {});
  const body = Math.max(1, Math.min(step * 0.7, 9));
  candles.forEach((c, i) => {
    const up = c.close >= c.open;
    marks.append(svg("line", { x1: x(i), x2: x(i), y1: y(c.high), y2: y(c.low), class: up ? "wick-up" : "wick-down" }));
    const top = y(Math.max(c.open, c.close)), bottom = y(Math.min(c.open, c.close));
    marks.append(svg("rect", { x: x(i) - body / 2, y: top, width: body, height: Math.max(1, bottom - top), class: up ? "c-up" : "c-down" }));
  });
  const cross = svg("line", { x1: 0, x2: 0, y1: TOP, y2: H - BOTTOM, class: "crosshair", visibility: "hidden" });
  $("chart").replaceChildren(grid, axis, baseline, levels, marks, cross);
  $("chart").setAttribute("aria-label", `Daily candles for ${d.symbol}, ${niceDate(candles[0]?.date)} to ${niceDate(candles.at(-1)?.date)}`);
  view = { candles, x, step, cross, index: null, W, LEFT };
  $("chart-tip").hidden = true;
  if (lines.length && right === null) {
    const fit = Math.ceil(Math.max(...[...levels.querySelectorAll("text")].map((t) => t.getComputedTextLength())) + 28);
    if (Math.abs(fit - RIGHT) > 4) return chart(d, fit);
  }

  $("candles").replaceChildren(...[...candles].reverse().map((c) =>
    row([niceDate(c.date), rupees(c.open), rupees(c.high), rupees(c.low), rupees(c.close)], ["nowrap", "r", "r", "r", "r"])));
}

function point(i) {
  if (!view || !view.candles.length) return;
  i = Math.max(0, Math.min(view.candles.length - 1, i));
  view.index = i;
  const c = view.candles[i], prev = view.candles[i - 1];
  const cx = view.x(i);
  view.cross.setAttribute("x1", cx);
  view.cross.setAttribute("x2", cx);
  view.cross.setAttribute("visibility", "visible");
  const values = [["Open", c.open], ["High", c.high], ["Low", c.low], ["Close", c.close]];
  const tip = $("chart-tip");
  tip.replaceChildren(el("b", { text: niceDate(c.date) }), el("dl", {},
    values.map(([name, v]) => [el("dt", { text: name }), el("dd", { text: rupees(v) })]),
    prev ? [el("dt", { text: "Change" }), el("dd", { class: c.close >= prev.close ? "pos" : "neg", text: signedRupees(c.close - prev.close) })] : null));
  tip.hidden = false;
  const width = $("chart").getBoundingClientRect().width;
  const px = cx / view.W * width;
  tip.style.left = (px > width / 2 ? px - tip.offsetWidth - 14 : px + 14) + "px";
}

function unpoint() {
  $("chart-tip").hidden = true;
  if (view) view.cross.setAttribute("visibility", "hidden");
}

$("chart").addEventListener("pointermove", (event) => {
  if (!view) return;
  const rect = $("chart").getBoundingClientRect();
  point(Math.floor(((event.clientX - rect.left) / rect.width * view.W - view.LEFT) / view.step));
});
let resizing = null;
window.addEventListener("resize", () => {
  cancelAnimationFrame(resizing);
  resizing = requestAnimationFrame(() => shownDetail && chart(shownDetail));
});
$("chart").addEventListener("pointerleave", unpoint);
$("chart").addEventListener("focus", () => view && point(view.candles.length - 1));
$("chart").addEventListener("blur", unpoint);
$("chart").addEventListener("keydown", (event) => {
  if (!view) return;
  const moves = { ArrowLeft: -1, ArrowRight: 1, Home: -Infinity, End: Infinity };
  if (!(event.key in moves)) return;
  event.preventDefault();
  const move = moves[event.key];
  point(Number.isFinite(move) ? (view.index ?? view.candles.length - 1) + move : move < 0 ? 0 : view.candles.length - 1);
});

// --- the rest of the screen ---------------------------------------------------------

function watchlist(s) {
  const query = $("filter").value.trim().toUpperCase();
  const flagged = new Set(s.upcoming.map((u) => u.symbol));
  const items = s.watching.filter((w) => !query || w.symbol.includes(query));
  if (!items.length) {
    $("watch").replaceChildren(el("p", { class: "empty", text: query ? "No share matches." : "No shares stored yet." }));
    return;
  }
  $("watch").replaceChildren(...items.map((w) => {
    const button = el("button", { type: "button", "aria-pressed": String(w.symbol === selected) },
      el("span", { text: w.symbol }),
      flagged.has(w.symbol) ? el("span", { class: "flag", title: "Has an upcoming setup" }) : null,
      el("span", { class: "price", text: rupees(w.last_close) }));
    button.addEventListener("click", () => select(w.symbol));
    return button;
  }));
}

function select(symbol) {
  selected = symbol;
  history.replaceState(null, "", "/detail?symbol=" + encodeURIComponent(symbol));
  load();
}

function signal(sig, sample) {
  $("signal-box").hidden = !sig;
  $("setup-chip").hidden = !sig;
  if (!sig) return;
  $("setup-chip").textContent = `${sig.pattern} setup`;
  $("pattern").textContent = `${sig.pattern} on ${niceDate(sig.date)}`;
  const chip = $("allowed");
  if (!sig.allowed) [chip.className, chip.textContent] = ["chip warn", "Rule has not passed its final test: not shown as a buy"];
  else if (sample) [chip.className, chip.textContent] = ["chip warn", "Sample signal, for trying the screens"];
  else [chip.className, chip.textContent] = ["chip good", "Rule passed its final test"];
  const tiles = [
    ["Trigger", rupees(sig.trigger), "Buy only above this"],
    ["Highest buy", rupees(sig.max_buy), "Never pay more"],
    ["Stop-loss", rupees(sig.stop), "Sell if it falls here"],
    ["Target", rupees(sig.target), "Sell if it reaches this"],
    ["Shares", sig.quantity, "The most the risk rules allow"],
    ["Planned loss", rupees(sig.planned_loss), "At the stop, before charges"],
  ];
  $("tiles").replaceChildren(...tiles.map(([label, value, sub]) => el("div", { class: "tile" },
    el("div", { class: "label", text: label }), el("div", { class: "value", text: String(value) }), el("div", { class: "sub", text: sub }))));
  $("checks").replaceChildren(...sig.checks.map((c) => el("li", {},
    el("span", { class: c.passed ? "ok" : "no" }, icon(c.passed ? "check" : "fail")),
    el("div", {}, el("b", { text: c.name }), el("span", { class: "visually-hidden", text: c.passed ? " passed" : " failed" }),
      el("small", { text: c.detail })))));
  $("wrong").textContent = sig.disproved_if;
}

function upcoming(s) {
  $("upcoming-note").textContent = s.upcoming_note;
  $("upcoming").replaceChildren(...(s.upcoming.length ? s.upcoming.map((u) => el("li", {},
    el("div", { class: "row-top" }, el("a", { href: "/detail?symbol=" + encodeURIComponent(u.symbol), text: u.symbol }),
      el("span", { class: "chip", text: u.pattern })),
    el("div", { class: "num", text: `Trigger ${rupees(u.trigger)}, highest buy ${rupees(u.max_buy)}` }),
    el("div", { class: "muted", text: u.note }))) : [el("li", { class: "empty", text: "None right now." })]));
}

function records(d) {
  const rec = d.past_record;
  $("record-source").textContent = rec ? `From the backtest report, ${rec.source}.` : "No backtest report yet.";
  $("record").replaceChildren(...(rec ? ["breakout", "hammer"].map((name) =>
    row([PATTERNS[name], rec[name].trades, rec[name].win_rate, rec[name].net, rec[name].worst_fall], ["", "r", "r", "r", "r"]))
    : [emptyRow(5, "Run python -m tradeguide.backtest to make one.")]));

  $("journal").replaceChildren(...(d.journal.length ? d.journal.map((j) => row([
    niceDate(j.signal_date), el("a", { href: "/detail?symbol=" + encodeURIComponent(j.symbol), text: j.symbol }),
    PATTERNS[j.pattern] || j.pattern, rupees(j.trigger), rupees(j.stop),
    el("span", { class: "chip " + (STATUS_TONES[j.status] || ""), text: j.status }), j.note || "",
  ], ["nowrap", "", "", "r", "r", "", "muted"])) : [emptyRow(7, "No signals recorded yet. Every signal shown is kept here, including skipped ones.")]));

  $("trades").replaceChildren(...(d.trades.length ? d.trades.map((t) => row([
    niceDate(t.sold_at), t.symbol, t.quantity, rupees(t.buy_price), rupees(t.sold_price),
    el("span", { class: t.net >= 0 ? "pos" : "neg", text: signedRupees(t.net) }),
  ], ["nowrap", "", "r", "r", "r", "r"])) : [emptyRow(6, "No closed trades yet.")]));
}

async function load() {
  let ok, s;
  try {
    [ok, s] = await api("/api/state");
  } catch (error) {
    topbar({ mode: $("mode").lastChild.textContent, lost: true });
    return;
  }
  if (!ok) return;
  latest = s;
  topbar(s);
  const sampleNote = s.notes.find((n) => n.tone === "sample");
  banner(sampleNote && sampleNote.text);
  $("data-time").textContent = s.data_time;
  if (!selected && s.watching.length) selected = s.watching[0].symbol;
  watchlist(s);
  upcoming(s);
  if (!selected) {
    $("symbol").textContent = "No shares to show";
    return;
  }
  const [found, d] = await api("/api/detail?symbol=" + encodeURIComponent(selected));
  if (!found) {
    toast(d.error, true);
    return;
  }
  const key = JSON.stringify(d);
  if (key === drawn) return;
  drawn = key;
  $("symbol").textContent = d.symbol;
  document.title = `Trading guide: ${d.symbol}`;
  shownDetail = d;
  chart(d);
  signal(d.signal, s.sample);
  records(d);
}

$("filter").addEventListener("input", () => latest && watchlist(latest));
load();
setInterval(load, 15000);
