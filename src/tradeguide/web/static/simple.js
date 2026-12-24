"use strict";
// The simple view: one instruction at a time. All words and numbers come from the server.

const $ = (id) => document.getElementById(id);
const rupees = (x) => x == null ? "—" : "₹" + Number(x).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
let current = null;
let confirming = false;
let lastKey = null;

async function api(path, body) {
  const res = await fetch(path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  return [res.ok, await res.json()];
}

function list(el, items, render) {
  el.replaceChildren(...items.map((item) => {
    const li = document.createElement("li");
    li.textContent = render(item);
    return li;
  }));
}

function show(state) {
  $("mode").textContent = state.mode;
  $("mode").classList.toggle("sample", state.sample);
  $("data-time").textContent = state.data_time;
  list($("notes"), state.notes, (n) => n);

  const ins = state.instruction;
  const key = ins.kind + ":" + (ins.id || "");
  if (key !== lastKey) { hideConfirm(); lastKey = key; notifyIfNew(ins); }
  current = ins;
  $("card").classList.toggle("wait", ins.kind === "wait");
  $("queue").textContent = state.waiting ? `${state.waiting} more after this one` : "";
  $("title").textContent = ins.title;
  list($("steps"), ins.steps || [], (s) => s);
  list($("why"), ins.why || [], (w) => w);
  $("why-box").hidden = !(ins.why && ins.why.length);
  const main = $("main");
  main.hidden = !ins.button || confirming;
  if (ins.button) main.textContent = ins.button.label;
  $("skip").hidden = !ins.skip || confirming;

  list($("holdings"), state.holdings, (h) =>
    `${h.symbol}: ${h.quantity} bought at ${rupees(h.buy_price)}, stop ${rupees(h.stop)}, target ${rupees(h.target)}, now ${rupees(h.price)}`);
  if (!state.holdings.length) list($("holdings"), ["None"], (x) => x);
  $("upcoming-note").textContent = state.upcoming_note;
  list($("upcoming"), state.upcoming, (u) => `${u.symbol} (${u.pattern}): buy above ${rupees(u.trigger)}, up to ${rupees(u.max_buy)}. ${u.note}`);
  list($("blocked"), state.blocked, (b) => `${b.symbol}: ${b.reason}`);
  list($("watching"), state.watching, (w) => `${w.symbol}: last close ${rupees(w.last_close)} (${w.date})${w.price != null ? ", now " + rupees(w.price) : ""}`);
  $("sample-controls").hidden = !state.sample;
}

function hideConfirm() {
  confirming = false;
  $("confirm-buy").hidden = true;
  $("confirm-sell").hidden = true;
}

function message(text) {
  $("message").textContent = text;
  $("message").hidden = !text;
}

function updateLoss() {
  const c = current && current.confirm;
  if (!c || c.stop == null) return;
  const loss = Number($("buy-qty").value) * (Number($("buy-price").value) - c.stop);
  $("buy-loss").textContent = rupees(Math.max(0, loss));
}

$("main").addEventListener("click", async () => {
  if (!current || !current.button) return;
  const action = current.button.action;
  if (action === "bought") {
    const c = current.confirm;
    $("buy-price").value = c.price;
    $("buy-qty").value = c.quantity;
    $("buy-stop").textContent = rupees(c.stop);
    $("buy-limit").textContent = c.limit;
    updateLoss();
    confirming = true;
    $("confirm-buy").hidden = false;
  } else if (action === "sold") {
    $("sell-price").value = current.confirm.price ?? "";
    confirming = true;
    $("confirm-sell").hidden = false;
  } else if (action === "holdings_ok") {
    const [, data] = await api("/api/holdings_ok", {});
    message(data.message || data.error);
  }
  refresh();
});

$("skip").addEventListener("click", async () => {
  const [, data] = await api("/api/skip", { id: current.id });
  message(data.message || data.error);
  refresh();
});

$("buy-price").addEventListener("input", updateLoss);
$("buy-qty").addEventListener("input", updateLoss);
$("buy-cancel").addEventListener("click", () => { hideConfirm(); refresh(); });
$("sell-cancel").addEventListener("click", () => { hideConfirm(); refresh(); });

$("confirm-buy").addEventListener("submit", async (event) => {
  event.preventDefault();
  const [ok, data] = await api("/api/bought", { id: current.id, price: $("buy-price").value, quantity: $("buy-qty").value });
  message(data.message || data.error);
  if (ok) hideConfirm();
  refresh();
});

$("confirm-sell").addEventListener("submit", async (event) => {
  event.preventDefault();
  const [ok, data] = await api("/api/sold", { id: current.id, price: $("sell-price").value });
  message(data.message || data.error);
  if (ok) hideConfirm();
  refresh();
});

document.querySelectorAll("#sample-controls button").forEach((button) => {
  button.addEventListener("click", async () => {
    const [, data] = await api("/api/sample", { action: button.dataset.action });
    message(data.message || data.error);
    refresh();
  });
});

function notifyIfNew(ins) {
  // TODO(stage 4): sound and desktop alert for stop, target, time limit and new trigger.
}

async function refresh() {
  try {
    const [ok, state] = await api("/api/state");
    if (ok) show(state);
  } catch (error) {
    $("title").textContent = "Wait. Don't trade.";
    list($("steps"), ["The screens lost contact with the app on this computer."], (s) => s);
  }
}

refresh();
setInterval(refresh, 5000);
