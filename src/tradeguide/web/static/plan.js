"use strict";
// The Plan screen: your emergency fund, monthly SIP and trading money cap. The figures stay on this computer.

const FIELDS = ["monthly_expenses", "emergency_fund", "sip_amount", "sip_day", "index_fund_value", "trading_money"];
let view = null;

function meter(id, have, target) {
  const share = target > 0 ? Math.min(100, have / target * 100) : 100;
  $(id + "-fill").style.width = share + "%";
  $(id + "-meter").setAttribute("aria-valuenow", String(Math.round(share)));
  $(id + "-meter").setAttribute("aria-valuemax", "100");
}

function show(v) {
  view = v;
  topbar({ mode: v.mode, sample: v.sample });
  $("start").hidden = Boolean(v.plan);
  $("status").hidden = !v.plan;
  $("fund-points").replaceChildren(...v.fund_points.map((p) => el("li", { text: p })));
  $("privacy").textContent = v.privacy;
  sips(v.sips);
  if (!v.plan) return;
  const p = v.plan;
  for (const name of FIELDS) $("plan-form").elements[name].value = p[name];
  $("saved-at").textContent = p.saved_at ? "Saved " + niceDate(p.saved_at) : "";

  const e = v.emergency;
  $("em-card").className = "fact " + (e.ok ? "good" : "short");
  $("em-value").textContent = `${wholeRupees(e.have)} of ${wholeRupees(e.target)}`;
  meter("em", e.have, e.target);
  $("em-detail").textContent = e.detail;

  const s = v.sip;
  $("sip-value").textContent = p.sip_amount > 0 ? `${wholeRupees(p.sip_amount)} on day ${p.sip_day}` : "None set";
  $("sip-status").textContent = p.sip_amount <= 0 ? "Set an amount once your emergency fund is full."
    : s.due ? `Due now for ${s.month_label}.` : s.this_month ? `Done for ${s.month_label}. Next: ${niceDate(s.next)}.`
    : `Next: ${niceDate(s.next)}.`;
  $("sip-form").hidden = !s.due;
  if (s.due && document.activeElement !== $("sip-amount-now")) $("sip-amount-now").value = p.sip_amount;
  $("sip-streak").textContent = s.streak ? `${s.streak} ${s.streak === 1 ? "month" : "months"} in a row.` : "";

  const t = v.trading;
  $("cap-card").className = "fact " + (t.in_trades <= t.cap ? "good" : "short");
  $("cap-value").textContent = `${wholeRupees(t.in_trades)} of ${wholeRupees(t.cap)}`;
  meter("cap", t.in_trades, t.cap);
  $("cap-detail").textContent = `Money in trades, at most ${v.rules.trading_cap_pct}% of the ${wholeRupees(t.invested)} ` +
    "you have invested (index fund plus trading money).";
}

function sips(items) {
  const total = items.reduce((sum, s) => sum + s.amount, 0);
  $("sip-total").textContent = items.length ? `${wholeRupees(total)} in the last ${items.length} recorded` : "";
  $("sips").replaceChildren(...(items.length ? items.map((s) => {
    const [y, m] = s.month.split("-").map(Number);
    return el("tr", {}, el("td", { text: `${MONTHS[m - 1]} ${y}` }), el("td", { class: "r", text: wholeRupees(s.amount) }),
      el("td", { class: "muted", text: niceDate(s.recorded_at) }));
  }) : [el("tr", {}, el("td", { colspan: 3, class: "empty", text: "No SIP recorded yet." }))]));
}

$("plan-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  const values = Object.fromEntries(FIELDS.map((name) => [name, form.elements[name].value]));
  const [ok, data] = await api("/api/plan", values);
  $("plan-error").hidden = ok;
  if (!ok) {
    $("plan-error").textContent = data.error;
    return;
  }
  toast(data.message);
  show(data.view);
});

$("sip-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const [ok, data] = await api("/api/invested", { month: view.sip.month, amount: $("sip-amount-now").value });
  toast(data.message || data.error, !ok);
  load();
});

async function load() {
  const [ok, v] = await api("/api/plan");
  if (ok) show(v);
}

load();
