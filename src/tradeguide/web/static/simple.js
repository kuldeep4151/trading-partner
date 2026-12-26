"use strict";
// The simple view: one instruction at a time. All words and numbers come from the server;
// this file only lays them out, checks the confirmation forms and sends what you confirm.

const KINDS = {  // icon and label for each kind of instruction
  buy: ["buy", "Buy signal"],
  sell: ["sell", "Sell"],
  wait: ["wait", "Don't trade"],
  holdings: ["alert", "Check first"],
  invest: ["calendar", "Monthly SIP"],
  nothing: ["check", "All clear"],
};
let state = null;
let current = null;  // the instruction on screen
let shown = null;  // what was last drawn, so an unchanged instruction is not redrawn or re-announced
let lastKey = null;
let buying = null;
let selling = null;
let investing = null;
let guardShown = null;

function show(s) {
  state = s;
  topbar(s);
  const sampleNote = s.notes.find((n) => n.tone === "sample");
  banner(sampleNote && sampleNote.text);
  $("data-time").textContent = s.data_time;
  $("notes").replaceChildren(...s.notes.filter((n) => n.tone !== "sample").map((n) =>
    el("div", { class: "notice " + n.tone }, icon(n.tone === "warn" ? "alert" : "info"), el("p", { text: n.text }))));
  instruction(s.instruction, s.waiting);
  guard(s.guard);
  holdings(s.holdings);
  upcoming(s);
  watching(s.watching);
  $("sample-controls").hidden = !s.sample;
}

function instruction(ins, waiting) {
  const key = ins.kind + ":" + (ins.id || "");
  if (key !== lastKey) {
    if (lastKey !== null && closeDialogs()) toast("The instruction changed, so the form was closed.");
    lastKey = key;
    notifyIfNew(ins);
  }
  current = ins;
  const drawn = JSON.stringify([ins, waiting]);
  if (drawn === shown) return;
  shown = drawn;
  const [iconName, label] = KINDS[ins.kind] || KINDS.nothing;
  $("card").className = "card instruction " + ins.kind;
  $("kind-icon").replaceChildren(icon(iconName));
  $("kind-label").textContent = label;
  $("queue").hidden = !waiting;
  $("queue").textContent = `${waiting} more after this one`;
  $("title").textContent = ins.title;
  const steps = ins.steps || [];
  $("steps").className = "steps" + (steps.length < 2 ? " single" : "");
  list($("steps"), steps);
  list($("why"), ins.why || []);
  $("why-box").hidden = !(ins.why && ins.why.length);
  $("main").hidden = !ins.button;
  if (ins.button) $("main").textContent = ins.button.label;
  $("learn").hidden = !ins.learn;
  $("learn").replaceChildren(...(ins.learn ? [learnLink(ins.learn)] : []));
  $("skip").hidden = !ins.skip;
}

function holdings(items) {
  const box = $("holdings");
  if (!items.length) {
    box.replaceChildren(el("p", { class: "empty", text: "None. A buy you record with “I bought it” appears here." }));
    return;
  }
  box.replaceChildren(...items.map((h) => {
    const at = (p) => Math.min(100, Math.max(0, (p - h.stop) / (h.target - h.stop) * 100));
    const bought = el("span", { class: "range-buy", title: "Your buy price" });
    bought.style.left = at(h.buy_price) + "%";
    const track = el("div", { class: "range-track" }, bought);
    let now = null;
    if (h.price != null) {
      const dot = el("span", { class: "range-now", title: "Now" });
      dot.style.left = at(h.price) + "%";
      track.append(dot);
      const change = h.quantity * (h.price - h.buy_price);
      const pct = (h.price / h.buy_price - 1) * 100;
      now = el("span", {}, el("span", { class: "num", text: "Now " + rupees(h.price) + " " }),
        el("span", { class: "change num " + (change >= 0 ? "up" : "down"), text: `${signedRupees(change)} (${pct.toFixed(1)}%)` }));
    }
    return el("div", { class: "holding" },
      el("div", { class: "holding-top" },
        el("div", {}, el("b", { text: h.symbol }), " ",
          el("span", { class: "muted num", text: `${h.quantity} shares at ${rupees(h.buy_price)}` })),
        now || el("span", { class: "muted", text: "No live price yet" })),
      el("div", { class: "range", role: "img",
                  "aria-label": `Stop ${rupees(h.stop)}, target ${rupees(h.target)}` + (h.price != null ? `, now ${rupees(h.price)}` : "") },
        track,
        el("div", { class: "range-labels num" }, el("span", { text: "Stop " + rupees(h.stop) }),
          el("span", { text: "Target " + rupees(h.target) }))),
      el("div", { class: "holding-foot" },
        el("p", { class: "muted", text: "Before charges. The tick on the bar is your buy price." }),
        sellButton(h)));
  }));
}

