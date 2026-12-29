"use strict";

const $ = (id) => document.getElementById(id);

/** Tworzy element. Tekst zawsze wchodzi jako tekst, więc tytuł filmu nie może wstrzyknąć kodu. */
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (name === "onclick") node.addEventListener("click", value);
    else if (name in node) node[name] = value;
    else node.setAttribute(name, value);
  }
  node.append(...children.filter((c) => c !== null && c !== undefined && c !== ""));
  return node;
}

async function api(path, body) {
  const options = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error("Program nie odpowiada. Sprawdź, czy jest włączony.");
  }
  const answer = await response.json();
  if (!response.ok) throw new Error(answer.error);
  return answer;
}

const clock = (seconds) => {
  const s = Math.round(seconds), h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60;
  return (h ? `${h}:${String(m).padStart(2, "0")}` : m) + ":" + String(s % 60).padStart(2, "0");
};
const hour = (at) => new Date(at * 1000).toLocaleTimeString("pl-PL", { hour: "2-digit", minute: "2-digit" });
const percent = (done) => `${Math.round(done * 100)}%`;

/* --- zakładki --- */

function openPage(name) {
  for (const button of document.querySelectorAll("nav button")) {
    const chosen = button.dataset.page === name;
    chosen ? button.setAttribute("aria-current", "page") : button.removeAttribute("aria-current");
    $(button.dataset.page).hidden = !chosen;
  }
  if (location.hash.slice(1) !== name) history.replaceState(null, "", `#${name}`);
  if (name === "settings") loadSettings();
}
document.querySelectorAll("nav button").forEach((b) => b.addEventListener("click", () => openPage(b.dataset.page)));

/* --- Shorts --- */

const OPENINGS = {
  natural: "zaczyna się od twarzy Pateca",
  shifted: "początek przesunięty na twarz Pateca",
  cold_open: "dodane ujęcie twarzy na start",
};
const TAGS = {
  queued: ["", "W kolejce"], rendering: ["busy", "Renderuje się"], waiting_folder: ["wait", "Czeka na folder"],
  done: ["good", "Gotowe"], error: ["bad", "Błąd"],
};

function filmLine(film) {
  const reels = film.shorts.filter((s) => s.status !== "rejected");
  const count = (status) => reels.filter((s) => s.status === status).length;
  switch (film.status) {
    case "queued": return "W kolejce";
    case "downloading": return `Pobieranie, ${percent(film.progress)}`;
    case "analyzing": return `Gemini ogląda film, ${percent(film.progress)}`;
    case "faces": return `Szukanie twarzy Pateca na początek, ${percent(film.progress)}`;
    case "rendering": return `Render ${Math.min(reels.length, reels.length - count("queued"))} z ${reels.length}`;
    case "waiting": return film.message + (film.retry_at > Date.now() / 1000 + 30 ? ` Następna próba o ${hour(film.retry_at)}.` : "");
    case "error": return film.message;
    default: return film.message || [`Gotowe rolki: ${count("done")} z ${reels.length}`, count("error") && `błędy: ${count("error")}`].filter(Boolean).join(", ");
  }
}

function filmProgress(film) {
  if (["downloading", "analyzing", "faces"].includes(film.status)) return film.progress;
  if (film.status !== "rendering") return null;
  const reels = film.shorts.filter((s) => s.status !== "rejected");
  return reels.reduce((sum, s) => sum + (s.status === "rendering" ? s.progress : s.status === "queued" ? 0 : 1), 0) / reels.length;
}

function reelRow(reel, film) {
  const [kind, label] = TAGS[reel.status];
  const problem = reel.status === "error" ? reel.message : "";
  const facts = [clock(reel.length), OPENINGS[reel.opening], `od ${clock(reel.start_s)} w filmie`].filter(Boolean).join(", ");
  return el("div", { className: "row reel" },
    el("div", { className: "grow" }, el("b", {}, reel.title), el("span", { className: "quiet" }, facts),
      problem && el("div", { className: "note bad" }, problem)),
    el("span", { className: `tag ${kind}` }, reel.status === "rendering" ? `${label}, ${percent(reel.progress)}` : label),
    reel.has_file ? el("button", { onclick: (e) => act(e.target, `/api/shorts/${reel.id}/reveal`) }, "Pokaż w folderze") : null,
    reel.status === "rendering" ? null : el("button", { onclick: () => rename(reel) }, "Zmień tytuł"));
}

