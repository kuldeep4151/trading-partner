"use strict";
// The lessons, as fixed text from the server. A link like /learn#costs opens at that lesson.

function lesson(l) {
  return el("article", { class: "card lesson", id: l.slug },
    el("h2", { text: l.title }),
    el("p", { class: "summary", text: l.summary }),
    l.body.map((p) => el("p", { text: p })),
    el("h3", { text: "In this app" }),
    el("ul", {}, l.in_app.map((item) => el("li", { text: item }))),
    l.sources.length ? [el("h3", { text: "Sources" }), el("ul", {}, l.sources.map((s) =>
      el("li", {}, el("a", { href: s.url, target: "_blank", rel: "noopener noreferrer", text: s.label }))))] : null);
}

function highlight() {
  document.querySelectorAll(".lesson.current").forEach((l) => l.classList.remove("current"));
  const target = location.hash && document.getElementById(location.hash.slice(1));
  if (!target) return;
  target.classList.add("current");
  target.scrollIntoView({ block: "start" });
}

async function load() {
  const [ok, data] = await api("/api/lessons");
  if (!ok) return;
  topbar({ mode: data.mode, sample: data.sample });
  $("lessons").replaceChildren(...data.lessons.map(lesson));
  $("contents").replaceChildren(...data.lessons.map((l) => el("li", {}, el("a", { href: "#" + l.slug, text: l.title }))));
  highlight();
}

window.addEventListener("hashchange", highlight);
load();