// "I sold it" on a holding, for a sale before its stop, target or time limit.
function sellButton(h) {
  const button = el("button", { type: "button", class: "small" }, "I sold it");
  button.addEventListener("click", () =>
    openSell({ id: String(h.trade_id), confirm: { symbol: h.symbol, quantity: h.quantity, price: h.price } }));
  return button;
}

function guard(g) {
  const drawn = JSON.stringify(g);
  if (drawn === guardShown) return;
  guardShown = drawn;
  const pause = $("pause");
  pause.hidden = !g.pause;
  if (g.pause) {
    const p = g.pause;
    pause.replaceChildren(icon("lock"), el("div", {},
      el("p", {}, el("b", { text: "Trading is paused. " }), p.reason),
      p.can_review ? reviewButton(p) : el("p", { class: "muted", text: `You can review from ${niceDate(p.review_from)}, the next trading day after your last sale.` }),
      g.learn_pause ? learnLink(g.learn_pause) : null));
  }
  const note = $("emergency-note");
  note.hidden = g.emergency.ok;
  note.replaceChildren(g.emergency.detail + " ", el("a", { href: "/plan", text: g.plan ? "Open your plan" : "Fill in your plan" }));
  $("limits").replaceChildren(...limitRows(g));
}

function reviewButton(p) {
  const button = el("button", { type: "button", class: "small" }, "I've reviewed my losses");
  button.addEventListener("click", () => {
    $("review-note").value = "";
    $("review-error").hidden = true;
    $("review-dialog").dataset.min = p.min_note;
    checkReview();
    $("review-dialog").showModal();
    $("review-note").focus();
  });
  return button;
}

function detailLink(symbol) {
  return el("a", { href: "/detail?symbol=" + encodeURIComponent(symbol), text: symbol });
}

function upcoming(s) {
  $("upcoming-note").textContent = s.upcoming_note;
  const prices = Object.fromEntries(s.watching.map((w) => [w.symbol, w.price]));
  if (!s.upcoming.length && !s.blocked.length) {
    $("upcoming").replaceChildren(el("li", { class: "empty", text: "None right now." }));
  } else {
    $("upcoming").replaceChildren(...s.upcoming.map((u) => el("li", {},
      el("div", { class: "row-top" }, detailLink(u.symbol), el("span", { class: "chip", text: u.pattern })),
      el("div", { class: "num", text: `Buy above ${rupees(u.trigger)}, up to ${rupees(u.max_buy)}` }),
      prices[u.symbol] != null ? el("div", { class: "muted num", text: "Now " + rupees(prices[u.symbol]) }) : null,
      el("div", { class: "muted", text: u.note }))));
  }
  $("blocked").replaceChildren(...s.blocked.map((b) =>
    el("li", {}, icon("lock"), el("span", {}, el("b", { text: b.symbol }), ": " + b.reason))));
}

function watching(items) {
  const dates = [...new Set(items.map((w) => w.date))];
  $("watch-note").textContent = dates.length === 1 ? "Closes of " + niceDate(dates[0]) : `${items.length} shares`;
  if (!items.length) {
    $("watching").replaceChildren(el("tr", {}, el("td", { colspan: 3, class: "empty", text: "No shares stored yet." })));
    return;
  }
  $("watching").replaceChildren(...items.map((w) => el("tr", {},
    el("td", {}, detailLink(w.symbol), dates.length > 1 ? el("div", { class: "muted", text: niceDate(w.date) }) : null),
    el("td", { class: "r", text: rupees(w.last_close) }),
    el("td", { class: "r", text: w.price == null ? "—" : rupees(w.price) }))));
}