const openRejected = new Set();

function filmBlock(film) {
  const rejected = film.shorts.filter((s) => s.status === "rejected");
  const done = filmProgress(film);
  const canRetry = film.status === "error" || film.status === "waiting" || (film.status === "done" && (!film.shorts.length || film.shorts.some((s) => ["error", "rejected"].includes(s.status))));
  const block = el("article", { className: "film" },
    el("header", {},
      el("div", { className: "grow" },
        el("h2", {}, film.title || film.url),
        el("span", { className: film.status === "error" ? "quiet bad" : "quiet" }, filmLine(film)),
        done === null ? null : el("progress", { max: 1, value: done, "aria-label": filmLine(film) })),
      canRetry ? el("button", { onclick: (e) => act(e.target, `/api/films/${film.id}/retry`) }, "Spróbuj ponownie") : null,
      el("button", { className: "plain", onclick: () => remove(film), "aria-label": `Usuń film ${film.title || film.url}` }, "Usuń")),
    ...film.shorts.filter((s) => s.status !== "rejected").map((s) => reelRow(s, film)));
  if (rejected.length) {
    const box = el("details", { open: openRejected.has(film.id) }, el("summary", {}, `Odrzucone: ${rejected.length}`),
      ...rejected.map((s) => el("div", { className: "row" }, el("div", { className: "grow" }, el("span", {}, s.title),
        el("div", { className: "quiet" }, `Od ${clock(s.start_s)} w filmie. ${s.message}`)))));
    box.addEventListener("toggle", () => (box.open ? openRejected.add(film.id) : openRejected.delete(film.id)));
    block.append(box);
  }
  return block;
}

let shown = "";

function show(state) {
  $("disk").textContent = state.disk_ready ? `Dysk ${state.disk} podłączony` : "";
  $("version").textContent = `Short Manager ${state.version}`;
  const fresh = JSON.stringify([state.problems, state.films]);
  if (fresh === shown) return;
  shown = fresh;
  $("problems").replaceChildren(...state.problems.map((p) => el("div", { className: "problem" }, el("span", {}, p.text),
    p.settings ? el("button", { onclick: () => openPage("settings") }, "Ustawienia") : null)));
  // Przebudowa listy nie może zabrać klawiatury komuś, kto stoi na przycisku.
  const buttons = () => [...$("films").querySelectorAll("button, summary")];
  const focused = buttons().indexOf(document.activeElement);
  $("films").replaceChildren(...(state.films.length ? [...state.films].reverse().map(filmBlock)
    : [el("p", { className: "empty" }, "Wklej link, a gotowe rolki trafią do Twojego folderu.")]));
  if (focused >= 0) buttons()[focused]?.focus();
}

async function refresh() {
  try {
    show(await api("/api/state"));
  } catch (error) {
    shown = "";
    $("problems").replaceChildren(el("div", { className: "problem" }, el("span", {}, error.message)));
  }
}

async function act(button, path, body = {}) {
  button.disabled = true;
  try {
    await api(path, body);
  } catch (error) {
    $("add-note").textContent = error.message;
  }
  button.disabled = false;
  await refresh();
}

function fitLinks() {
  $("links").rows = Math.min(6, Math.max(1, $("links").value.split("\n").length));
}
$("links").addEventListener("input", fitLinks);
$("links").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("add").requestSubmit(); }
});
$("add").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!$("links").value.trim()) return;
  try {
    const { existing, bad } = await api("/api/films", { text: $("links").value });
    $("links").value = bad.join("\n");
    $("add-note").textContent = [existing.length && "Ten film już jest na liście.", bad.length && "To, co zostało w polu, nie jest linkiem do filmu z YouTube."].filter(Boolean).join(" ");
  } catch (error) {
    $("add-note").textContent = error.message;
  }
  fitLinks();
  refresh();
});

