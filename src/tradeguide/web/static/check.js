"use strict";
// Check a trade idea against your plan and limits. Every word of the verdict comes from the server.

const RESULT_ICONS = { pass: ["check", "ok"], fail: ["fail", "no"], warn: ["alert", "warn"] };
let checked = null;  // the idea of the last verdict, for "I placed this trade"

function values() {
  const form = $("idea-form");
  const source = form.querySelector("input[name=source]:checked");
  return {
    symbol: form.elements.symbol.value, source: source ? source.value : "", buy_price: form.elements.buy_price.value,
    stop: form.elements.stop.value, quantity: form.elements.quantity.value,
  };
}

function preview() {
  const v = values();
  const buy = Number(v.buy_price), stop = Number(v.stop), qty = Number(v.quantity);
  const money = buy > 0 && qty > 0 ? buy * qty : null;
  $("pv-money").textContent = money == null ? "—" : rupees(money);
  $("pv-loss").textContent = money != null && stop > 0 && stop < buy ? rupees(qty * (buy - stop)) : "—";
}

function limits(g) {
  $("limits").replaceChildren(...limitRows(g));
  $("pause-note").hidden = !g.pause;
  if (g.pause) $("pause-note").replaceChildren(icon("lock"), el("span", {}, el("b", { text: "Trading is paused. " }), g.pause.reason));
}

function shortVerdict(verdict) {
  return verdict.startsWith("Within") ? "Within limits" : verdict.startsWith("Matches") ? "On Today" : verdict;
}

function recent(items) {
  $("recent").replaceChildren(...(items.length ? items.map((c) => el("li", {},
    el("div", { class: "row-top" }, el("b", { text: c.symbol }),
      el("span", { class: "chip " + (c.verdict === "Don't trade" ? "bad" : "warn"), text: shortVerdict(c.verdict) })),
    el("div", { class: "muted", text: `${niceDate(c.at)} · ${c.quantity} at ${rupees(c.buy_price)}` +
      (c.failed ? ` · failed: ${c.failed}` : "") }))) : [el("li", { class: "empty", text: "None yet." })]));
}

function verdict(v) {
  const tone = !v.allowed ? "fail" : v.title.startsWith("Matches") ? "ok" : "warn";
  const [iconName, label] = { fail: ["wait", "Don't trade"], warn: ["alert", "Within your limits"], ok: ["check", "On the Today screen"] }[tone];
  $("verdict").className = "card verdict " + tone;
  $("verdict-icon").replaceChildren(icon(iconName));
  $("verdict-label").textContent = label;
  $("verdict-title").textContent = v.title;
  $("verdict-summary").textContent = v.summary;
  const tiles = [["Money needed", rupees(v.money)], ["Loss at the stop", rupees(v.loss_at_stop)],
    ["Charges, about", rupees(v.charges)], ["Most shares at this stop", v.max_quantity ?? "—"]];
  $("verdict-tiles").replaceChildren(...tiles.map(([label, value]) => el("div", { class: "tile" },
    el("div", { class: "label", text: label }), el("div", { class: "value", text: String(value) }))));
  $("verdict-checks").replaceChildren(...v.checks.map((c) => {
    const [name, cls] = RESULT_ICONS[c.result];
    return el("li", {}, el("span", { class: cls }, icon(name)),
      el("div", {}, el("b", { text: c.name }), el("span", { class: "visually-hidden", text: " " + c.result }),
        el("small", { text: c.detail }), c.result !== "pass" && c.learn ? learnLink(c.learn, "Learn why") : null));
  }));
  $("record").hidden = !v.can_record;
  $("verdict").hidden = false;
  checked = v.idea;
}

$("idea-form").addEventListener("input", preview);

$("idea-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const [ok, data] = await api("/api/check", values());
  $("idea-error").hidden = ok;
  if (!ok) {
    $("idea-error").textContent = data.error;
    return;
  }
  verdict(data);
  $("verdict").scrollIntoView({ behavior: "smooth", block: "start" });
  load();
});

$("record").addEventListener("click", () => {
  const i = checked;
  $("record-title").textContent = `Record your buy of ${i.quantity} ${i.symbol}`;
  $("record-sums").replaceChildren(
    el("dt", { text: "Bought at" }), el("dd", { text: rupees(i.buy_price) }),
    el("dt", { text: "Stop-loss" }), el("dd", { text: rupees(i.stop) }),
    el("dt", { text: "Loss if the stop is hit, before charges" }), el("dd", { text: rupees(i.quantity * (i.buy_price - i.stop)) }));
  $("record-error").hidden = true;
  $("record-dialog").showModal();
});

$("confirm-record").addEventListener("submit", async (event) => {
  event.preventDefault();
  const [ok, data] = await api("/api/placed", checked);
  if (!ok) {
    $("record-error").textContent = data.error;
    $("record-error").hidden = false;
    return;
  }
  $("record-dialog").close();
  $("record").hidden = true;
  toast(data.message);
  load();
});

$("record-cancel").addEventListener("click", () => $("record-dialog").close());
document.querySelector("#record-dialog .close").addEventListener("click", () => $("record-dialog").close());

let sourcesDrawn = false;
async function load() {
  const [ok, c] = await api("/api/check");
  if (!ok) return;
  topbar({ mode: c.mode, sample: c.sample });
  if (!sourcesDrawn) {
    sourcesDrawn = true;
    $("symbols").replaceChildren(...c.symbols.map((s) => el("option", { value: s })));
    $("sources").append(...Object.entries(c.sources).map(([value, label]) =>
      el("label", { class: "choice" }, el("input", { type: "radio", name: "source", value }), el("span", { text: label }))));
  }
  limits(c.guard);
  recent(c.recent);
}

load();