// --- the confirmation forms ---------------------------------------------------

function closeDialogs() {
  let closed = false;
  for (const id of ["buy-dialog", "sell-dialog", "invest-dialog"]) {
    if ($(id).open) { $(id).close(); closed = true; }
  }
  buying = selling = investing = null;
  return closed;
}

function mark(input, hint, ok, text) {
  input.setAttribute("aria-invalid", ok ? "false" : "true");
  hint.textContent = text;
  hint.className = ok ? "" : "bad";
}

function checkBuy() {
  const c = buying.confirm;
  const price = Number($("buy-price").value);
  const qty = Number($("buy-qty").value);
  const lowest = c.trigger ?? 0;
  const priceOk = price > lowest && price <= c.price;
  const qtyOk = Number.isInteger(qty) && qty >= 1 && qty <= c.quantity;
  mark($("buy-price"), $("buy-price-hint"), priceOk, `Above ${rupees(lowest)}, up to ${rupees(c.price)}`);
  mark($("buy-qty"), $("buy-qty-hint"), qtyOk, `From 1 to ${c.quantity}, the most the risk rules allow`);
  $("buy-cost").textContent = priceOk && qtyOk ? rupees(price * qty) : "—";
  $("buy-loss").textContent = priceOk && qtyOk ? rupees(Math.max(0, qty * (price - c.stop))) : "—";
  document.querySelector("#confirm-buy [type=submit]").disabled = !(priceOk && qtyOk);
  return priceOk && qtyOk;
}

function openBuy(ins) {
  buying = ins;
  const c = ins.confirm;
  $("buy-title").textContent = `Record your buy of ${c.symbol}`;
  $("buy-price").value = Number(c.price).toFixed(2);
  $("buy-qty").value = c.quantity;
  $("buy-stop").textContent = rupees(c.stop);
  $("buy-limit").textContent = c.limit;
  $("buy-error").hidden = true;
  checkBuy();
  $("buy-dialog").showModal();
  $("buy-price").select();
}

function checkSell() {
  const price = Number($("sell-price").value);
  const ok = price > 0;
  mark($("sell-price"), $("sell-price-hint"), ok, ok ? "" : "Enter the price you sold at");
  const holding = state.holdings.find((h) => String(h.trade_id) === selling.id);
  $("sell-bought").textContent = holding ? rupees(holding.buy_price) : "—";
  if (holding && ok) {
    const result = holding.quantity * (price - holding.buy_price);
    $("sell-result").replaceChildren(el("span", { class: result >= 0 ? "pos" : "neg", text: signedRupees(result) }));
  } else {
    $("sell-result").textContent = "—";
  }
  document.querySelector("#confirm-sell [type=submit]").disabled = !ok;
  return ok;
}

function openSell(ins) {
  selling = ins;
  const c = ins.confirm;
  $("sell-title").textContent = `Record your sale of ${c.quantity} ${c.symbol}`;
  $("sell-price").value = c.price == null ? "" : Number(c.price).toFixed(2);
  $("sell-error").hidden = true;
  checkSell();
  $("sell-dialog").showModal();
  $("sell-price").select();
}

function checkInvest() {
  const amount = Number($("invest-amount").value);
  const ok = amount > 0;
  mark($("invest-amount"), $("invest-hint"), ok, ok ? `Your plan says ${wholeRupees(investing.confirm.amount)}.` : "Enter the amount, above ₹0");
  document.querySelector("#confirm-invest [type=submit]").disabled = !ok;
  return ok;
}

function openInvest(ins) {
  investing = ins;
  $("invest-title").textContent = `Record your SIP for ${ins.confirm.month_label}`;
  $("invest-amount").value = ins.confirm.amount;
  $("invest-error").hidden = true;
  checkInvest();
  $("invest-dialog").showModal();
  $("invest-amount").select();
}