/* --- okienka --- */

document.querySelectorAll("[data-close]").forEach((b) => b.addEventListener("click", () => b.closest("dialog").close()));

function rename(reel) {
  $("new-title").value = reel.title;
  $("rename-note").textContent = "";
  $("rename-save").onclick = async (event) => {
    event.preventDefault();
    try {
      await api(`/api/shorts/${reel.id}/title`, { title: $("new-title").value });
      $("rename").close();
      refresh();
    } catch (error) {
      $("rename-note").textContent = error.message;
    }
  };
  $("rename").showModal();
  $("new-title").select();
}

function remove(film) {
  const waiting = film.shorts.filter((s) => s.status === "waiting_folder").length;
  $("remove-text").textContent = "Pobrany film zniknie z dysku. Gotowe rolki zostaną w folderze." +
    (waiting ? ` Rolki, które jeszcze czekają na folder (${waiting}), przepadną.` : "");
  $("remove-yes").onclick = (event) => {
    event.preventDefault();
    $("remove").close();
    act($("remove-yes"), `/api/films/${film.id}/remove`);
  };
  $("remove").showModal();
}

/* --- Ustawienia --- */

function showSettings(settings) {
  $("folder").textContent = settings.render_folder || "Nie wybrano";
  $("keys").replaceChildren(...settings.gemini_keys.tails.map((tail) => el("div", { className: "row" },
    el("span", { className: "grow" }, `Klucz kończący się na ${tail}`),
    el("button", { className: "plain", onclick: () => save({ remove_gemini_key: tail }, "key-note") }, "Usuń klucz"))));
  chooseModel(settings.model);
}

function chooseModel(name) {
  if (![...$("model").options].some((o) => o.value === name)) $("model").add(new Option(name, name));
  $("model").value = name;
}

async function save(change, note) {
  $(note).textContent = "";
  try {
    showSettings(await api("/api/settings", change));
    refresh();
    return true;
  } catch (error) {
    $(note).textContent = error.message;
    return false;
  }
}

async function loadSettings() {
  try {
    showSettings(await api("/api/settings"));
    showJournal((await api("/api/journal")).entries);
    const { models } = await api("/api/models");
    const chosen = $("model").value;
    $("model").replaceChildren(new Option("Wybiera program", ""), ...models.map((m) => new Option(m, m)));
    chooseModel(chosen);
  } catch (error) {
    $("key-note").textContent = error.message;
  }
}

function showJournal(entries) {
  $("journal").replaceChildren(...(entries.length ? entries.map((e) => el("div", { className: "entry" },
    el("div", { className: "quiet" }, `${new Date(e.at * 1000).toLocaleString("pl-PL", { dateStyle: "short", timeStyle: "short" })}, ${e.area}`),
    el("div", {}, e.what), e.why && el("div", { className: "quiet" }, e.why), e.todo && el("div", {}, e.todo),
    e.details && el("details", {}, el("summary", {}, "Pokaż szczegóły"), el("pre", {}, e.details))))
    : [el("span", { className: "quiet" }, "Pusto. Trafia tu tylko to, czego program nie naprawił sam.")]));
}

$("add-key").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (await save({ add_gemini_key: $("key").value }, "key-note")) $("key").value = "";
});
$("model").addEventListener("change", () => save({ model: $("model").value }, "key-note"));
$("choose-folder").addEventListener("click", async (event) => {
  event.target.disabled = true;
  try {
    showSettings(await api("/api/settings/choose-folder", {}));
    refresh();
  } catch (error) {
    $("key-note").textContent = error.message;
  }
  event.target.disabled = false;
});

openPage(["reels", "downloader", "settings"].find((p) => `#${p}` === location.hash) || "shorts");
refresh();
setInterval(() => document.hidden || refresh(), 1500);
