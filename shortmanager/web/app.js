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

/** Wymienia zawartość listy. Kto stoi klawiaturą na przycisku, ten na nim zostaje. */
function swap(box, ...content) {
  const places = () => [...box.querySelectorAll("button, summary, a")];
  const focused = places().indexOf(document.activeElement);
  box.replaceChildren(...content);
  if (focused >= 0) places()[focused]?.focus();
}

async function api(path, body) {
  const options = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error("Program nie odpowiada. Sprawdź, czy jest włączony.");
  }
  if (response.status === 401) {  // to urządzenie zostało odłączone
    location.reload();
    return new Promise(() => {});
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

let thisDevice = null;  // null: ekran na Macu z programem

/** Na Macu plik pokazuje się w folderze, a na telefonie i drugim komputerze da się go pobrać. */
function fileButtons(address, count, reveal) {
  if (thisDevice === null) return [el("button", { onclick: reveal }, "Pokaż w folderze")];
  return Array.from({ length: count }, (_, n) => el("a", { className: "button", href: address(n), download: "" }, count > 1 ? `Pobierz plik ${n + 1}` : "Pobierz plik"));
}

/** Schowek przeglądarki działa tylko na Macu z programem. Pod adresem z sieci domowej trzeba skopiować po staremu. */
async function copy(text) {
  if (navigator.clipboard) return navigator.clipboard.writeText(text);
  const before = document.activeElement, area = el("textarea", { className: "aside", value: text, readOnly: true });
  (document.querySelector("dialog[open]") || document.body).append(area);
  area.focus();
  area.setSelectionRange(0, text.length);
  const done = document.execCommand("copy");
  area.remove();
  before?.focus();
  if (!done) throw new Error("Nie udało się skopiować.");
}

const contents = (file) => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(reader.result.split(",")[1] || "");
  reader.onerror = () => reject(new Error("Nie udało się odczytać tego pliku."));
  reader.readAsDataURL(file);
});

/* --- zakładki --- */

