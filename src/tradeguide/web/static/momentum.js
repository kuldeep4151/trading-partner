// Momentum page: status, rules and development record. Never an instruction before it passes.
async function load() {
  const res = await fetch("/api/momentum");
  const data = await res.json();
  const mode = document.getElementById("mode");
  mode.textContent = data.mode;
  mode.className = "badge " + (data.mode === "LIVE" ? "live" : "sample");
  document.getElementById("headline").textContent = data.status.headline;
  document.getElementById("status-detail").textContent = data.status.detail;
  document.getElementById("status").className = "card " + data.status.kind;
  document.getElementById("next").textContent = data.next_rebalance;
  const rules = document.getElementById("rules");
  rules.replaceChildren(...data.rules.map((r) => Object.assign(document.createElement("li"), { textContent: r })));
  document.getElementById("record-note").textContent = data.record ? data.record_note + " " + data.record.period : "No record yet: run python -m tradeguide.backtest.momentum.";
  const body = document.getElementById("record");
  body.replaceChildren();
  if (data.record) {
    const r = data.record;
    const rows = [
      ["Yearly, after tax", r.yearly_after_tax_pct + "%", r.index_yearly_after_tax_pct + "%"],
      ["Worst fall", r.worst_fall_pct + "%", r.index_worst_fall_pct + "%"],
      ["Average in shares", r.average_in_shares_pct + "%", "100%"],
      ["Completed trades a year", r.completed_trades_a_year, "0"],
    ];
    for (const [label, a, b] of rows) {
      const tr = document.createElement("tr");
      for (const cell of [label, a, b]) tr.appendChild(Object.assign(document.createElement("td"), { textContent: String(cell) }));
      body.appendChild(tr);
    }
  }
  return data;
}

function cell(text) {
  return Object.assign(document.createElement("td"), { textContent: String(text) });
}

function paper(data) {
  document.getElementById("paper-note").textContent = data.paper_note;
  const body = document.getElementById("paper");
  body.replaceChildren();
  const p = data.paper;
  if (!p) {
    document.getElementById("paper-status").textContent = "Not started: run python -m tradeguide.paper start.";
    return;
  }
  document.getElementById("paper-status").textContent =
    p.headline + (p.status === "running" ? ` Started ${p.started}; data up to ${p.data_through}.` : " " + p.detail);
  if (p.status !== "running") return;
  for (const s of Object.values(p.strategies)) {
    const tr = document.createElement("tr");
    [s.name, "₹" + s.value.toLocaleString("en-IN"), s.worst_fall_pct + "%", s.months + " of " + p.months_needed,
      s.completed_trades].forEach((t) => tr.appendChild(cell(t)));
    body.appendChild(tr);
  }
  const tr = document.createElement("tr");
  ["Nifty 50 index fund", "₹" + p.index_value.toLocaleString("en-IN"), p.index_worst_fall_pct + "%", "", ""]
    .forEach((t) => tr.appendChild(cell(t)));
  body.appendChild(tr);
}

load().then(paper);