function checkReview() {
  const min = Number($("review-dialog").dataset.min || 0);
  const length = $("review-note").value.trim().length;
  const ok = length >= min;
  mark($("review-note"), $("review-hint"), ok || length === 0, ok ? `${length} characters` : `At least ${min} characters (${length} so far)`);
  document.querySelector("#confirm-review [type=submit]").disabled = !ok;
  return ok;
}

async function submit(path, body, error) {
  const [ok, data] = await api(path, body);
  if (ok) {
    closeDialogs();
    if ($("review-dialog").open) $("review-dialog").close();
    toast(data.message);
  } else {
    $(error).textContent = data.error;
    $(error).hidden = false;
  }
  refresh();
}

$("main").addEventListener("click", async () => {
  if (!current || !current.button) return;
  const action = current.button.action;
  if (action === "bought") openBuy(current);
  else if (action === "sold") openSell(current);
  else if (action === "invested") openInvest(current);
  else if (action === "holdings_ok") {
    const [ok, data] = await api("/api/holdings_ok", {});
    toast(data.message || data.error, !ok);
    refresh();
  }
});

$("skip").addEventListener("click", async () => {
  const [ok, data] = await api("/api/skip", { id: current.id });
  toast(data.message || data.error, !ok);
  refresh();
});

$("buy-price").addEventListener("input", checkBuy);
$("buy-qty").addEventListener("input", checkBuy);
$("sell-price").addEventListener("input", checkSell);
$("invest-amount").addEventListener("input", checkInvest);
$("review-note").addEventListener("input", checkReview);
$("buy-cancel").addEventListener("click", closeDialogs);
$("sell-cancel").addEventListener("click", closeDialogs);
$("invest-cancel").addEventListener("click", closeDialogs);
$("review-cancel").addEventListener("click", () => $("review-dialog").close());
document.querySelectorAll("dialog .close").forEach((b) => b.addEventListener("click", () => { closeDialogs(); $("review-dialog").close(); }));
document.querySelectorAll("dialog").forEach((d) => d.addEventListener("close", () => {
  if (d.id === "buy-dialog") buying = null;
  if (d.id === "sell-dialog") selling = null;
  if (d.id === "invest-dialog") investing = null;
}));

$("confirm-buy").addEventListener("submit", (event) => {
  event.preventDefault();
  if (!buying || !checkBuy()) return;
  submit("/api/bought", { id: buying.id, price: $("buy-price").value, quantity: $("buy-qty").value }, "buy-error");
});

$("confirm-sell").addEventListener("submit", (event) => {
  event.preventDefault();
  if (!selling || !checkSell()) return;
  submit("/api/sold", { id: selling.id, price: $("sell-price").value }, "sell-error");
});

$("confirm-invest").addEventListener("submit", (event) => {
  event.preventDefault();
  if (!investing || !checkInvest()) return;
  submit("/api/invested", { month: investing.confirm.month, amount: $("invest-amount").value }, "invest-error");
});

$("confirm-review").addEventListener("submit", (event) => {
  event.preventDefault();
  if (!checkReview()) return;
  submit("/api/reviewed", { note: $("review-note").value }, "review-error");
});

document.querySelectorAll("#sample-controls button").forEach((button) => {
  button.addEventListener("click", async () => {
    const [ok, data] = await api("/api/sample", { action: button.dataset.action });
    toast(data.message || data.error, !ok);
    refresh();
  });
});

function notifyIfNew(ins) {
  // TODO(stage 4): sound and desktop alert for stop, target, time limit and new trigger.
}

async function refresh() {
  try {
    const [ok, s] = await api("/api/state");
    if (ok) show(s);
  } catch (error) {
    topbar({ mode: $("mode").lastChild.textContent, sample: state && state.sample, lost: true });
    instruction({ kind: "wait", title: "Wait. Don't trade.", steps: ["The screens lost contact with the app on this computer."], why: [] }, 0);
  }
}

refresh();
setInterval(refresh, 5000);