function openPage(name) {
  for (const button of document.querySelectorAll("nav button")) {
    const chosen = button.dataset.page === name;
    chosen ? button.setAttribute("aria-current", "page") : button.removeAttribute("aria-current");
    $(button.dataset.page).hidden = !chosen;
  }
  if (location.hash.slice(1) !== name) history.replaceState(null, "", `#${name}`);
  if (name === "settings") loadSettings();
  if (name === "reels") refreshIdeas();
  if (name === "downloader") refreshDownloads();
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
    case "listening": return "Gemini spisuje, co kto mówi";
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
    ...(reel.has_file ? fileButtons(() => `/api/shorts/${reel.id}/file`, 1, (e) => act(e.target, `/api/shorts/${reel.id}/reveal`)) : []),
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

let shown = "", runningVersion = null, shownNews = null;

/** Po aktualizacji: strona ładuje się od nowa, bo ta w oknie należy jeszcze do starej wersji. */
function noticeUpdate({ version, update }) {
  if (runningVersion && runningVersion !== version) location.reload();
  runningVersion = version;
  if (update.news === shownNews) return;
  shownNews = update.news;
  $("news").replaceChildren(...(update.news ? [el("div", { className: "news" }, el("span", {}, `Program zaktualizował się do wersji ${update.news}.`),
    el("button", { onclick: () => { openPage("settings"); $("history").open = true; $("history").scrollIntoView({ block: "center" }); seenNews(); } }, "Co nowego"),
    el("button", { className: "plain", onclick: seenNews }, "Zamknij"))] : []));
}
const seenNews = () => act($("update-button"), "/api/updates/seen", {}, "update-note");

function show(state) {
  noticeUpdate(state);
  thisDevice = state.device;
  document.body.classList.toggle("remote", thisDevice !== null);
  $("disk").textContent = state.disk_ready ? `Dysk ${state.disk} podłączony` : "";
  const fresh = JSON.stringify([state.problems, state.films]);
  if (fresh === shown) return;
  shown = fresh;
  $("problems").replaceChildren(...state.problems.map((p) => el("div", { className: "problem" }, el("span", {}, p.text),
    p.settings ? el("button", { onclick: () => openPage("settings") }, "Ustawienia") : null)));
  swap($("films"), ...(state.films.length ? [...state.films].reverse().map(filmBlock)
    : [el("p", { className: "empty" }, "Wklej link, a gotowe rolki trafią do Twojego folderu.")]));
}

async function refresh() {
  try {
    show(await api("/api/state"));
  } catch (error) {
    shown = "";
    $("problems").replaceChildren(el("div", { className: "problem" }, el("span", {}, error.message)));
  }
}

async function act(button, path, body = {}, note = "add-note", update = refresh) {
  button.disabled = true;
  try {
    await api(path, body);
    $(note).textContent = "";
  } catch (error) {
    $(note).textContent = error.message;
  }
  button.disabled = false;
  await update();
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

/* --- Reels --- */

const openIdeas = new Set(), wholeIdeas = new Map();
let shownIdeas = "", openDone = false;

const thinkingAct = (button, path) => act(button, path, {}, "think-note", refreshIdeas);

function jobRow(job) {
  const later = job.status === "waiting" && job.retry_at > Date.now() / 1000 + 30 ? ` Następna próba o ${hour(job.retry_at)}.` : "";
  const stuck = ["error", "waiting"].includes(job.status);
  return el("div", { className: "row reel" },
    el("div", { className: "grow" }, el("b", {}, job.topic || "Pomysły bez tematu"),
      el("span", { className: job.status === "error" ? "quiet bad" : "quiet" }, (job.message || "W kolejce") + later)),
    stuck ? el("button", { onclick: (e) => thinkingAct(e.target, `/api/idea-jobs/${job.id}/retry`) }, "Spróbuj ponownie") : null,
    el("button", { className: "plain", onclick: (e) => thinkingAct(e.target, `/api/idea-jobs/${job.id}/cancel`) }, stuck ? "Usuń" : "Przerwij"));
}

const part = (title, ...content) => (content.some(Boolean) ? el("div", { className: "part" }, el("h3", {}, title), ...content) : null);
const line = (label, text) => (text ? el("p", {}, el("span", { className: "quiet" }, `${label}: `), text) : null);
const MARKS = { true: ["good", "tak"], false: ["bad", "nie"], null: ["", "oceń sam"] };

function ideaBody(idea) {
  const { body } = idea;
  return el("div", { className: "idea-body" },
    el("p", { className: "quiet" }, [body.format, `${body.length_s} s`].filter(Boolean).join(", ")),
    part("Pierwsza sekunda", line("Kadr", body.first_second.frame), line("Zdanie", body.first_second.sentence), line("Napis", body.first_second.caption)),
    part("Przebieg", ...body.steps.map((s) => el("div", { className: "step" }, el("span", { className: "quiet" }, `${clock(s.from_s)}–${clock(s.to_s)}`),
      el("div", {}, s.see && el("div", {}, s.see), s.say && el("div", { className: "quiet" }, s.say))))),
    part("Kontekst", body.context && el("p", {}, body.context)),
    part("Ciekawostki", ...body.facts.map((f) => el("div", { className: "fact" }, el("div", {}, f.text),
      f.source_url ? el("a", { href: f.source_url, target: "_blank", rel: "noopener noreferrer", title: f.quote }, f.source_title)
        : el("span", { className: "tag wait" }, "do sprawdzenia")))),
    part("Sprawdź przed nagraniem", ...body.to_check.map((t) => el("p", {}, t))),
    part("Zakończenie", body.ending && el("p", {}, body.ending)),
    part("Checklista z wytycznych", ...body.checklist.map((c) => el("div", { className: "check" }, el("span", { className: `tag ${MARKS[c.ok][0]}` }, MARKS[c.ok][1]),
      el("div", {}, c.point, c.note && el("div", { className: "quiet" }, c.note))))),
    el("div", { className: "buttons" },
      el("button", { className: "main", onclick: (e) => copyIdea(e.target, idea.text) }, "Kopiuj cały pomysł"),
      el("button", { onclick: (e) => thinkingAct(e.target, `/api/ideas/${idea.id}/${idea.done ? "undone" : "done"}`) }, idea.done ? "Jednak niezrobione" : "Zrobione"),
      el("button", { className: "plain", onclick: () => confirmRemove("Usunąć ten pomysł?", "Nie da się go przywrócić.",
        () => thinkingAct($("remove-yes"), `/api/ideas/${idea.id}/remove`)) }, "Usuń")));
}

async function copyIdea(button, text) {
  try {
    await copy(text);
    button.textContent = "Skopiowane";
  } catch {
    button.textContent = "Nie udało się skopiować";
  }
  setTimeout(() => (button.textContent = "Kopiuj cały pomysł"), 2000);
}

function ideaRow(idea) {
  const box = el("details", { className: "idea", open: openIdeas.has(idea.id) }, el("summary", {}, idea.title));
  const fill = async () => {
    try {
      if (!wholeIdeas.has(idea.id)) wholeIdeas.set(idea.id, await api(`/api/ideas/${idea.id}`));
      box.querySelector(".idea-body")?.remove();
      box.append(ideaBody({ ...wholeIdeas.get(idea.id), done: idea.done }));
    } catch (error) {
      $("think-note").textContent = error.message;
    }
  };
  if (box.open) fill();
  box.addEventListener("toggle", () => {
    if (!box.open) return openIdeas.delete(idea.id);
    if (!openIdeas.has(idea.id)) fill();
    openIdeas.add(idea.id);
  });
  return box;
}

function showIdeas({ jobs, ideas, guidelines }) {
  const fresh = JSON.stringify([jobs, ideas, guidelines]);
  if (fresh === shownIdeas) return;
  shownIdeas = fresh;
  $("jobs").replaceChildren(...(guidelines ? [] : [el("p", { className: "note" }, "Dodaj plik z wytycznymi w Ustawieniach, żeby pomysły się ich trzymały.")]), ...jobs.map(jobRow));
  const newest = [...ideas].reverse(), done = newest.filter((i) => i.done);
  const list = newest.filter((i) => !i.done).map(ideaRow);
  if (done.length) {
    const box = el("details", { open: openDone }, el("summary", {}, `Zrobione: ${done.length}`), ...done.map(ideaRow));
    box.addEventListener("toggle", (e) => { if (e.target === box) openDone = box.open; });
    list.push(box);
  }
  swap($("ideas"), ...(list.length || jobs.length ? list : [el("p", { className: "empty" }, "Kliknij „Wymyśl pomysły”. Dostaniesz listę nazw, a cały pomysł otworzy się po kliknięciu.")]));
}

async function refreshIdeas() {
  try {
    showIdeas(await api("/api/ideas"));
  } catch (error) {
    shownIdeas = "";
    $("think-note").textContent = error.message;
  }
}

$("think").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = $("think").querySelector("button");
  button.disabled = true;
  try {
    await api("/api/ideas", { topic: $("topic").value });
    $("topic").value = $("think-note").textContent = "";
  } catch (error) {
    $("think-note").textContent = error.message;
  }
  button.disabled = false;
  refreshIdeas();
});

