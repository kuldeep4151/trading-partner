"use strict";
// The detailed screen: chart, rules checked, past record, upcoming setups and the journal.

const $ = (id) => document.getElementById(id);
const rupees = (x) => x == null ? "—" : "₹" + Number(x).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const SVG = "http://www.w3.org/2000/svg";
let selected = new URLSearchParams(location.search).get("symbol");

async function get(path) {
  const res = await fetch(path);
  return res.json();
}

function row(cells, classes = []) {
  const tr = document.createElement("tr");
  cells.forEach((text, i) => {
    const td = document.createElement("td");
    td.textContent = text;
    if (classes[i]) td.className = classes[i];
    tr.appendChild(td);
  });
  return tr;
}

function svg(tag, attrs, text) {
  const el = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  if (text) el.textContent = text;
  return el;
}

function chart(detail) {
  const box = $("chart");
  const W = 900, H = 360, left = 10, right = 130, top = 12, bottom = 24;
  const candles = detail.candles;
  const sig = detail.signal;
  const lines = [
    ...detail.support.map((p) => [p, "#1e7a3c", "Support", "6 4"]),
    ...detail.resistance.map((p) => [p, "#b3261e", "Resistance", "6 4"]),
  ];
  if (sig) lines.push([sig.trigger, "#1f5fbf", "Trigger", ""], [sig.stop, "#d0021b", "Stop", ""], [sig.target, "#2e9e4f", "Target", ""]);
  const prices = candles.flatMap((c) => [c.high, c.low]).concat(lines.map((l) => l[0]));
  const hi = Math.max(...prices), lo = Math.min(...prices);
  const y = (p) => top + (hi - p) / (hi - lo || 1) * (H - top - bottom);
  const step = (W - left - right) / Math.max(candles.length, 1);
  const parts = [];
  candles.forEach((c, i) => {
    const x = left + i * step + step / 2;
    const up = c.close >= c.open;
    const colour = up ? "#1e7a3c" : "#b3261e";
    parts.push(svg("line", { x1: x, x2: x, y1: y(c.high), y2: y(c.low), stroke: colour, "stroke-width": 1 }));
    const yTop = y(Math.max(c.open, c.close)), yBot = y(Math.min(c.open, c.close));
    parts.push(svg("rect", { x: x - step * 0.35, y: yTop, width: step * 0.7, height: Math.max(1, yBot - yTop), fill: up ? "none" : colour, stroke: colour }));
  });
  lines.forEach(([price, colour, , dash]) => {
    parts.push(svg("line", { x1: left, x2: W - right, y1: y(price), y2: y(price), stroke: colour, "stroke-width": 1.5, "stroke-dasharray": dash }));
  });
  // Labels sorted top to bottom and pushed apart so close levels stay readable.
  let lastY = -Infinity;
  [...lines].sort((a, b) => y(a[0]) - y(b[0])).forEach(([price, colour, label]) => {
    const at = Math.max(y(price) + 4, lastY + 13);
    lastY = at;
    parts.push(svg("text", { x: W - right + 6, y: at, fill: colour, "font-size": 11 }, `${label} ${Number(price).toFixed(2)}`));
  });
  if (candles.length) {
    parts.push(svg("text", { x: left, y: H - 6, fill: "#6b6b66", "font-size": 11 }, candles[0].date));
    parts.push(svg("text", { x: W - right - 70, y: H - 6, fill: "#6b6b66", "font-size": 11 }, candles[candles.length - 1].date));
  }
  box.replaceChildren(...parts);
}

async function load() {
  const state = await get("/api/state");
  $("mode").textContent = state.mode;
  $("mode").classList.toggle("sample", state.sample);
  $("data-time").textContent = state.data_time;
  if (!selected && state.watching.length) selected = state.watching[0].symbol;
  $("watch").replaceChildren(...state.watching.map((w) => {
    const b = document.createElement("button");
    b.textContent = `${w.symbol}  ${rupees(w.last_close)}`;
    if (w.symbol === selected) b.className = "selected";
    b.addEventListener("click", () => { selected = w.symbol; load(); });
    return b;
  }));
  $("upcoming-note").textContent = state.upcoming_note;
  $("upcoming").replaceChildren(...state.upcoming.map((u) => {
    const li = document.createElement("li");
    li.textContent = `${u.symbol} (${u.pattern}): trigger ${rupees(u.trigger)}, highest buy ${rupees(u.max_buy)}. ${u.note}`;
    return li;
  }));
  if (!selected) { $("symbol").textContent = "No shares to show"; return; }

  const d = await get("/api/detail?symbol=" + encodeURIComponent(selected));
  $("symbol").textContent = d.symbol;
  chart(d);
  const sig = d.signal;
  $("signal-box").hidden = !sig;
  if (sig) {
    $("pattern").textContent = `${sig.pattern} on ${sig.date}` + (sig.allowed ? "" : " (rule has not passed its final test: not shown as a buy)");
    $("signal-line").textContent = `Trigger ${rupees(sig.trigger)} · highest buy ${rupees(sig.max_buy)} · stop ${rupees(sig.stop)} · target ${rupees(sig.target)} · ${sig.quantity} shares · planned loss ${rupees(sig.planned_loss)}`;
    $("checks").replaceChildren(...sig.checks.map((c) => row([c.name, c.passed ? "pass" : "FAIL", c.detail], ["", c.passed ? "pass" : "fail", ""])));
    $("wrong").textContent = sig.disproved_if;
  }
  const rec = d.past_record;
  $("record-source").textContent = rec ? `From the backtest report, ${rec.source}.` : "No backtest report yet.";
  $("record").replaceChildren(...(rec ? ["breakout", "hammer"].map((name) =>
    row([name, rec[name].trades, rec[name].win_rate, rec[name].net, rec[name].worst_fall])) : []));
  $("journal").replaceChildren(...d.journal.map((j) => row([j.signal_date, j.symbol, j.pattern, rupees(j.trigger), rupees(j.stop), j.status, j.note])));
  $("trades").replaceChildren(...d.trades.map((t) => row([t.sold_at, t.symbol, t.quantity, rupees(t.buy_price), rupees(t.sold_price), rupees(t.net)])));
}

load();
setInterval(load, 15000);
