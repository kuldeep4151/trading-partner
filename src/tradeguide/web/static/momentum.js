"use strict";
// Momentum page: status, the final test, the paper test, the record and the rules. Never an instruction before it passes.

const STATUS = { info: ["info", "Status"], blocked: ["lock", "No instructions"], ready: ["check", "Passed"] };

function daysBetween(from, to) {
  return Math.round((Date.parse(to) - Date.parse(from)) / 86400000);
}

function status(data) {
  const [iconName, label] = STATUS[data.status.kind] || STATUS.info;
  $("status").className = "card status-card " + data.status.kind;
  $("status-icon").replaceChildren(icon(iconName));
  $("status-label").textContent = label;
  $("headline").textContent = data.status.headline;
  $("status-detail").textContent = data.status.detail;
}

function facts(data, sample) {
  const days = daysBetween(data.today, data.next_rebalance);
  $("next").textContent = niceDate(data.next_rebalance);
  $("next-sub").textContent = (days === 0 ? "Today. " : days === 1 ? "Tomorrow. " : `In ${days} days. `) + data.next_rebalance_note;

  const f = data.final;
  $("final-value").textContent = !f ? (sample ? "—" : "Not run") : f.passed ? "Passed" : "Did not pass";
  $("final-sub").textContent = sample ? "Not part of the sample session." : !f ? "Run once only, on 2023 onward."
    : `On data up to ${niceDate(f.data_through)}. It is not run again.`;

  const p = data.paper;
  const main = p && p.strategies && (p.strategies.D || Object.values(p.strategies)[0]);
  $("paper-value").textContent = sample ? "—" : !p ? "Not started" : main ? `${main.months} of ${data.paper_months_needed}` : "Waiting";
  $("paper-sub").textContent = sample ? "Not part of the sample session." : !p ? "Run python -m tradeguide.paper start."
    : main ? `Monthly returns so far; data up to ${niceDate(p.data_through)}.` : p.headline;
}

function finalTest(f) {
  $("final-card").hidden = !f || f.after_tax == null;
  if ($("final-card").hidden) return;
  $("final-through").textContent = "Data up to " + niceDate(f.data_through);
  const gap = f.after_tax - f.index_after_tax;
  $("final-d").replaceChildren(wholeRupees(f.after_tax),
    el("div", { class: "sub", text: `${wholeRupees(Math.abs(gap))} ${gap < 0 ? "less" : "more"} than the index fund` }));
  $("final-index").textContent = wholeRupees(f.index_after_tax);
  $("final-note").textContent = "What each was worth at the end of the test, after costs and tax. The worst fall decided the "
    + "result: see reports/momentum-final.md.";
}

function paper(data, sample) {
  $("paper-note").textContent = data.paper_note;
  const p = data.paper;
  const running = Boolean(p && p.status === "running");
  $("paper-status").textContent = sample ? "The paper test is not part of the sample session."
    : !p ? "Not started: run python -m tradeguide.paper start."
    : running ? `${p.headline} Started ${niceDate(p.started)}; data up to ${niceDate(p.data_through)}.` : p.headline;
  $("paper-progress").hidden = !running;
  $("paper-table").hidden = !running;
  $("timeline").hidden = sample;
  $("timeline").replaceChildren(...data.paper_timeline.map((step) =>
    el("li", { class: step.state }, el("div", {}, el("b", { text: step.title }), el("span", { text: step.detail })))));
  if (!running) return;

  const strategies = Object.values(p.strategies);
  const months = Math.max(...strategies.map((s) => s.months));
  const share = Math.min(100, months / data.paper_months_needed * 100);
  $("paper-fill").style.width = share + "%";
  $("paper-meter").setAttribute("aria-valuenow", String(months));
  $("paper-meter").setAttribute("aria-valuemax", String(data.paper_months_needed));
  $("paper-count").textContent = `${months} of ${data.paper_months_needed} monthly returns`;
  const cells = (values) => el("tr", {}, values.map((v, i) => el("td", { class: i ? "r" : "", text: String(v) })));
  $("paper").replaceChildren(
    ...strategies.map((s) => cells([s.name, wholeRupees(s.value), s.worst_fall_pct + "%", `${s.months} of ${p.months_needed}`, s.completed_trades])),
    cells(["Nifty 50 index fund", wholeRupees(p.index_value), p.index_worst_fall_pct + "%", "", ""]));
}

function record(data) {
  const r = data.record;
  $("record-note").textContent = r ? data.record_note + " " + r.period : "No record yet: run python -m tradeguide.backtest.momentum.";
  const rows = r ? [
    ["Yearly, after tax", r.yearly_after_tax_pct + "%", r.index_yearly_after_tax_pct + "%"],
    ["Worst fall", r.worst_fall_pct + "%", r.index_worst_fall_pct + "%"],
    ["Average in shares", r.average_in_shares_pct + "%", "100%"],
    ["Completed trades a year", r.completed_trades_a_year, "0"],
  ] : [];
  $("record").replaceChildren(...rows.map((cells) =>
    el("tr", {}, cells.map((v, i) => el("td", { class: i ? "r" : "", text: String(v) })))));
}

async function load() {
  const [ok, data] = await api("/api/momentum");
  if (!ok) return;
  const sample = data.mode === "SAMPLE DATA";
  topbar({ mode: data.mode, sample });
  status(data);
  facts(data, sample);
  finalTest(data.final);
  paper(data, sample);
  record(data);
  list($("rules"), data.rules);
}

load();