/* --- Downloader --- */

const KINDS = { mp4: "Film MP4", mp3: "Dźwięk MP3", m4a: "Dźwięk M4A", wav: "Dźwięk WAV" };
const quality = (lines) => ({ 2160: "4K" })[lines] || `${lines}p`;
const weight = (bytes) => (bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1).replace(".", ",")} GB` : `${Math.max(1, Math.round(bytes / 1e6))} MB`);
let card = null, lookNumber = 0, shownDownloads = "";

function showCard(found) {
  card = found;
  $("found").hidden = !found;
  if (!found) return;
  $("found-picture").hidden = !found.thumbnail;
  $("found-picture").src = found.thumbnail;
  $("found-title").textContent = found.title;
  $("found-facts").textContent = [found.platform, found.author, found.duration && clock(found.duration), found.count > 1 && `filmy w poście: ${found.count}, pobiorą się wszystkie`].filter(Boolean).join(", ");
  $("kind").replaceChildren(...Object.entries(KINDS).filter(([kind]) => (kind === "mp4" ? found.qualities.length : found.sound)).map(([kind, name]) => new Option(name, kind)));
  $("quality").replaceChildren(...found.qualities.map((q) => new Option([quality(q.lines), q.smooth && "płynny obraz", q.size && `ok. ${weight(q.size)}`].filter(Boolean).join(", "), q.lines)));
  $("quality").selectedIndex = Math.max(0, found.qualities.findIndex((q) => !q.converts));
  explainChoice();
}

function explainChoice() {
  const film = $("kind").value === "mp4", chosen = card.qualities[$("quality").selectedIndex];
  $("quality-box").hidden = !film;
  $("found-note").textContent = film && chosen.converts ? `Tej jakości nie ma w zwykłym MP4 (H.264), więc program zamieni ją po pobraniu. ${chosen.minutes ? `Potrwa to ok. ${chosen.minutes} min dłużej.` : "Potrwa to dłużej."}` : "";
}
$("kind").addEventListener("change", explainChoice);
$("quality").addEventListener("change", explainChoice);

$("address").addEventListener("paste", () => setTimeout(() => $("look").requestSubmit()));
$("look").addEventListener("submit", async (event) => {
  event.preventDefault();
  const text = $("address").value.trim(), number = ++lookNumber;
  showCard(null);
  $("look-note").textContent = text ? "Sprawdzam, co to za film." : "";
  if (!text) return;
  try {
    const found = await api("/api/links", { text });
    if (number !== lookNumber) return;  // w polu jest już inny link
    $("look-note").textContent = "";
    showCard(found);
  } catch (error) {
    if (number === lookNumber) $("look-note").textContent = error.message;
  }
});
$("found").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.submitter, kind = $("kind").value;
  button.disabled = true;
  try {
    await api("/api/downloads", { url: card.url, kind, lines: kind === "mp4" ? Number($("quality").value) : 0 });
    showCard(null);
    $("address").value = "";
  } catch (error) {
    $("found-note").textContent = error.message;
  }
  button.disabled = false;
  refreshDownloads();
});

function downloadTag(d) {
  switch (d.status) {
    case "downloading": return ["busy", d.progress ? `Pobiera się, ${percent(d.progress)}` : "Pobiera się"];
    case "converting": return ["busy", `${d.kind === "mp4" ? "Zamienia na MP4" : "Zapisuje dźwięk"}, ${percent(d.progress)}`];
    case "waiting": return ["wait", "Czeka"];
    default: return TAGS[d.status];
  }
}

function downloadRow(d) {
  const [kind, label] = downloadTag(d), working = ["downloading", "converting"].includes(d.status), stuck = ["error", "waiting"].includes(d.status);
  const later = d.status === "waiting" && d.retry_at > Date.now() / 1000 + 90 ? ` Następna próba o ${hour(d.retry_at)}.` : "";
  const facts = [d.platform, d.kind === "mp4" ? `${KINDS.mp4} ${quality(d.lines)}` : KINDS[d.kind], d.count > 1 && `filmy: ${d.count}`].filter(Boolean).join(", ");
  const go = (action) => (e) => act(e.target, `/api/downloads/${d.id}/${action}`, {}, "look-note", refreshDownloads);
  return el("div", { className: "row reel" },
    el("div", { className: "grow" }, el("b", { className: "short" }, d.title || d.url), el("span", { className: "quiet" }, facts),
      d.message && el("div", { className: d.status === "error" ? "note bad" : "note" }, d.message + later),
      working ? el("progress", { max: 1, value: d.progress, "aria-label": label }) : null),
    el("span", { className: `tag ${kind}` }, label),
    ...(d.saved ? fileButtons((n) => `/api/downloads/${d.id}/files/${n}`, d.saved, go("reveal")) : []),
    stuck ? el("button", { onclick: go("retry") }, "Spróbuj ponownie") : null,
    el("button", { className: "plain", onclick: go("remove"), title: d.saved ? "Plik zostanie w folderze" : "" }, working ? "Przerwij" : "Usuń z listy"));
}

async function refreshDownloads() {
  try {
    const { downloads } = await api("/api/downloads"), fresh = JSON.stringify(downloads);
    if (fresh === shownDownloads) return;
    shownDownloads = fresh;
    swap($("downloads"), ...(downloads.length ? [...downloads].reverse().map(downloadRow) : [el("p", { className: "empty" }, "Wklej link z YouTube, TikToka, Instagrama albo Facebooka, a potem wybierz typ pliku i jakość.")]));
  } catch (error) {
    shownDownloads = "";
    $("look-note").textContent = error.message;
  }
}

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
  confirmRemove("Usunąć film z listy?", "Pobrany film zniknie z dysku. Gotowe rolki zostaną w folderze." +
    (waiting ? ` Rolki, które jeszcze czekają na folder (${waiting}), przepadną.` : ""), () => act($("remove-yes"), `/api/films/${film.id}/remove`));
}

function confirmRemove(title, text, yes, word = "Usuń") {
  $("remove-yes").textContent = word;
  $("remove-title").textContent = title;
  $("remove-text").textContent = text;
  $("remove-yes").onclick = (event) => {
    event.preventDefault();
    $("remove").close();
    yes();
  };
  $("remove").showModal();
}

/* --- Ustawienia --- */

const MODELS = ["model", "ideas_model"], SWITCHES = ["captions", "cut_silence", "mute_curses"], FOLDERS = ["render_folder", "downloads_folder", "work_folder"];
const day = (at) => new Date(at * 1000).toLocaleString("pl-PL", { dateStyle: "short", timeStyle: "short" });

const listRow = (text, button, label, onclick) => el("div", { className: "row" }, el("span", { className: "grow" }, text), el("button", { className: "plain", "aria-label": label, onclick }, button));

function showSettings(settings) {
  for (const name of FOLDERS) $(name).textContent = settings[name] || "Nie wybrano";
  $("keys").replaceChildren(...settings.gemini_keys.tails.map((tail) => listRow(`Klucz kończący się na ${tail}`, "Usuń", `Usuń klucz kończący się na ${tail}`,
    () => change("key-note", "/api/settings", { remove_gemini_key: tail }))));
  $("notify").replaceChildren(...settings.notify.map(({ place, tail }) => listRow(`${place}, kończy się na ${tail}`, "Usuń", `Usuń adres ${place} kończący się na ${tail}`,
    () => change("notify-note", "/api/settings", { remove_notify: tail }))));
  $("try-notify").hidden = !settings.notify.length;
  const { title, points, previous } = settings.guidelines;
  $("guidelines").textContent = title ? `${title}, punkty checklisty: ${points}` : "Nie dodano. Potrzebny jest dokument Word (.docx).";
  $("old-guidelines").hidden = !previous;
  showFaces(settings.faces);
  for (const id of MODELS) chooseModel(id, settings[id]);
  for (const id of SWITCHES) $(id).checked = settings[id];
}

function chooseModel(id, name) {
  if (![...$(id).options].some((o) => o.value === name)) $(id).add(new Option(name, name));
  $(id).value = name;
}

/** Zmiana w Ustawieniach: wysyła, pokazuje nowy stan albo wyjaśnia pod spodem, czemu się nie udało. */
async function change(note, path, body = {}, update = showSettings) {
  $(note).textContent = "";
  try {
    update(await api(path, body));
    refresh();
    return true;
  } catch (error) {
    $(note).textContent = error.message;
    return false;
  }
}

/** Przycisk, który otwiera wybór pliku i oddaje wybrane pliki po kolei. */
function filePicker(button, input, take) {
  $(button).addEventListener("click", () => $(input).click());
  $(input).addEventListener("change", async () => {
    const files = [...$(input).files];
    $(input).value = "";
    $(button).disabled = true;
    for (const [n, file] of files.entries()) await take(file, n, files.length);
    $(button).disabled = false;
  });
}

/* foldery, klucze, modele */

document.querySelectorAll("[data-folder]").forEach((button) => button.addEventListener("click", async () => {
  button.disabled = true;
  await change("folder-note", "/api/settings/choose-folder", { which: button.dataset.folder });
  button.disabled = false;
}));
$("add-key").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (await change("key-note", "/api/settings", { add_gemini_key: $("key").value })) $("key").value = "";
});
for (const id of MODELS) $(id).addEventListener("change", () => change("key-note", "/api/settings", { [id]: $(id).value }));

for (const id of SWITCHES) $(id).addEventListener("change", async () => {
  const wanted = $(id).checked;
  if (!await change("switches-note", "/api/settings", { [id]: wanted ? "1" : "" })) $(id).checked = !wanted;
});

/* zdjęcia, szablon, wytyczne */

function showFaces(names) {
  $("faces").replaceChildren(...names.map((name, n) => el("figure", {},
    el("img", { src: `/api/faces/${encodeURIComponent(name)}`, alt: `Zdjęcie ${n + 1}`, loading: "lazy" }),
    el("button", { className: "plain", "aria-label": `Usuń zdjęcie ${n + 1}`, onclick: () => confirmRemove("Usunąć to zdjęcie z bazy?", "Nie da się go przywrócić, ale można dodać je jeszcze raz.",
      () => change("faces-note", `/api/faces/${encodeURIComponent(name)}/remove`)) }, "Usuń"))));
}
let refusedFaces = [];
filePicker("add-faces", "faces-files", async (file, n, count) => {
  if (n === 0) refusedFaces = [];
  if (count > 1) $("faces-note").textContent = `Dodaję ${n + 1} z ${count}`;
  try {
    showSettings(await api("/api/faces", { file: await contents(file) }));
  } catch (error) {
    refusedFaces.push(`${file.name}: ${error.message}`);
  }
  if (n === count - 1) $("faces-note").textContent = refusedFaces.join(" ");
});

function showTemplate({ title, missing, previous }) {
  $("template").textContent = title ? `Tytuł wzorcowy: ${title}` : "Nie dodano. Potrzebny jest plik .mogrt z After Effects.";
  $("template-note").textContent = missing.length ? `Na Macu brakuje: ${missing.join(", ")}. Bez tego rolki się nie wyrenderują.` : "";
  $("old-template").hidden = !previous;
}
async function sendFile(note, path, file, update) {
  try {
    await change(note, path, { file: await contents(file) }, update);
  } catch (error) {
    $(note).textContent = error.message;
  }
}
const newGuidelines = (settings) => { showSettings(settings); refreshIdeas(); };
filePicker("new-template", "template-file", (file) => sendFile("template-note", "/api/template", file, showTemplate));
$("old-template").addEventListener("click", () => change("template-note", "/api/template/restore", {}, showTemplate));
filePicker("new-guidelines", "guidelines-file", (file) => sendFile("guidelines-note", "/api/guidelines", file, newGuidelines));
$("old-guidelines").addEventListener("click", () => change("guidelines-note", "/api/guidelines/restore", {}, newGuidelines));

/* urządzenia */

let codeShown = false, shownDevices = "";

function showDevices(view) {
  const fresh = JSON.stringify(view);
  codeShown = view.code !== null;
  if (fresh === shownDevices) return;
  shownDevices = fresh;
  $("show-code").textContent = view.code ? "Pokaż nowy kod" : "Pokaż kod";
  $("pairing").replaceChildren(...(view.code ? [
    el("div", { className: "code", "aria-label": `Kod: ${[...view.code.code].join(" ")}` }, `${view.code.code.slice(0, 3)} ${view.code.code.slice(3)}`),
    el("p", { className: "quiet" }, `Kod działa raz, do ${hour(view.code.expires)}. Na telefonie albo drugim komputerze otwórz w przeglądarce adres i wpisz kod.`),
    ...(view.addresses.length ? view.addresses.map((a) => el("p", {}, el("b", {}, a.url), el("span", { className: "quiet" }, a.place)))
      : [el("p", { className: "bad" }, "Ten Mac nie jest teraz połączony z żadną siecią.")]),
  ] : []));
  swap($("devices"), ...view.devices.map((d) => el("div", { className: "row" },
    el("div", { className: "grow" }, el("b", {}, d.id === thisDevice ? `${d.name}, to urządzenie` : d.name), el("span", { className: "quiet" }, `Ostatnio: ${day(d.seen)}`)),
    el("button", { className: "plain", "aria-label": `Odłącz ${d.name}`, onclick: () => confirmRemove(`Odłączyć ${d.name}?`, "Żeby wejść znowu, trzeba będzie wpisać nowy kod.",
      () => change("devices-note", `/api/devices/${d.id}/remove`, {}, showDevices), "Odłącz") }, "Odłącz"))));
}
$("show-code").addEventListener("click", () => change("devices-note", "/api/devices/code", {}, showDevices));
const refreshDevices = async () => showDevices(await api("/api/devices"));

/* aktualizacje */

function showUpdates(view) {
  $("version").textContent = `Short Manager ${view.version}`;
  $("update-line").textContent = !view.can ? "Uruchomiony ze źródeł, więc sam się nie aktualizuje."
    : view.note || (view.ready ? `Wersja ${view.ready} jest pobrana. Zainstaluje się sama, gdy przez 10 minut nic się nie będzie działo.`
      : view.checked ? `Masz najnowszą wersję. Sprawdzone: ${day(view.checked)}.` : "");
  $("update-changes").replaceChildren(...view.changes.map((text) => el("li", {}, text)));
  $("update-button").hidden = !view.can;
  $("update-button").textContent = view.ready ? "Zainstaluj teraz" : "Sprawdź teraz";
  $("update-button").onclick = () => change("update-note", `/api/updates/${view.ready ? "install" : "check"}`, {}, showUpdates);
  if (!$("history-list").children.length) $("history-list").replaceChildren(...view.history.flatMap((v) => [
    el("b", {}, v.date ? `${v.version}, ${new Date(v.date).toLocaleDateString("pl-PL")}` : v.version), el("ul", {}, ...v.changes.map((text) => el("li", {}, text)))]));
}
const refreshUpdates = async () => showUpdates(await api("/api/updates"));

/* powiadomienia i dziennik */

$("add-notify").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (await change("notify-note", "/api/settings", { add_notify: $("notify-address").value })) $("notify-address").value = "";
});
$("try-notify").addEventListener("click", async () => {
  $("try-notify").disabled = true;
  await change("notify-note", "/api/notify/test", {}, () => ($("notify-note").textContent = "Wysłane. Sprawdź telefon."));
  $("try-notify").disabled = false;
});

function showJournal(entries) {
  $("journal").replaceChildren(...(entries.length ? entries.map((e) => el("div", { className: "entry" },
    el("div", { className: "quiet" }, `${day(e.at)}, ${e.area}`),
    el("div", {}, e.what), e.why && el("div", { className: "quiet" }, e.why), e.todo && el("div", {}, e.todo),
    e.details && el("details", {}, el("summary", {}, "Pokaż szczegóły"), el("pre", {}, e.details))))
    : [el("span", { className: "quiet" }, "Pusto. Trafia tu tylko to, czego program nie naprawił sam.")]));
}

async function loadSettings() {
  const parts = [
    ["folder-note", async () => showSettings(await api("/api/settings"))],
    ["template-note", async () => showTemplate(await api("/api/template"))],
    ["devices-note", refreshDevices],
    ["update-note", refreshUpdates],
    ["notify-note", async () => showJournal((await api("/api/journal")).entries)],
    ["key-note", async () => {
      const { models } = await api("/api/models");
      for (const id of MODELS) {
        const chosen = $(id).value;
        $(id).replaceChildren(new Option("Wybiera program", ""), ...models.map((m) => new Option(m, m)));
        chooseModel(id, chosen);
      }
    }],
  ];
  for (const [note, load] of parts) {
    try {
      await load();
    } catch (error) {
      $(note).textContent = error.message;
    }
  }
}

/* --- start --- */

refresh().then(() => openPage(["reels", "downloader", "settings"].find((p) => `#${p}` === location.hash) || "shorts"));
function keepFresh() {
  if (document.hidden) return;
  refresh();
  if (!$("reels").hidden) refreshIdeas();
  if (!$("downloader").hidden) refreshDownloads();
  if (!$("settings").hidden) refreshUpdates().catch(() => {});
  if (!$("settings").hidden && codeShown) refreshDevices().catch(() => {});  // nowe urządzenie pojawia się samo
}
setInterval(keepFresh, 1500);
document.addEventListener("visibilitychange", keepFresh);  // odsłonięte okno nie pokazuje starego stanu
