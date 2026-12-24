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
}
load();
