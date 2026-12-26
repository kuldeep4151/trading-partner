"use strict";
// The monthly review: what you did against what the rules said. Every sentence comes from the server.

const TONE_ICONS = { good: "check", warn: "alert", info: "info" };

function monthName(m) {
  const [y, mo] = m.split("-").map(Number);
  return `${MONTHS[mo - 1]} ${y}`;
}

function signed(value, cls = true) {
  return el("span", { class: cls ? (value >= 0 ? "pos" : "neg") : null, text: signedRupees(value) });
}

function rows(target, items) {
  target.replaceChildren(...items.map(([label, value]) =>
    el("li", { class: "plain" }, el("span", {}), el("span", { text: label }), el("span", { class: "num", text: String(value) }))));
}

function show(r) {
  topbar({ mode: r.mode, sample: r.sample });
  $("month").replaceChildren(...r.months.map((m) => el("option", { value: m, selected: m === r.month }, monthName(m))));
  $("review-title").textContent = r.label;
  $("to-date").textContent = r.to_date ? "This month, so far" : "";
  $("notes").replaceChildren(...r.notes.map((n) =>
    el("div", { class: "notice " + n.tone }, icon(TONE_ICONS[n.tone] || "info"), el("p", { text: n.text }))));

  const s = r.sip, t = r.totals;
  $("f-sip").textContent = s.recorded != null ? wholeRupees(s.recorded) : s.planned ? "Not recorded" : "No plan yet";
  $("f-sip-sub").textContent = s.planned ? `Plan: ${wholeRupees(s.planned)} on day ${s.day}` +
    (s.streak ? `. ${s.streak} ${s.streak === 1 ? "month" : "months"} in a row.` : ".") : "Fill in your plan on the Plan tab.";
  $("f-trades").textContent = String(t.count);
  $("f-trades-sub").textContent = t.count ? `${t.wins} made money, ${t.losses} lost money` : "None closed";
  $("f-net").replaceChildren(t.count ? signed(t.net) : "—");
  $("f-net-sub").textContent = t.count ? `Charges: ${rupees(t.charges)}` : "";
  $("f-index").replaceChildren(t.index_move != null ? signed(t.index_move, false) : "—");
  $("f-index-sub").textContent = !r.index_available
    ? (r.sample ? "The sample session has no index prices." : "No index prices stored yet.")
    : !t.count ? "Shown once trades close."
    : t.index_covered < t.count ? `For ${t.index_covered} of ${t.count} trades; the rest are too recent.`
    : "Buy day to sale day, before fund costs.";

  $("trades").replaceChildren(...(r.trades.length ? r.trades.map((c) => el("tr", {},
    el("td", {}, el("a", { href: "/detail?symbol=" + encodeURIComponent(c.symbol), text: c.symbol })),
    el("td", { class: "muted", text: c.source }), el("td", { class: "nowrap", text: niceDate(c.bought) }),
    el("td", { class: "nowrap", text: niceDate(c.sold) }), el("td", { class: "r", text: String(c.days) }),
    el("td", { text: c.exit }), el("td", { class: "r" }, signed(c.net)), el("td", { class: "r", text: rupees(c.charges) }),
    el("td", { class: "r" }, c.index_move == null ? "—" : signed(c.index_move, false))))
    : [el("tr", {}, el("td", { colspan: 9, class: "empty", text: `No trades closed in ${r.label}.` }))]));

  rows($("signals"), [["Signals bought", r.signals.bought], ["Skipped", r.signals.skipped],
    ["Expired or cancelled", r.signals.expired + r.signals.cancelled], ["Still showing", r.signals.shown]]);
  rows($("exits"), Object.entries(r.exits));
  rows($("checks"), [["Checks made", r.checks.total], ["“Don't trade”", r.checks.dont],
    ["Within your limits", r.checks.within], ["Matched a buy on Today", r.checks.matches]]);
  $("after-dont").replaceChildren(...(r.after_dont.length ? r.after_dont.map((a) =>
    el("li", {}, el("b", { text: a.symbol }), ` · ${niceDate(a.bought)} · ${a.quantity} at ${rupees(a.buy_price)}`))
    : [el("li", { class: "empty", text: "None." })]));
  $("reviews").replaceChildren(...(r.reviews.length ? r.reviews.map((v) =>
    el("li", {}, el("div", { class: "muted", text: niceDate(v.at) }), el("p", { text: v.note })))
    : [el("li", { class: "empty", text: "None this month." })]));
}

async function load(month) {
  const [ok, r] = await api("/api/review" + (month ? "?month=" + encodeURIComponent(month) : ""));
  if (!ok) {
    toast(r.error, true);
    return;
  }
  show(r);
}

$("month").addEventListener("change", () => {
  history.replaceState(null, "", "/review?month=" + $("month").value);
  load($("month").value);
});

load(new URLSearchParams(location.search).get("month"));
