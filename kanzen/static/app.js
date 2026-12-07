"use strict";
/* The app's pages: Library, Search, Series, Convert files, Settings, Activity and the first-run setup.
   Shared helpers are in core.js; the reader is in reader.js. */
$$("dialog [data-close]").forEach(b => b.onclick = () => b.closest("dialog").close());

/* ---------------- settings cache, theme, advanced view ---------------- */
let CFG = null;           // settings from the server
let KSCHEMA = null;       // every converter option
function applyLook() {
  const t = CFG?.theme || "auto";
  const dark = t === "dark" || (t === "auto" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  if (CFG) store.set("theme", t);          // theme.js reads it before the next start draws anything
  document.body.classList.toggle("adv", !!CFG?.advanced);
  $("#advToggle").checked = !!CFG?.advanced;
}
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", applyLook);
async function saveSettings(patch) {
  CFG = await api("settings", patch);
  applyLook(); renderKccPill(); renderAbout();
  $("#saved").textContent = "Saved";
  clearTimeout(saveSettings.t); saveSettings.t = setTimeout(() => $("#saved").textContent = "", 1800);
}
// "Replace existing books" is an Advanced-view switch: in the simple view it isn't shown, so it isn't on.
const replaceOn = () => !!CFG?.advanced && $("#overwrite").checked;
const stepHint = () => $("#stepHint").textContent = replaceOn()
  ? "Steps run in order. Chapters already downloaded are skipped; books already made are made again."
  : "Steps run in order. Chapters already downloaded and books already made are skipped.";
function advancedChanged() {
  if (!CFG?.advanced) $("#overwrite").checked = false;
  stepHint();
  fillSettings();
  if (S && planData) { renderVolumes(); renderChapters(); }
  if (LIB) renderLibrary();
}
$("#advToggle").onchange = () => saveSettings({advanced: $("#advToggle").checked}).then(advancedChanged).catch(oops);

/* ---------------- sidebar: full, or icons only (chosen here; narrow windows switch by themselves) ---------------- */
function applyRail(min) {
  document.body.classList.toggle("rail-min", min);
  const b = $("#railToggle"), label = min ? "Expand sidebar" : "Collapse sidebar";
  b.title = label; b.setAttribute("aria-label", label); b.setAttribute("aria-expanded", String(!min));
  b.querySelector("span").textContent = label;
}
applyRail(store.get("rail-min", false) === true);
$("#railToggle").onclick = () => { const min = !document.body.classList.contains("rail-min"); store.set("rail-min", min); applyRail(min); };

/* ---------------- desktop helpers (native pickers; a text box in a browser tab) ---------------- */
async function pickPaths(kind = "folder", multiple = false, types = null, title = "") {
  const r = await api("dialog", {kind, multiple, types});
  if (r.paths) return r.paths;               // app window (an empty list means cancelled)
  return new Promise(res => {                // browser tab: ask for the path
    const d = $("#pathDlg");
    $("#pathTitle").textContent = title || (kind === "folder" ? "Folder path" : "File path");
    $("#pathHint").textContent = kind === "folder"
      ? "Paste the full path of the folder. The app window has a folder picker; a browser tab can't open one."
      : `Paste the full path of the file${multiple ? ", one per line for several" : ""}. The app window has a file picker; a browser tab can't open one.`;
    $("#pathText").value = "";
    let out = [];
    $("#pathOk").onclick = () => { out = $("#pathText").value.split(/\n/).map(s => s.trim().replace(/^"|"$/g, "")).filter(Boolean); d.close(); };
    d.onclose = () => res(out);
    d.showModal();
  });
}
const openPath = (path, reveal = false) => api("open", {path, reveal}).catch(oops);
const openUrl = url => api("openurl", {url}).catch(oops);
document.addEventListener("click", e => {          // links to websites open in your browser
  const a = e.target.closest("a[href^='http']");
  if (a) { e.preventDefault(); openUrl(a.href); }
});

/* ---------------- tabs ---------------- */
// A series page has no item of its own in the sidebar: the page it was opened from stays lit, and its back link goes there.
let seriesFrom = "library";
function showTab(name) {
  $$(".tab").forEach(t => t.classList.toggle("hidden", t.id !== "tab-" + name));
  const lit = name === "series" ? seriesFrom : name;
  $$(".navlist a").forEach(b => {
    const on = b.dataset.tab === lit;
    b.classList.toggle("active", on);
    if (on && lit === name) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
  });
  if (name === "library") loadLibrary();
  if (name === "settings") fillSettings();
  if (name === "convert") renderConvert();
  $("#content").scrollTop = 0;
  if (name === "home") $("#q").focus({preventScroll: true});       // Search: ready to type
}
const onTab = name => !$("#tab-" + name).classList.contains("hidden");
$$(".navlist a").forEach(b => b.onclick = e => { e.preventDefault(); showTab(b.dataset.tab); });
$("#kccPill").onclick = () => showTab("settings");
// Activity is a column in a wide window and a drawer over the page in a narrow one
const drawerMode = () => matchMedia("(max-width:1240px)").matches;
function setActivity(open, refocus) {
  $("#activity").classList.toggle("open", open);
  $("#activityToggle").setAttribute("aria-expanded", String(open));
  if (!open && refocus && drawerMode()) $("#activityToggle").focus();
}
// Started work never opens it by itself. In a wide window Activity is always there, and marking it open
// would make it slide over the page after the window is made narrower; as a drawer it would cover what
// you were doing. The badge on its button counts either way.
const openActivity = () => {};
matchMedia("(max-width:1240px)").addEventListener("change", () => setActivity(false));
$("#activityToggle").onclick = () => setActivity(!$("#activity").classList.contains("open"));
$("#activityClose").onclick = () => setActivity(false, true);
document.addEventListener("keydown", e => {
  if (e.key !== "Escape" || !drawerMode() || !$("#activity").classList.contains("open")) return;
  if ($("dialog[open]") || Reader.isOpen()) return;          // those close first
  e.preventDefault(); setActivity(false, true);
});
$("#jobsClear").onclick = () => api("jobs/clear", {}).then(pollJobs).catch(oops);

/* ---------------- search ---------------- */
let SOURCES = [];
const srcName = k => (SOURCES.find(x => x.key === k) || {}).name || k;

async function loadSources() {
  SOURCES = await api("sources");
  const opts = SOURCES.map(x => `<option value="${esc(x.key)}">${esc(x.name)}</option>`).join("");
  $("#srcSel").innerHTML = opts + `<option value="all">All sites</option>`;
  $("#switchSrc").innerHTML = opts;
  $("#defSrc").innerHTML = opts;
  if (CFG) $("#srcSel").value = CFG.default_source || SOURCES[0]?.key || "all";
}
const searchReply = r => Array.isArray(r) ? {results: r, errors: []} : {results: r?.results || [], errors: r?.errors || []};
const coverImg = (src, letter) => src
  ? `<img src="${esc(src)}" loading="lazy" alt="" data-l="${esc(letter)}">`
  : `<div class="noimg">${esc(letter)}</div>`;
document.addEventListener("error", e => {          // a cover that won't load becomes the title's first letter
  const im = e.target;
  if (im.tagName === "IMG" && im.dataset.l !== undefined) im.replaceWith(Object.assign(document.createElement("div"), {className: "noimg", textContent: im.dataset.l}));
}, true);
function renderResults(box, res, onPick) {
  box.innerHTML = res.length || renderResults.trouble ? "" : `<div class="empty-state"><strong>No results</strong>Check the spelling, or try the title in another language.</div>`;
  for (const r of res) {
    const el = document.createElement("button");
    el.type = "button"; el.className = "result";
    el.innerHTML = `${coverImg(imgUrl(r.cover, r.source), (r.title || "?").slice(0, 1))}
      <span class="src">${esc(srcName(r.source))}</span>
      <div class="t">${esc(r.title)}</div>
      <div class="m">${esc([r.year, r.status, r.type].filter(Boolean).join(", "))}</div>`;
    el.onclick = () => onPick(r);
    box.appendChild(el);
  }
}
let searchSeq = 0;
function searchNote(text, bad) { const n = $("#searchNote"); n.textContent = text; n.classList.toggle("bad", !!bad); }
$("#searchForm").onsubmit = async e => {
  e.preventDefault();
  const q = $("#q").value.trim();
  if (!q) return;
  const seq = ++searchSeq, btn = $("#searchBtn");
  searchNote("");
  btn.setAttribute("aria-busy", "true"); btn.disabled = true;
  try {
    if (/^https?:\/\//i.test(q) || /^[\w.-]+\.[a-z]{2,}\//i.test(q)) {     // a pasted link
      const r = await api("resolve?" + new URLSearchParams({url: q}));
      if (seq === searchSeq) openSeries({source: r.source, id: r.id});
      return;
    }
    const src = CFG?.advanced ? $("#srcSel").value : (CFG?.default_source || SOURCES[0]?.key || "all");
    $("#results").innerHTML = `<div class="loading" aria-busy="true">Searching</div>`;
    let r, note = "";
    try { r = searchReply(await api("search?" + new URLSearchParams({q, source: src}))); }
    catch (err) {               // that site is down: try the others (not the same one a second time)
      if (src === "all") throw err;
      note = `${srcName(src)} isn't answering, so the other sites were searched.`;
      r = searchReply(await api("search?" + new URLSearchParams({q, source: "all", skip: src})));
      r.errors.unshift(err.message);
    }
    if (seq !== searchSeq) return;
    const errs = r.errors.map(e => String(e).trim().replace(/[.\s]+$/, ""));
    const none = !r.results.length && errs.length > 0;       // nothing found because nothing answered
    if (errs.length && (CFG?.advanced || none)) note = `These sites aren't answering right now: ${errs.join("; ")}. Try again later.`;
    searchNote(note, none);
    renderResults.trouble = none;                             // not "No results, check the spelling"
    renderResults($("#results"), r.results, x => openSeries({source: x.source, id: x.id}));
    renderResults.trouble = false;
  } catch (err) {
    if (seq !== searchSeq) return;
    $("#results").innerHTML = "";
    searchNote(err.message, true);
  } finally {
    if (seq === searchSeq) { btn.removeAttribute("aria-busy"); btn.disabled = false; }
  }
};

/* ---------------- series ---------------- */
let S = null, planData = null;
let openSeq = 0, planSeq = 0;
const seriesFolder = () => S?.folder || (planData?.series_dir || "").split(/[\\/]/).pop();

async function openSeries(params, keep) {
  const seq = ++openSeq;
  if (!onTab("series")) seriesFrom = onTab("home") ? "home" : "library";      // another site or Try again: same origin
  $("#seriesBackText").textContent = seriesFrom === "home" ? "Search" : "Library";
  if (!keep) $("#overwrite").checked = false;      // "Replace existing books" is a choice for one series, not the next
  showTab("series");
  const load = $("#seriesLoading");
  load.classList.remove("hidden");
  load.textContent = params.folder && !params.online ? "Opening" : "Getting the series, its chapters and its volume list";
  load.setAttribute("aria-busy", "true");
  $("#seriesBody").classList.add("hidden");
  try {
    const d = await api("series?" + new URLSearchParams(params));
    if (seq !== openSeq) return;
    S = {
      source: d.source, id: d.id, url: d.url, title: d.title, authors: d.authors, cover: d.cover,
      chapters: d.chapters, md: d.md, md_id: d.md_id || d.md?.id || null, associated: d.associated || [],
      mapping: d.saved?.mapping?.length ? d.saved.mapping : null, mapping_source: d.saved?.mapping_source || "",
      fixed_guess: !!d.saved?.fixed_guess && /^Fixed/.test(d.saved?.mapping_source || ""),
      overrides: d.saved?.overrides || {}, per_volume: d.saved?.per_volume || null,
      folder_exists: d.folder_exists, status: d.status, year: d.year, candidates: d.title_candidates || [],
      offline: !!d.offline, configured: d.configured !== false, folder: d.folder || "", progress: d.progress || null,
    };
    if (keep) for (const k of ["title", "authors", "mapping", "mapping_source", "overrides", "per_volume", "folder", "fixed_guess"])
      if (keep[k] != null) S[k] = keep[k];
    selected = keep?.selected || null;
    planData = null;
    renderSeriesHead();
    if (!S.mapping) {
      await fetchMapping(S.offline ? "fixed" : "auto");   // from the Library: opens without waiting for the internet
      if (S.offline && !S.id) findVolumeList();           // only on this computer: then look for its real volumes
    } else { $("#mapLabel").textContent = S.mapping_source ? "from " + S.mapping_source : ""; renderMap(); await doPlan(); }
    if (seq !== openSeq) return;
    load.classList.add("hidden");
    $("#seriesBody").classList.remove("hidden");
  } catch (err) {
    if (seq !== openSeq) return;
    load.removeAttribute("aria-busy");
    load.innerHTML = `<div class="empty-state"><strong>This series couldn't be opened</strong>${esc(err.message)}
      <div class="row"><button type="button" class="secondary" id="seriesRetry">Try again</button></div></div>`;
    $("#seriesRetry").onclick = () => openSeries(params, keep);
  }
}

// A "Volume N" folder of pages is a volume, not a chapter; one the plan left out of every book (two for one
// volume, or beside the volume's chapters) is neither, so it is counted with the chapters.
function countChip() {
  const local = S.source === "local", aside = new Set(planData?.set_aside || []);
  const whole = S.chapters.filter(c => c.flat && !aside.has(c.name)).length, single = S.chapters.length - whole;
  const count = [single || !whole ? plural(single, "chapter") : "", whole ? plural(whole, "volume") : ""].filter(Boolean).join(" and ");
  return count + (local ? " on this computer" : S.offline ? " at the last check" : "");
}
function renderSeriesHead() {
  const cov = $("#sCover");
  // the site's cover, else your own cover for volume 1, else the first page on disk, else nothing
  const tries = [imgUrl(S.cover, S.source), coverUrl(S.title, 1), "thumb"].filter(Boolean);
  cov.classList.remove("hidden");
  cov.onerror = () => {
    let next = tries.shift();
    if (next === "thumb") { const th = planData?.volumes.find(v => v.thumb)?.thumb; next = th ? fileUrl(th) : (cov.dataset.wait = "1", ""); }
    if (next) cov.src = next; else cov.classList.add("hidden");
  };
  delete cov.dataset.wait;
  cov.onerror();
  $("#sTitle").value = S.title; $("#sTitleText").textContent = S.title;
  $("#sAuthors").value = S.authors; $("#sAuthorsText").textContent = S.authors || "";
  $("#titleList").innerHTML = S.candidates.map(t => `<option value="${esc(t)}">`).join("");
  const chips = [], local = S.source === "local";
  if (!local) chips.push(`<span class="chip">${esc(srcName(S.source))}</span>`);
  if (S.status) chips.push(`<span class="chip">${esc(S.status)}</span>`);
  if (S.year) chips.push(`<span class="chip">${esc(S.year)}</span>`);
  chips.push(`<span class="chip" id="countChip">${countChip()}</span>`);
  if (S.offline && !local) chips.push(`<span class="chip chip-act"><a href="#" id="goOnline" title="Look this series up on its site for new chapters">Check site</a></span>`);
  if (S.folder_exists) chips.push(`<span class="chip ok">In your library</span>`);
  if (S.md_id) chips.push(`<span class="chip adv-only"><a href="https://mangadex.org/title/${esc(S.md_id)}">MangaDex</a></span>`);
  if (S.associated.length) chips.push(`<span class="chip adv-only">Also called ${esc(S.associated.slice(0, 2).join(", "))}</span>`);
  $("#sChips").innerHTML = chips.join("");
  $("#goOnline")?.addEventListener("click", e => { e.preventDefault(); whileBusy(e.currentTarget, "Checking\u2026", goOnline); });
  $("#perVol").value = S.per_volume || CFG?.per_volume_default || 5;
  $("#linkBox").classList.toggle("adv-only", !local);
  $("#linkBox").classList.toggle("local", local);
  $("#linkHint").textContent = local ? "This series is only on this computer. To download more, find it on a site:" : "Site not answering or chapters missing? Try another site:";
  $("#switchSrc").value = SOURCES.find(x => x.key !== S.source)?.key || SOURCES[0]?.key || "";
  $("#switchResults").classList.add("hidden");
  $("#openSite").classList.toggle("hidden", !S.url);
  $("#openDir").classList.toggle("hidden", !S.folder_exists);
  $("#mdCovers").classList.toggle("hidden", !S.md_id);
}
// Load this library series from its site again (latest chapters), keeping your title, volumes and selection.
function goOnline() {
  return openSeries({folder: S.folder || seriesFolder(), online: 1},
    {title: S.title, authors: S.authors || null, mapping: S.configured ? S.mapping : null, mapping_source: S.mapping_source,
     fixed_guess: S.configured ? !!S.fixed_guess : null,
     overrides: S.overrides, per_volume: S.per_volume, folder: S.folder, selected});
}
$("#seriesBack").onclick = e => { e.preventDefault(); showTab(seriesFrom); };
$("#openSite").onclick = () => S?.url && openUrl(S.url);
$("#openDir").onclick = () => planData?.series_dir && openPath(planData.series_dir);

$("#switchBtn").onclick = async () => {
  const box = $("#switchResults"), src = $("#switchSrc").value;
  box.classList.remove("hidden");
  box.innerHTML = `<small class="muted" aria-busy="true">Searching ${esc(srcName(src))}</small>`;
  try {
    const {results} = searchReply(await api("search?" + new URLSearchParams({q: S.title, source: src})));
    if (!results.length) { box.innerHTML = `<small class="muted">${esc(srcName(src))} has nothing with this title.</small>`; return; }
    box.innerHTML = "";
    for (const x of results.slice(0, 6)) {
      const b = document.createElement("button");
      b.type = "button"; b.className = "outline secondary";
      b.textContent = `${x.title}${x.year ? " (" + x.year + ")" : ""}`;
      b.onclick = () => openSeries({source: x.source, id: x.id},
        {title: S.title, authors: S.authors, mapping: S.mapping, mapping_source: S.mapping_source,
         overrides: S.overrides, per_volume: S.per_volume});
      box.appendChild(b);
    }
  } catch (err) { box.innerHTML = `<small class="st-bad">${esc(err.message)}</small>`; }
};

let planTimer = null;
function schedulePlan() { clearTimeout(planTimer); planTimer = setTimeout(() => doPlan().catch(oops), 300); }
$("#sTitle").oninput = () => { S.title = $("#sTitle").value.trim(); $("#sTitleText").textContent = S.title; schedulePlan(); };
$("#sAuthors").oninput = () => { S.authors = $("#sAuthors").value.trim(); $("#sAuthorsText").textContent = S.authors; schedulePlan(); };

const maxChapter = () => Math.max(1, ...S.chapters.map(c => c.number || 0));

// How many chapters per volume a made-up ("Fixed N chapters per volume") list uses.
const fixedPer = () => +(/^Fixed (\d+)/.exec(S?.mapping_source || "") || [])[1] || 5;
// A series that has a site already can't be told to "find it on a site".
const otherSite = () => S?.id ? "try another site" : "find the series on a site";
// Volumes of N chapters each are a guess when nobody chose them: the page says so, and asks before using them.
function renderFixedNote() {
  const el = $("#fixedNote");
  const show = !!S?.fixed_guess && !!planData?.volumes.length;
  el.classList.toggle("hidden", !show);
  el.textContent = !show ? "" : S.looking
    ? `Looking for this series' volume list. Until one is found, chapters are grouped ${fixedPer()} per volume.`
    : `Volume info wasn't found; chapters will be grouped ${fixedPer()} per volume. `
      + (CFG?.advanced ? `Change it under Volume map below, or ${otherSite()}.` : `Change it in Advanced view or ${otherSite()}.`);
}
// A series that is only on this computer: is there a volume list for its title (Wikipedia, MangaDex)?
async function findVolumeList() {
  const forSeries = S, was = S.mapping;
  S.looking = true; renderFixedNote();
  try {
    const r = await api("mapping", {titles: [S.title], md_id: S.md_id, max_chapter: maxChapter(), source: "auto", per_volume: fixedPer(), lookup: true});
    if (S !== forSeries || S.mapping !== was) return;       // another series by now, or the list was changed meanwhile
    if (r.md_id && !S.md_id) S.md_id = r.md_id;
    if (!r.provisional && r.mapping.length && !/^Fixed/.test(r.source)) {
      S.mapping = r.mapping; S.mapping_source = r.source; S.mapping_provisional = false; S.fixed_guess = false;
      $("#mapLabel").textContent = `from ${r.source}, ${plural(r.mapping.length, "volume")}`;
      selected = null;                                      // the volumes are different ones now
      renderMap(); await doPlan();
    }
  } catch (e) { /* no internet: the guess stays, and the page says it is one */ }
  finally { forSeries.looking = false; if (S === forSeries) renderFixedNote(); }
}

async function fetchMapping(source, chosen) {
  $("#mapLabel").textContent = "looking it up";
  const btn = $("#mapFetch"); btn.disabled = true;
  try {
    const titles = [S.title, ...(S.md?.english_titles || []), ...S.associated];
    const per = Math.max(1, parseInt($("#perVol").value, 10) || 5);
    const r = await api("mapping", {titles, md_id: S.md_id, max_chapter: maxChapter(), source, per_volume: per});
    S.mapping = r.mapping; S.mapping_source = r.source; S.mapping_provisional = !!r.provisional;
    S.fixed_guess = !chosen && /^Fixed/.test(r.source);      // nobody picked "N per volume": nothing better was found
    if (source === "fixed") S.per_volume = per;
    $("#mapLabel").textContent = r.provisional ? `${per} chapters per volume for now (${r.unreachable.join(" and ")} couldn't be reached)`
      : `from ${r.source}, ${plural(r.mapping.length, "volume")}`;
    if (r.provisional) toast(`${r.unreachable.join(" and ")} couldn't be reached, so the volumes are ${per} chapters each for now. They're looked up again next time.`, 8000);
    renderMap();
    await doPlan();
  } catch (err) {
    $("#mapLabel").textContent = "";
    if (!S.mapping) { S.mapping = []; renderMap(); await doPlan(); }
    oops(err);
  } finally { btn.disabled = false; }
}
$("#mapFetch").onclick = () => fetchMapping($("#mapSource").value, true);
$("#mapSource").onchange = () => $("#perVol").classList.toggle("hidden", $("#mapSource").value !== "fixed");
$("#perVol").classList.add("hidden");

const byHand = () => { S.mapping_source = "your own list"; S.mapping_provisional = false; S.fixed_guess = false; $("#mapLabel").textContent = "your own list"; };
function renderMap() {
  const box = $("#mapRows");
  box.innerHTML = "";
  (S.mapping || []).forEach((m, i) => {
    const el = document.createElement("div");
    el.className = "maprow";
    el.innerHTML = `<b>Vol ${esc(m.volume)}</b> <input type="number" step="0.1" min="0" value="${esc(m.start ?? "")}" data-k="start" aria-label="First chapter of volume ${esc(m.volume)}">
      to <input type="number" step="0.1" min="0" value="${esc(m.end ?? "")}" data-k="end" placeholder="open" aria-label="Last chapter of volume ${esc(m.volume)}">
      <button type="button" class="icon-btn" title="Remove volume ${esc(m.volume)}" aria-label="Remove volume ${esc(m.volume)}">${icon("close")}</button>`;
    $$("input", el).forEach(inp => inp.onchange = () => {
      const v = inp.value === "" ? null : +inp.value;
      if (inp.dataset.k === "start" && v == null) { inp.value = m.start; return; }      // a volume needs a first chapter
      m[inp.dataset.k] = v; byHand(); schedulePlan();
    });
    $("button", el).onclick = () => { S.mapping.splice(i, 1); byHand(); renderMap(); schedulePlan(); };
    box.appendChild(el);
  });
  if (!S.mapping?.length) box.innerHTML = `<p class="muted small">No volumes yet. Look the list up, or add volumes yourself.</p>`;
}
$("#mapAdd").onclick = () => {
  S.mapping = S.mapping || [];
  const last = S.mapping[S.mapping.length - 1];
  S.mapping.push({volume: last ? last.volume + 1 : 1, start: last ? Math.floor(last.end ?? last.start) + 1 : 1, end: null});
  byHand(); renderMap(); schedulePlan();
};
$("#mapPaste").onclick = () => {
  $("#mapText").value = (S.mapping || []).map(m => `${m.volume}: ${fmt(m.start)}${m.end != null ? "-" + fmt(m.end) : ""}`).join("\n");
  $("#mapMsg").textContent = "";
  $("#mapDlg").showModal();
};
$("#mapOk").onclick = () => {
  const out = [], bad = [];
  for (const line of $("#mapText").value.split(/\n/)) {
    if (!line.trim()) continue;
    const m = line.match(/^\D*(\d+)\s*[:=\t ,;]\s*(\d+(?:\.\d+)?)(?:\s*(?:-|–|to)\s*(\d+(?:\.\d+)?))?\s*$/i);
    if (m) out.push({volume: +m[1], start: +m[2], end: m[3] ? +m[3] : null}); else bad.push(line.trim());
  }
  if (bad.length) { $("#mapMsg").textContent = `This line isn't a volume: "${bad[0]}". Write it like 2: 6-11`; return; }
  if (!out.length) { $("#mapMsg").textContent = "Add at least one volume."; return; }
  S.mapping = out; byHand();
  $("#mapDlg").close(); renderMap(); doPlan().catch(oops);
};

function stateBody() {
  return {source: S.source, id: S.id, url: S.url, title: S.title, authors: S.authors, cover: S.cover,
          chapters: S.chapters, mapping: S.mapping || [], mapping_source: S.mapping_source,
          overrides: S.overrides, per_volume: S.per_volume, md_id: S.md_id || null,
          mapping_provisional: !!S.mapping_provisional, fixed_guess: !!S.fixed_guess};
}

async function doPlan() {
  if (!S) return;
  const seq = ++planSeq, forSeries = S;
  const p = await api("plan", stateBody());
  if (seq !== planSeq || S !== forSeries) return;       // an older answer, or another series is open now
  planData = p;
  $("#sDir").textContent = p.series_dir;
  const cov = $("#sCover"), th = p.volumes.find(v => v.thumb)?.thumb;
  if (cov.dataset.wait && th) { delete cov.dataset.wait; cov.classList.remove("hidden"); cov.src = fileUrl(th); }
  renderVolumes(); renderChapters(); renderFiles();
}
const replan = () => { if (S && planData) doPlan().catch(() => {}); };

/* ---- volume cards ---- */
let selected = null;            // Set of volume numbers; null = choose for me
let coverStamp = Date.now(), coverVol = null;

const isMade = v => v.cbz_exists && !v.stale;       // a book that got more chapters since is one to make again
function volState(v) {
  const n = v.chapters.length;
  if (!n) return {cls: "", text: (planData?.aside_volumes || []).includes(v.volume) ? "Its folders are left out, see above" : "No chapters yet"};
  if (v.stale) return {cls: "part", text: "Book made, newer chapters to add"};
  if (v.cbz_exists) return {cls: "ok", text: v.trailing || v.missing.length ? "Book made (incomplete)" : "Book made"};
  if (v.downloaded >= n) return {cls: "ready", text: S?.id ? "Downloaded, ready to convert" : "On this computer, ready to convert"};
  if (v.downloaded) return {cls: "part", text: S?.id ? `${v.downloaded} of ${n} chapters downloaded` : `${v.downloaded} of ${n} chapters on this computer`};
  return {cls: "", text: plural(n, "chapter")};
}

function renderVolumes() {
  const vols = planData.volumes;
  if (selected === null) selected = new Set(vols.filter(v => v.chapters.length && !isMade(v)).map(v => v.volume));
  const unc = planData.uncovered || [];
  $("#uncoveredNote").classList.toggle("hidden", !unc.length);
  $("#uncoveredNote").textContent = !unc.length ? "" :
    `${plural(unc.length, "chapter")} (${unc.length > 1 ? `${unc[0]} to ${unc[unc.length - 1]}` : unc[0]}) ${unc.length > 1 ? "are" : "is"} not covered by the volume list: `
    + `the list starts at a later volume, so ${unc.length > 1 ? "they are" : "it is"} in no book. `
    + (CFG?.advanced ? "Add the earlier volumes under Volume map below." : "Turn on Advanced view and add the earlier volumes under Volume map.");
  // folders named like volume folders, with pages straight inside, that couldn't be taken as one whole volume
  const aside = planData.set_aside || [];
  if ($("#countChip")) $("#countChip").textContent = countChip();
  $("#asideNote").classList.toggle("hidden", !aside.length);
  $("#asideNote").textContent = !aside.length ? "" :
    `Left out of every book: ${aside.slice(0, 6).join(", ")}${aside.length > 6 ? ` and ${aside.length - 6} more` : ""}. `
    + "A folder named \"Volume N…\" with pages straight inside is read as one whole volume, and here more than one "
    + "folder, or chapters as well, belong to the same volume. To include them, rename them without \"Volume N\" in front (for example \"Chapter 1\").";
  $("#chapHere").textContent = S?.id ? "Downloaded" : "On this computer";
  const adv = !!CFG?.advanced;
  const done = vols.filter(v => v.cbz_exists).length;
  const counted = vols.filter(v => v.chapters.length || v.cbz_exists).length;      // as the Library card counts them
  $("#volSummary").textContent = counted ? `${Math.min(done, counted)} of ${counted} made into books` : "";
  renderFixedNote();
  const cards = vols.map(v => {
    const st = volState(v), sel = selected.has(v.volume), disabled = !v.chapters.length;
    let range = v.start != null ? `Chapters ${fmt(v.start)} to ${v.end != null ? fmt(v.end) : "the latest"}` :
      (v.chapters.length ? `${esc(v.chapters[0])} to ${esc(v.chapters[v.chapters.length - 1])}` : "");
    const names = v.chapters;
    if (!S.id && names.length) range = names.length > 1 ? `${esc(names[0])} to ${esc(names[names.length - 1])}` : esc(names[0]);
    if (v.flat) range = "The whole volume, as one folder";
    const warn = v.trailing ? "Not in a published volume yet" : v.missing.length ?
      `Missing ${v.missing.length > 1 ? "chapters" : "chapter"} ${v.missing.slice(0, 4).join(", ")}${v.missing.length > 4 ? " and more" : ""}` : "";
    const cov = v.has_cover
      ? `<img class="vcov" src="${esc(coverUrl(S.title, v.volume, coverStamp))}" alt="">
         <button type="button" class="vc-btn vc-x" data-covx="${v.volume}" title="Remove this cover" aria-label="Remove the cover of volume ${v.volume}">${icon("close")}</button>`
      : v.thumb ? `<img class="vcov" src="${esc(fileUrl(v.thumb))}" loading="lazy" alt="">`
      : `<div class="vcov empty">${v.volume}</div>`;
    return `<div class="vcard${sel ? " sel" : ""}${disabled ? " disabled" : ""}" data-vol="${v.volume}">
      <button type="button" class="vc-pick" role="checkbox" aria-checked="${sel}" ${disabled ? "disabled" : ""} aria-label="Volume ${v.volume}, ${esc(st.text)}${warn ? ". " + esc(warn) : ""}"></button>
      <div class="vc-img" data-n="${v.volume}">${cov}
        <button type="button" class="vc-btn vc-cov" data-cov="${v.volume}" title="Use your own cover picture" aria-label="Choose a cover for volume ${v.volume}">${icon("image")}</button>
        <span class="vc-check">${icon("check")}</span>
      </div>
      <div class="vc-body">
        <div class="vc-title">Volume ${v.volume}</div>
        <div class="vc-state ${st.cls}">${esc(st.text)}</div>
        ${warn ? `<div class="vc-warn">${esc(warn)}</div>` : ""}
        ${adv ? `<div class="vc-meta">${range}${v.chapters.length ? `, ${v.downloaded} of ${v.chapters.length} on disk` : ""}</div>
                 <div class="vc-file" title="${esc(v.cbz)}">${esc(v.cbz)}</div>` : ""}
      </div></div>`;
  });
  // Only the tiles that changed are drawn again: the list is read every second or two while a job runs, and
  // drawing all of it each time would load every picture again (and flash the ones that are still loading).
  const grid = $("#volGrid"), old = grid._cards || [];
  if (cards.length && old.length === cards.length && grid.children.length === cards.length) {
    cards.forEach((html, i) => {
      if (html === old[i]) return;
      const was = grid.children[i], at = was.contains(document.activeElement) ? document.activeElement.className : "";
      was.insertAdjacentHTML("afterend", html);
      was.remove();
      if (at) grid.children[i].querySelector("." + at.trim().split(/\s+/).join("."))?.focus({preventScroll: true});
    });
  } else {
    grid.innerHTML = cards.join("") || `<div class="empty-state"><strong>No volumes yet</strong>${adv ? "Look up the volume list below, or add volumes yourself." : "Turn on Advanced view to set up the volumes yourself."}</div>`;
  }
  grid._cards = cards;
  updateStart();
}
// A picture that can't be shown (its folder was just moved by Organize, or the file is gone) becomes the
// numbered tile instead of a broken-image mark. "error" doesn't bubble, so it is caught on the way down.
$("#volGrid").addEventListener("error", e => {
  const img = e.target;
  if (!(img instanceof HTMLImageElement) || !img.classList.contains("vcov")) return;
  const d = document.createElement("div");
  d.className = "vcov empty"; d.textContent = img.closest(".vcard")?.dataset.vol || "";
  img.replaceWith(d);
}, true);
function toggleVolume(card) {
  if (!card || card.classList.contains("disabled")) return;
  const v = +card.dataset.vol;
  selected.has(v) ? selected.delete(v) : selected.add(v);
  renderVolumes();
  $(`.vcard[data-vol="${v}"] .vc-pick`)?.focus({preventScroll: true});
}
$("#volGrid").addEventListener("click", async e => {
  const del = e.target.closest("[data-covx]"), add = e.target.closest("[data-cov]");
  try {
    if (del) {
      await api("cover/remove", {title: S.title, volume: +del.dataset.covx});
      coverStamp = Date.now(); return await doPlan();
    }
  } catch (err) { return oops(err); }
  if (add) { coverVol = +add.dataset.cov; $("#coverFile").value = ""; return $("#coverFile").click(); }
  toggleVolume(e.target.closest(".vcard"));
});
$("#coverFile").onchange = async () => {
  const f = $("#coverFile").files[0];
  if (!f || coverVol == null || !S) return;
  const ext = "." + (f.name.split(".").pop() || "jpg").toLowerCase();
  try {
    await api("cover/upload?" + new URLSearchParams({title: S.title, volume: coverVol, ext}), f, true);
    toast(`Volume ${coverVol} has a new cover. It becomes the first page of the book.`);
  } catch (err) { tell("That picture couldn't be used", err.message); }
  coverStamp = Date.now(); replan();
};
$("#mdCovers").onclick = async () => {
  const vols = [...(selected || [])];
  if (!vols.length) return toast("Select the volumes first.");
  const btn = $("#mdCovers");
  btn.setAttribute("aria-busy", "true"); btn.disabled = true;
  try {
    const r = await api("cover/mangadex", {md_id: S.md_id, title: S.title, volumes: vols});
    const missing = vols.filter(v => !r.available.includes(v)).sort((a, b) => a - b);
    if (missing.length) tell("Some covers weren't found", `MangaDex has no cover for ${missing.length > 1 ? "volumes" : "volume"} ${missing.join(", ")}. You can add your own with the picture button on a volume.`);
    else toast("Covers added.");
  } catch (err) { oops(err); }
  finally { btn.removeAttribute("aria-busy"); btn.disabled = false; coverStamp = Date.now(); replan(); }
};
const pickVolumes = test => { if (!planData) return; selected = new Set(planData.volumes.filter(test).map(v => v.volume)); renderVolumes(); };
$("#selAll").onclick = () => pickVolumes(v => v.chapters.length);
$("#selTodo").onclick = () => pickVolumes(v => v.chapters.length && !isMade(v));
$("#selNone").onclick = () => pickVolumes(() => false);

/* ---- chapters and books ---- */
function renderChapters() {
  $("#chapCount").textContent = S.chapters.length;
  const pr = S.progress || {}, done = pr.read || [];
  $("#chapTable tbody").innerHTML = S.chapters.map(c => {
    const v = planData.assignment[c.name], loc = planData.local[c.name], here = loc !== undefined;
    const mark = pr.chapter === c.name && !done.includes(c.name) ? `<span class="small st-warn">Page ${(+pr.page || 0) + 1} of ${+pr.pages || 0}</span>`
      : done.includes(c.name) ? `<span class="small st-ok">Finished</span>` : "";
    return `<tr><td>${esc(c.name)}</td><td>${v != null ? esc(v) : '<span class="muted">None</span>'}</td>
      <td class="adv-only"><input class="num" type="number" min="1" data-ch="${esc(c.name)}" value="${esc(S.overrides[c.name] ?? "")}" placeholder="Auto" aria-label="Volume for ${esc(c.name)}"></td>
      <td>${here ? `<span class="st-ok">Yes</span>${loc ? ` <span class="muted small">${esc(loc)}</span>` : ""}`
        : planData.in_books?.[c.name] ? `<span class="muted" title="${esc(planData.in_books[c.name])}">In a book</span>` : `<span class="muted">No</span>`}</td>
      <td>${here ? `<button type="button" class="outline secondary small-btn" data-read="${esc(c.name)}" aria-label="Read ${esc(c.name)}">Read</button> ${mark}` : ""}</td></tr>`;
  }).join("") || `<tr><td colspan="5" class="muted">No chapters.</td></tr>`;
  const any = Object.keys(planData.local_paths || {}).length;
  $("#readBtn").classList.toggle("hidden", !any);
  const lp = planData.local_paths || {}, finished = done.includes(pr.chapter);
  $("#readBtn").textContent = !pr.chapter || !lp[pr.chapter] ? "Read"
    : !finished ? `Continue ${pr.chapter}`
    : S.chapters.some(c => lp[c.name] && !done.includes(c.name)) ? "Read next chapter" : "Read again";
}
$("#chapTable").addEventListener("change", e => {
  const inp = e.target.closest("input[data-ch]");
  if (!inp) return;
  const n = parseInt(inp.value, 10);
  if (inp.value.trim() === "" || !(n >= 1)) { delete S.overrides[inp.dataset.ch]; inp.value = ""; } else S.overrides[inp.dataset.ch] = n;
  doPlan().catch(oops);
});
$("#chapTable").addEventListener("click", e => {
  const b = e.target.closest("[data-read]");
  if (b) openReader(b.dataset.read);
});
function renderFiles() {
  const books = planData.books || [];
  $("#filesCount").textContent = books.length;
  $("#filesList").innerHTML = books.length ? books.map(b => `<div class="file-row"><span>${esc(b)}</span>
      <span class="row">${/\.cbz$/i.test(b) ? `<button type="button" class="outline secondary small-btn" data-meta="${esc(b)}">Edit info</button>` : ""}
      <button type="button" class="outline secondary small-btn" data-reveal="${esc(b)}">Show in folder</button></span></div>`).join("")
    : `<p class="muted small">No books yet. Converted volumes appear here.</p>`;
}
$("#filesList").addEventListener("click", e => {
  const sep = planData.series_dir.includes("\\") ? "\\" : "/";
  const r = e.target.closest("[data-reveal]"), m = e.target.closest("[data-meta]");
  if (r) openPath(planData.series_dir + sep + r.dataset.reveal, true);
  if (m) openMeta(planData.series_dir + sep + m.dataset.meta);
});

/* ---- run ---- */
const STEPS = ["download", "organize", "convert"];
const STEP_NAMES = {download: "Download", organize: "Organize", convert: "Convert", check: "Check"};
let picked = new Set(STEPS);
const renderSteps = () => updateStart();
$$(".stepbtn").forEach(b => b.onclick = () => {
  // steps run Download, Organize, Convert: the first or last can be left out, never the middle one alone
  const i = STEPS.indexOf(b.dataset.step);
  const idx = STEPS.map((s, k) => picked.has(s) ? k : -1).filter(k => k >= 0);
  const lo = Math.min(...idx), hi = Math.max(...idx);
  if (picked.has(b.dataset.step)) {
    if (i === lo || i === hi) picked.delete(b.dataset.step);
    else STEPS.slice(0, i + 1).forEach(s => picked.delete(s));
  } else if (!idx.length) picked.add(b.dataset.step);
  else STEPS.slice(Math.min(i, lo), Math.max(i, hi) + 1).forEach(s => picked.add(s));
  renderSteps();
});
function currentSteps() {
  // a series that is only on this computer has nothing to download
  if (CFG?.advanced) return STEPS.filter(s => picked.has(s) && (s !== "download" || S?.id));
  return S?.id ? [...STEPS] : ["organize", "convert"];     // simple view: do whatever is needed
}
let starting = false, lastJobs = [];
// Volumes of the open series that a running or waiting job is already working on (a job without a list: all).
function busyVolumes() {
  const mine = lastJobs.filter(j => (j.status === "running" || j.status === "queued") && S && j.series === S.title
    && (j.steps || []).some(s => STEPS.includes(s)));
  return v => mine.some(j => !j.volumes || j.volumes.includes(v));
}
function updateStart() {
  const busy = busyVolumes();
  const chosen = selected ? selected.size : 0;
  const inJob = selected ? [...selected].filter(busy).length : 0;
  const n = chosen - inJob;            // what a click would start: the chosen volumes that aren't in Activity already
  const steps = currentSteps();
  const btn = $("#startBtn");
  const local = !S?.id;                // only on this computer: nothing is downloaded, books are made
  $$(".stepbtn").forEach(b => {
    const off = b.dataset.step === "download" && local, on = steps.includes(b.dataset.step);
    b.classList.toggle("on", on); b.setAttribute("aria-pressed", String(on));
    b.disabled = off; b.title = off ? "Find this series on a site to download chapters" : "";
  });
  // every step there is to do (all of them, in the simple view) reads the same in both views
  const whole = !CFG?.advanced || steps.length === (local ? 2 : 3);
  const verb = whole ? (local ? "Make" : "Get") : steps.map(s => STEP_NAMES[s]).join(" and ").replace(/ and (\w)/g, (m, c) => " and " + c.toLowerCase());
  const vols = planData?.volumes.filter(v => selected?.has(v.volume) && !busy(v.volume)) || [];
  const need = v => S?.id ? Math.max(0, v.chapters.length - v.downloaded - (v.in_book || 0)) : 0;
  const toGet = vols.reduce((a, v) => a + need(v), 0);
  // a finished book with nothing new coming is skipped by the run (unless Replace existing books is on)
  const skips = steps.includes("convert") && !replaceOn()
    ? vols.filter(v => isMade(v) && !(need(v) && steps.includes("download"))).length : 0;
  const made = vols.filter(isMade).length, todo = n - skips;
  const nothing = n && !todo;
  const allBusy = chosen > 0 && !n;
  const again = made === n && n > 0 && steps.includes("convert") && replaceOn();   // Replace existing books
  stepHint();
  btn.disabled = starting || !n || !steps.length || !!nothing;
  btn.textContent = !steps.length ? "Choose a step" : !chosen ? "Select volumes" : allBusy ? "In Activity" : nothing ? "Already made"
    : `${verb} ${plural(todo, whole && local ? "book" : "volume")}`;
  btn.title = allBusy ? "" : nothing ? (CFG?.advanced ? "Turn on Replace existing books to make them again" : "")
    : [skips ? `${plural(skips, "book")} already made: left as ${skips > 1 ? "they are" : "it is"}` : "",
       inJob ? `${plural(inJob, "volume")} already in Activity: left out` : ""].filter(Boolean).join(". ");
  // every chapter that is here already sits in a Volume folder: nothing is left to group
  const inFolders = vols.every(v => v.chapters.every(c => !(c in (planData.local_paths || {})) || planData.local?.[c]));
  $("#selInfo").textContent = !chosen ? "Select the volumes you want." :
    allBusy ? "Already being made. Follow it in Activity." :
    again && !toGet ? `${n > 1 ? "These books" : "This book"} will be made again, replacing what's there.` :
    toGet ? `${plural(toGet, "chapter")} to download, then made into ${plural(todo, "book")}.` :
    made === n ? `${n > 1 ? "These books are" : "This book is"} already made. Nothing to do unless chapters were added.`
    : local ? (inFolders ? `${todo > 1 ? "These volumes" : "This volume"} will be made into ${todo > 1 ? "books" : "a book"}.`
      : `These chapters will be grouped into Volume folders and made into ${todo > 1 ? "books" : "a book"}.`)
    : `Already downloaded. ${todo > 1 ? "These will be made into books" : "This will be made into a book"}.`;
}
$("#overwrite").onchange = updateStart;
$("#startBtn").onclick = async () => {
  if (starting || !S || !planData) return;
  const actions = currentSteps();
  if (!S.title) return tell("Give the series a title first", "The title names its folder and its books.");
  if (actions.includes("download") && !S.id) return tell("This series is only on this computer", "To download chapters, find it on a site first.");
  starting = true; updateStart();
  try {
    // Opened from the Library without the internet: get the site's latest chapter list before downloading,
    // or look the series up once if it was never set up here (for its authors and volume list).
    if (S.offline && S.id && (actions.includes("download") || !S.configured)) {
      toast("Getting the latest chapter list from the site");
      await goOnline();
      if (!S || S.offline || !planData) return;      // the site couldn't be reached: the page says why
    }
    if (actions.includes("convert") && !CFG?.kcc_status?.ok)
      return tell("The converter isn't working", [CFG?.kcc_status?.detail, "Check Settings."].filter(Boolean).join(" "));
    // Volume info wasn't found and nobody chose "N per volume": say so once before folders and books are made that way
    if (S.fixed_guess && !CFG?.advanced && actions.some(a => a !== "download")) {
      const per = fixedPer();
      if (!await ask(`Group chapters ${per} per volume?`,
        `Volume info wasn't found for this series, so these volumes are a guess: ${per} chapters each. Volume folders and books are made that way. `
        + `You can change it in Advanced view, or ${otherSite()} first.`, `Use ${per} per volume`, "Cancel")) return;
      S.fixed_guess = false; renderFixedNote();
    }
    const busy = busyVolumes();
    const vols = [...selected].filter(v => !busy(v)).sort((a, b) => a - b);
    if (!vols.length) return;
    const chapters = actions.includes("download") ? S.chapters.filter(c => vols.includes(planData.assignment[c.name])).map(c => c.name) : [];
    await api("run", {state: stateBody(), actions, volumes: vols, chapters, overwrite: replaceOn()});
    openActivity();
    toast("Started. Follow it in Activity.");
    pollJobs();
  } catch (err) { tell("That couldn't be started", err.message); }
  finally { starting = false; if (S && planData) updateStart(); }
};

/* ---------------- reader (reader.js) ---------------- */
function readerClosed(folder, progress) {
  if (S && seriesFolder() === folder) { S.progress = progress; if (planData) renderChapters(); }
  if (onTab("library")) return loadLibrary();      // the reader waits for this, then puts the keyboard back
}
const openReader = name => Reader.open(seriesFolder(), name || null, readerClosed);
$("#readBtn").onclick = () => openReader();

/* ---------------- activity ---------------- */
let jobsSig = "", jobsDrawn = "";
const isActive = j => j.status === "running" || j.status === "queued";
function jobHtml(j) {
  const running = j.status === "running", last = j.lines[j.lines.length - 1] || "";
  const val = j.total ? j.done : (j.status === "done" ? 1 : 0);
  const counter = running && j.total ? `${j.done} of ${j.total} ${esc(j.unit || "")}` : "";
  const cur = (j.steps || []).indexOf(j.step);
  const steps = (j.steps || []).map((s, idx) => {
    const cls = j.status === "done" || (running && cur > idx) ? "past" : (running && s === j.step ? "now" : "");
    return `<span class="step ${cls}">${STEP_NAMES[s] || esc(s)}</span>`;
  }).join("");
  const state = running ? ({download: "Downloading", organize: "Organizing", convert: "Converting", check: "Checking"}[j.step] || "Working") :
    {queued: "Waiting", done: "Done", error: "Failed", cancelled: "Cancelled"}[j.status] || j.status;
  const dir = j.status === "done" && (j.out_dirs || [])[0];
  const many = (j.steps || []).length > 1;
  return `<div class="job ${esc(j.status)}">
    <div class="jt">${esc(j.series || j.title)}</div>
    <div class="js"><span>${j.series ? esc(j.title) : ""}</span><span class="state">${esc(state)}</span></div>
    ${isActive(j) || j.status === "done" ? `<progress ${running && !j.total ? "" : `value="${val}" max="${j.total || 1}"`}></progress>` : ""}
    ${many || counter ? `<div class="js"><span class="steps">${many ? steps : ""}</span><span>${counter}</span></div>` : ""}
    <div class="jl" title="${esc(last)}">${esc(last || (j.status === "queued" ? "Starts when the one before it finishes" : ""))}</div>
    ${!isActive(j) && (j.skipped || []).length ? `<div class="jl jskip">Skipped: book already made (${esc(j.skipped.length > 4 ? plural(j.skipped.length, "volume") : j.skipped.map(v => "v" + String(v).padStart(2, "0")).join(", "))})</div>` : ""}
    <div class="jb">
      <button type="button" class="outline secondary small-btn" data-log="${j.id}">Details</button>
      ${dir ? `<button type="button" class="outline secondary small-btn" data-jdir="${esc(dir)}">Open folder</button>` : ""}
      ${isActive(j) ? `<button type="button" class="outline secondary small-btn" data-cancel="${j.id}">Cancel</button>` : ""}
    </div></div>`;
}
let jobsTimer = 0, jobsBusy = false;
async function pollJobs() {
  try { await readJobs(); }
  finally {                 // every 1.5 s while something runs; seldom when idle or out of sight
    clearTimeout(jobsTimer);
    jobsTimer = setTimeout(pollJobs, document.hidden ? 15000 : jobsBusy ? 1500 : 5000);
  }
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) pollJobs(); });
async function readJobs() {
  let jobs;
  try { jobs = await api("jobs"); } catch (e) { return; }      // the app is closing
  const active = jobs.filter(isActive).length;
  jobsBusy = active > 0;
  lastJobs = jobs;
  const failed = jobs.filter(j => j.status === "error").length;
  $("#jobsSummary").textContent = !jobs.length ? "Nothing running" : active ? `${active} running or waiting` : failed ? `${failed} failed` : "All done";
  $("#activityBadge").textContent = active;
  $("#activityBadge").classList.toggle("hidden", !active);
  $("#jobsClear").classList.toggle("hidden", !jobs.some(j => !isActive(j)));
  const order = {running: 0, queued: 1};
  jobs.sort((a, b) => (order[a.status] ?? 2) - (order[b.status] ?? 2) || b.id - a.id);
  // draw again only when something changed, so a click on a button is never lost to a redraw
  const drawn = JSON.stringify(jobs.map(j => [j.id, j.status, j.step, j.done, j.total, j.lines[j.lines.length - 1], (j.skipped || []).length]));
  if (drawn !== jobsDrawn) {
    jobsDrawn = drawn;
    $("#jobList").innerHTML = jobs.length ? jobs.map(jobHtml).join("") : `<p class="empty muted">Downloads and conversions appear here.</p>`;
  }
  const sig = jobs.map(j => j.id + j.status + j.done).join();
  if (sig !== jobsSig) {
    const finished = jobsSig && jobs.some(j => !isActive(j));
    jobsSig = sig;
    if (S && planData) updateStart();          // a job began or ended: its volumes are (no longer) spoken for
    replan();
    if (finished && onTab("library") && !Reader.isOpen()) loadLibrary();
  }
}
$("#jobList").addEventListener("click", e => {
  const c = e.target.closest("[data-cancel]"), l = e.target.closest("[data-log]"), d = e.target.closest("[data-jdir]");
  if (c) { c.disabled = true; c.textContent = "Cancelling"; api("cancel", {id: +c.dataset.cancel}).then(pollJobs).catch(oops); }
  if (l) showLog(+l.dataset.log);
  if (d) openPath(d.dataset.jdir);
});
pollJobs();
let logFor = null;
// the list is drawn again while Details is open, so the button that opened it is gone: find its successor
$("#logDlg").addEventListener("close", () => setTimeout(() => $(`#jobList [data-log="${logFor}"]`)?.focus(), 0));
async function showLog(id) {
  try {
    logFor = id;
    const j = await api("job?id=" + id);
    $("#logTitle").textContent = j.series ? `${j.series}: ${j.title}` : j.title;
    $("#logPre").textContent = j.lines.join("\n") || "Nothing yet.";
    $("#logDlg").showModal();
    $("#logPre").scrollTop = $("#logPre").scrollHeight;
  } catch (err) { oops(err); }
}

/* ---------------- library ---------------- */
let LIB = null, libSeq = 0;
async function loadLibrary() {
  const seq = ++libSeq;
  try {
    const rows = await api("library");
    if (seq !== libSeq) return;
    LIB = rows;
  } catch (err) {
    if (seq !== libSeq) return;
    if (!LIB) $("#libCards").innerHTML = `<div class="empty-state"><strong>The library couldn't be read</strong>${esc(err.message)}</div>`;
    return false;
  }
  $("#libPath").textContent = CFG?.library || "";
  renderLibrary();
  return true;
}
const fmtSize = b => !b ? "" : b >= 1e9 ? (b / 1e9).toFixed(1) + " GB" : Math.max(1, Math.round(b / 1e6)) + " MB";
function ago(t) {
  if (!t) return "";
  const s = Date.now() / 1000 - t;
  return s < 120 ? "just now" : s < 3600 ? plural(Math.round(s / 60), "minute") + " ago" : s < 86400 ? plural(Math.round(s / 3600), "hour") + " ago" : plural(Math.round(s / 86400), "day") + " ago";
}
const stateOf = r => r.status?.state || "unknown";
const readCount = r => Math.min(r.chapters, (r.reading?.read || []).length);
const isReading = r => !!r.reading?.chapter && readCount(r) < r.chapters;
const finishedLast = r => (r.reading?.read || []).includes(r.reading?.chapter);     // the reader opens the next one
const SORTS = {
  title: (a, b) => a.title.localeCompare(b.title, undefined, {numeric: true, sensitivity: "base"}),
  read: (a, b) => (b.reading?.at || 0) - (a.reading?.at || 0),
  new: (a, b) => (b.latest?.new || 0) - (a.latest?.new || 0),
  author: (a, b) => (!a.authors) - (!b.authors) || a.authors.localeCompare(b.authors, undefined, {sensitivity: "base"}),
  size: (a, b) => (b.status?.size || 0) - (a.status?.size || 0),
};
const libCover = r => r.cover ? imgUrl(r.cover, r.source) : r.local_cover ? coverUrl(r.folder, 1) : r.thumb ? fileUrl(r.thumb) : "";
const volsText = st => st.total ? `${st.books} of ${plural(st.total, "volume")}` : st.books ? plural(st.books, "book") : "No books yet";
const chipsHtml = st => (st.chips || []).map(c => `<span class="lchip ${esc(c.kind)}" title="${esc(c.title || "")}">${esc(c.text)}</span>`).join("");
function readButton(r, cls) {
  if (!r.chapters) return "";
  const cont = isReading(r);
  const say = cont ? (finishedLast(r) ? "Read the next chapter of" : `Continue ${r.reading.chapter} of`) : readCount(r) ? "Read again:" : "Read";
  return `<button type="button" class="small-btn ${cls} ${cont ? "" : "outline secondary"}" data-readf="${esc(r.folder)}" aria-label="${esc(`${say} ${r.title}`)}" title="${cont && !finishedLast(r) ? esc(`${r.reading.chapter}, page ${(+r.reading.page || 0) + 1}`) : ""}">${cont ? (finishedLast(r) ? "Read next chapter" : `Continue ${esc(r.reading.chapter)}`) : readCount(r) ? "Read again" : "Read"}</button>`;
}
function renderLibrary() {
  if (!LIB) return;
  const f = $("#libFilter").value.trim().toLowerCase(), show = $("#libShow").value, list = store.get("lib-view", "grid") === "list";
  // authors, for the filter
  const authors = [...new Set(LIB.map(r => r.authors).filter(Boolean))].sort((a, b) => a.localeCompare(b));
  const sel = $("#libAuthor"), want = authors.includes(sel.value) ? sel.value : "";
  sel.innerHTML = `<option value="">All authors</option>` + authors.map(a => `<option>${esc(a)}</option>`).join("");
  sel.value = want;
  const author = CFG?.advanced ? want : "";
  const rows = LIB.filter(r => (!f || r.title.toLowerCase().includes(f) || r.folder.toLowerCase().includes(f) || r.authors.toLowerCase().includes(f))
    && (!author || r.authors === author)
    && (!show || (show === "reading" ? isReading(r) : show === "new" ? !!r.latest?.new : stateOf(r) === show)));
  rows.sort((a, b) => SORTS[$("#libSort").value](a, b) || SORTS.title(a, b));

  const newTotal = LIB.filter(r => r.latest?.new).length, count = k => LIB.filter(r => stateOf(r) === k).length;
  $("#newBadge").textContent = newTotal; $("#newBadge").classList.toggle("hidden", !newTotal);
  $('.navlist a[data-tab="library"]').setAttribute("aria-label", newTotal ? `Library, ${newTotal} series with new chapters` : "Library");
  const books = LIB.reduce((a, r) => a + (r.status?.books || 0), 0), size = LIB.reduce((a, r) => a + (r.status?.size || 0), 0);
  $("#libSummary").textContent = LIB.length ? [plural(LIB.length, "series", "series"),
    `${plural(books, "book")}${size ? " (" + fmtSize(size) + ")" : ""}`,
    newTotal ? `${newTotal} with new chapters` : "", count("attention") ? `${count("attention")} need attention` : ""].filter(Boolean).join(", ") : "";
  $("#libTools").classList.toggle("hidden", !LIB.length);
  $("#libCheck").classList.toggle("hidden", !LIB.some(r => r.linked));
  $("#libGridBtn").setAttribute("aria-pressed", String(!list)); $("#libListBtn").setAttribute("aria-pressed", String(list));

  const box = $("#libCards");
  box.className = list && rows.length ? "lib-list" : "lib-grid";
  if (!rows.length) {
    box.innerHTML = LIB.length
      ? `<div class="empty-state"><strong>Nothing matches</strong>No series fits this filter.<div class="row"><button type="button" class="outline secondary" data-lib="clear">Clear filter</button></div></div>`
      : CFG && !CFG.library_exists
      ? `<div class="empty-state"><strong>Your manga folder isn't there</strong><span class="mono">${esc(CFG.library)}</span> doesn't exist. Choose another folder, or search for a series and it's created for you.
          <div class="row"><button type="button" data-lib="settings">Choose a folder</button><button type="button" class="outline secondary" data-lib="search">Find a series</button></div></div>`
      : `<div class="empty-state"><strong>Your library is empty</strong>Search for a series to download, or put folders of chapters in <span class="mono">${esc(CFG?.library || "")}</span>.
          <div class="row"><button type="button" data-lib="search">Find a series</button><button type="button" class="outline secondary" data-lib="convert">Convert files</button></div></div>`;
    return;
  }
  const site = r => r.linked ? srcName(r.source) + (r.latest?.checked ? `, checked ${ago(r.latest.checked)}` : "") : "Only on this computer";
  if (list) {
    box.innerHTML = `<div class="tablewrap"><table class="lib-table"><thead><tr><th></th><th>Title</th><th>Read</th><th>Books</th><th class="lt-hide">Status</th><th class="num lt-hide">Size</th><th></th></tr></thead><tbody>${rows.map(r => {
      const st = r.status || {};
      return `<tr class="lrow" data-folder="${esc(r.folder)}" tabindex="0" aria-label="Open ${esc(r.title)}">
        <td class="lt-cover">${coverImg(libCover(r), r.title.slice(0, 1))}</td>
        <td class="lt-title">${esc(r.title)}<small>${esc(r.authors || site(r))}</small></td>
        <td class="num">${r.chapters ? `${readCount(r)} of ${r.chapters}` : ""}</td>
        <td class="nw">${esc(volsText(st))}</td>
        <td class="lt-hide"><div class="lc-chips">${chipsHtml(st)}</div></td>
        <td class="num lt-hide">${fmtSize(st.size)}</td>
        <td class="lt-act">${readButton(r, "")}</td></tr>`;
    }).join("")}</tbody></table></div>`;
    return;
  }
  box.innerHTML = rows.map(r => {
    const st = r.status || {}, pct = r.chapters ? readCount(r) / r.chapters * 100 : 0;
    return `<div class="lcard" data-folder="${esc(r.folder)}" tabindex="0" role="group" aria-label="${esc(r.title)}: open its page">
      <div class="lc-img">${coverImg(libCover(r), r.title.slice(0, 1))}
        ${+r.latest?.new ? `<span class="lc-new">${esc(+r.latest.new)} new</span>` : ""}
        ${pct ? `<div class="lc-bar" title="${readCount(r)} of ${r.chapters} chapters read"><i style="width:${pct}%"></i></div>` : ""}</div>
      <div class="lc-body"><div class="lc-title" title="${esc(r.title)}">${esc(r.title)}</div>
        ${r.authors ? `<div class="lc-meta lc-author">${esc(r.authors)}</div>` : ""}
        <div class="lc-meta">${esc(volsText(st))}${st.size ? ", " + fmtSize(st.size) : ""}</div>
        <div class="lc-chips">${chipsHtml(st)}</div>
        <div class="lc-meta adv-only">${esc(site(r))}</div>
        <span class="lc-spacer"></span>
        ${readButton(r, "lc-read")}</div>
    </div>`;
  }).join("");
}
$("#libCards").addEventListener("click", e => {
  const act = e.target.closest("[data-lib]"), read = e.target.closest("[data-readf]"), card = e.target.closest("[data-folder]");
  if (act) {
    if (act.dataset.lib === "clear") { $("#libFilter").value = ""; $("#libShow").value = ""; $("#libAuthor").value = ""; return renderLibrary(); }
    if (act.dataset.lib === "search") { showTab("home"); return $("#q").focus(); }
    return showTab(act.dataset.lib);
  }
  if (read) return Reader.open(read.dataset.readf, null, readerClosed);
  if (card) openSeries({folder: card.dataset.folder});
});
$("#libCards").addEventListener("keydown", e => {
  if ((e.key === "Enter" || e.key === " ") && e.target.matches("[data-folder]")) { e.preventDefault(); openSeries({folder: e.target.dataset.folder}); }
});
$("#libFilter").oninput = renderLibrary;
$("#libShow").onchange = renderLibrary;
$("#libAuthor").onchange = renderLibrary;
$("#libSort").value = store.get("lib-sort", "title");
if (!$("#libSort").value) $("#libSort").value = "title";
$("#libSort").onchange = () => { store.set("lib-sort", $("#libSort").value); renderLibrary(); };
$("#libGridBtn").onclick = () => { store.set("lib-view", "grid"); renderLibrary(); };
$("#libListBtn").onclick = () => { store.set("lib-view", "list"); renderLibrary(); };
// Show a busy state on a button (or link) from click to finish; a second click while busy does nothing.
async function whileBusy(el, label, work) {
  if (!el || el.getAttribute("aria-busy") === "true") return;
  const was = el.textContent;
  el.setAttribute("aria-busy", "true");
  el.setAttribute("aria-disabled", "true");
  if (el.tagName === "BUTTON") el.disabled = true;
  el.textContent = label;
  try { return await work(); }
  finally {
    el.removeAttribute("aria-busy");
    el.removeAttribute("aria-disabled");
    if (el.tagName === "BUTTON") el.disabled = false;
    el.textContent = was;
  }
}
$("#libRefresh").onclick = () => whileBusy($("#libRefresh"), "Refreshing\u2026", () => loadLibrary().then(ok => {
  if (ok) toast("Library refreshed.");
  else if (ok === false && LIB) toast("The library couldn't be read just now. This is the list from before.");
}));
$("#libCheck").onclick = () => whileBusy($("#libCheck"), "Checking\u2026", async () => {
  try { await api("updates", {}); openActivity(); toast("Checking every series for new chapters"); pollJobs(); }
  catch (err) { oops(err); }
});

/* ---------------- converter options (built from the converter's own option list) ---------------- */
function kccField(o, val) {
  const id = "k_" + o.dest;
  const help = o.help ? ` title="${esc(o.help)}"` : "";
  if (o.type === "bool")
    return `<label class="kopt kbool"${help}><input type="checkbox" role="switch" id="${id}" data-kcc="${esc(o.dest)}" ${val ? "checked" : ""}> ${esc(o.label)}</label>`;
  if (o.type === "choice") {
    let opts = "", grp = null;
    for (const c of o.choices) {
      if (c.group && c.group !== grp) { opts += (grp ? "</optgroup>" : "") + `<optgroup label="${esc(c.group)}">`; grp = c.group; }
      opts += `<option value="${esc(c.value)}" ${String(c.value) === String(val) ? "selected" : ""}>${esc(c.label)}</option>`;
    }
    if (grp) opts += "</optgroup>";
    return `<label class="kopt"${help}>${esc(o.label)}<select id="${id}" data-kcc="${esc(o.dest)}" data-t="${typeof o.choices[0].value}">${opts}</select></label>`;
  }
  const step = o.type === "float" ? "0.05" : "1";
  return `<label class="kopt"${help}>${esc(o.label)}<input id="${id}" type="${o.type === "str" ? "text" : "number"}" step="${step}"
     data-kcc="${esc(o.dest)}" data-t="${esc(o.type)}" value="${esc(val ?? "")}" placeholder="${esc(o.default ?? "Default")}"></label>`;
}
const kccOptions = () => (KSCHEMA?.groups || []).flatMap(g => g.options);
function renderKcc() {
  if (!KSCHEMA || !CFG) return;
  const v = CFG.kcc_opts || {};
  $("#kccSimple").innerHTML = kccOptions().filter(o => o.simple).map(o => kccField(o, v[o.dest] ?? o.default)).join("");
  $("#kccAll").innerHTML = KSCHEMA.groups.map(g => {
    const opts = g.options.filter(o => !o.simple);
    if (!opts.length) return "";
    const bools = opts.filter(o => o.type === "bool"), rest = opts.filter(o => o.type !== "bool");
    return `<fieldset class="kgroup"><legend>${esc(g.name)}</legend>
      ${rest.length ? `<div class="kcc-grid">${rest.map(o => kccField(o, v[o.dest] ?? o.default)).join("")}</div>` : ""}
      ${bools.length ? `<div class="kcc-bools">${bools.map(o => kccField(o, v[o.dest] ?? o.default)).join("")}</div>` : ""}</fieldset>`;
  }).join("");
}
document.addEventListener("change", async e => {
  const el = e.target.closest("[data-kcc]");
  if (!el) return;
  let val = el.type === "checkbox" ? el.checked : el.value;
  if (el.dataset.t === "number" || el.dataset.t === "int") val = val === "" ? null : parseInt(val, 10);
  else if (el.dataset.t === "float") val = val === "" ? null : parseFloat(val);
  if (typeof val === "number" && isNaN(val)) val = null;
  const patch = {[el.dataset.kcc]: val};
  if (el.dataset.kcc === "white_borders" && val) patch.black_borders = false;      // one border colour at a time
  if (el.dataset.kcc === "black_borders" && val) patch.white_borders = false;
  try { await saveSettings({kcc_opts: patch}); } catch (err) { oops(err); }
  renderKcc(); renderConvertSummary(); namePreview(); replan();
});
$("#kccReset").onclick = async () => {
  if (!await ask("Reset the converter options?", "Every converter option goes back to how it was when the app was installed. Your device and book format are reset too.", "Reset", "Cancel")) return;
  const off = {};
  kccOptions().forEach(o => off[o.dest] = o.default);
  try { await saveSettings({kcc_opts: {...off, ...KSCHEMA.defaults}}); toast("Converter options reset."); } catch (err) { oops(err); }
  renderKcc(); renderConvertSummary(); replan();
};
function renderKccPill() {
  const st = CFG?.kcc_status || {};
  $("#kccPill").textContent = st.ok ? "Converter ready" : "Converter problem";
  $("#kccPill").className = "pill " + (st.ok ? "ok" : "bad");
  $("#kccPill").setAttribute("aria-label", $("#kccPill").textContent);
  $("#kccPill").title = st.ok ? `Kindle Comic Converter ${st.version || ""}`.trim() : (st.detail || "");
}

/* ---------------- settings ---------------- */
function fillSettings() {
  if (!CFG) return;
  for (const el of $$("[data-set]")) {
    if (el === document.activeElement && el.type !== "checkbox" && el.tagName !== "SELECT") continue;   // don't overwrite what's being typed
    const v = CFG[el.dataset.set];
    if (el.type === "checkbox") el.checked = !!v; else el.value = v ?? "";
  }
  renderKcc();
  const st = CFG.kcc_status || {};
  $("#toolStatus").innerHTML = `Converter: <b class="${st.ok ? "st-ok" : "st-bad"}">${esc(st.detail || (st.ok ? "ready" : "not working"))}</b>. KindleGen, needed for MOBI and AZW3 books: ${
    st.kindlegen ? '<b class="st-ok">found</b>'
    : bookExt() === ".azw3" ? '<span class="st-warn">not found. Install Kindle Previewer 3 to make those formats.</span>'
    : '<span class="muted">not installed (only those two formats need it).</span>'}`;
  $("#libMissing").classList.toggle("hidden", CFG.library_exists !== false);
  renderAbout(); namePreview();
}
const EXAMPLE = {title: "Witch Hat Atelier", authors: "Kamome Shirahama", volume: "3", volume2: "03", volume3: "003", suffix: ""};
const fillName = t => String(t || "").replace(/\{(\w+)\}/g, (m, k) => k in EXAMPLE ? EXAMPLE[k] : m).replace(/\s+-\s*$/, "").trim();
function bookExt() {
  const f = String(CFG?.kcc_opts?.format || "").toUpperCase();
  return f.startsWith("CBZ") ? ".cbz" : f.startsWith("EPUB") ? ".epub" : f.startsWith("PDF") ? ".pdf" : f.startsWith("MOBI") ? ".azw3" : f.startsWith("KFX") ? ".kpf" : "";
}
function namePreview() {
  const t = $("[data-set=filename_template]").value || "";
  $("#namePreview").textContent = (fillName(t) || "Volume 3") + bookExt();
}
let setTimer = null, setEl = null;
document.addEventListener("input", e => {
  const el = e.target.closest("[data-set]");
  if (!el || el.type === "checkbox" || el.tagName === "SELECT") return;
  if (el.dataset.set === "filename_template") namePreview();
  if (setEl && setEl !== el) { clearTimeout(setTimer); saveOne(setEl); }      // moved to another box: save the first one now
  clearTimeout(setTimer); setEl = el;
  setTimer = setTimeout(() => { setEl = null; saveOne(el); }, 700);
});
document.addEventListener("change", e => {
  const el = e.target.closest("[data-set]");
  if (el) { if (setEl === el) { clearTimeout(setTimer); setEl = null; } saveOne(el); }
});
async function saveOne(el) {
  const key = el.dataset.set;
  let v = el.type === "checkbox" ? el.checked : el.value;
  if (el.type === "number") {
    if (v === "" || isNaN(+v)) { el.value = CFG[key] ?? ""; return; }     // an empty number box keeps the saved value
    v = +v;
  }
  if (typeof v === "string") v = v.trim();
  if (key === "library" && !v) { el.value = CFG.library; return; }
  if (CFG[key] === v) return;
  try { await saveSettings({[key]: v}); } catch (err) { if (key === "kcc_path") el.value = CFG.kcc_path || ""; return oops(err); }
  if (el.type === "number" && el !== document.activeElement) el.value = CFG[key];   // shows the value as it was saved (kept within limits)
  $("#libMissing").classList.toggle("hidden", CFG.library_exists !== false);
  if (key === "advanced") advancedChanged();
  if (key === "library") { LIB = null; if (onTab("library")) loadLibrary(); }
  if (["filename_template", "volume_folder_template", "include_trailing", "library"].includes(key)) replan();
}
$$("[data-browse]").forEach(b => b.onclick = async () => {
  const p = await pickPaths("folder", false, null, "Manga folder").catch(oops);
  if (p?.length) { const inp = $(`[data-set="${b.dataset.browse}"]`); inp.value = p[0]; saveOne(inp); }
});
$$("[data-browse-file]").forEach(b => b.onclick = async () => {
  const p = await pickPaths("file", false, null, "KCC program (kcc-c2e)").catch(oops);
  if (p?.length) { const inp = $(`[data-set="${b.dataset.browseFile}"]`); inp.value = p[0]; saveOne(inp); }
});
$("#showNotices").onclick = async () => {
  try {
    const r = await api("notices");
    $("#noticePre").textContent = [r.license, r.notices].filter(Boolean).join("\n\n" + "-".repeat(60) + "\n\n") || "The licence files weren't found next to the app.";
    $("#noticeDlg").showModal();
    $("#noticePre").scrollTop = 0;
  } catch (err) { oops(err); }
};

/* ---------------- convert files ---------------- */
let INPUTS = [];
const COMIC_TYPES = ["Comics (*.cbz;*.cbr;*.cb7;*.zip;*.rar;*.7z;*.pdf)", "All files (*.*)"];
function renderConvert() {
  $("#inList").innerHTML = INPUTS.map((p, i) => `<li><span class="mono">${esc(p)}</span>
    <button type="button" class="outline secondary small-btn" data-rm="${i}">Remove</button></li>`).join("");
  $("#cvStart").disabled = !INPUTS.length;
  $("#cvStart").textContent = INPUTS.length ? `Convert ${plural(INPUTS.length, "item")}` : "Convert";
  renderConvertSummary();
}
$("#inList").addEventListener("click", e => {
  const b = e.target.closest("[data-rm]");
  if (b) { INPUTS.splice(+b.dataset.rm, 1); renderConvert(); }
});
function renderConvertSummary() {
  if (!KSCHEMA || !CFG) return;
  const v = CFG.kcc_opts || {};
  const all = Object.fromEntries(kccOptions().map(o => [o.dest, o]));
  const lbl = d => (all[d]?.choices || []).find(c => String(c.value) === String(v[d]))?.label || v[d] || "";
  $("#cvSummary").innerHTML = `<b>${esc(lbl("profile"))}</b>, ${esc(lbl("format"))}${v.righttoleft ? ", right to left" : ""}`;
}
function addInputs(paths) {
  for (const p of paths || []) if (!INPUTS.includes(p)) INPUTS.push(p);
  renderConvert();
}
window.kanzenDrop = paths => { if (Reader.isOpen()) return; showTab("convert"); addInputs(paths); };     // called by the app window
$("#addFiles").onclick = async () => addInputs(await pickPaths("file", true, COMIC_TYPES, "Files to convert (one per line)").catch(oops));
$("#addFolder").onclick = async () => addInputs(await pickPaths("folder", false, null, "Folder to convert").catch(oops));
$("#pickOut").onclick = async () => { const p = await pickPaths("folder", false, null, "Save to").catch(oops); if (p?.length) $("#outDir").value = p[0]; };
$("#cvChange").onclick = e => { e.preventDefault(); showTab("settings"); };
const dz = $("#dropZone");
dz.addEventListener("dragover", e => { e.preventDefault(); dz.classList.add("over"); });
dz.addEventListener("dragleave", () => dz.classList.remove("over"));
dz.addEventListener("drop", e => {
  e.preventDefault(); dz.classList.remove("over");
  if (!CFG?.desktop) toast("Dropping files works in the app window. Here, use Add files or Add folder.");
  else if (CFG.platform === "Darwin") toast("On a Mac, use Add files or Add folder: dropping files onto the window doesn't work yet.");
});
window.addEventListener("dragover", e => e.preventDefault());       // a file dropped elsewhere must not replace the page
window.addEventListener("drop", e => e.preventDefault());
$("#cvStart").onclick = async () => {
  const btn = $("#cvStart");
  btn.disabled = true;
  try {
    await api("convert_files", {paths: INPUTS, out_dir: $("#outDir").value.trim(), title: $("#cvTitle").value.trim(),
                                author: $("#cvAuthor").value.trim()});
    INPUTS = [];
    openActivity(); toast("Converting. Follow it in Activity.");
    pollJobs();
  } catch (err) { tell("That couldn't be converted", err.message); }
  renderConvert();
  if (!INPUTS.length) $("#addFiles").focus();        // the button that was pressed is disabled now
};

/* ---------------- book info (ComicInfo.xml in a CBZ) ---------------- */
const META_FIELDS = [["Series", "Series"], ["Title", "Title"], ["Volume", "Volume"], ["Number", "Number"], ["Count", "Volumes in the series"],
  ["Year", "Year"], ["Writer", "Writer"], ["Penciller", "Artist"], ["Inker", "Inker"], ["Colorist", "Colourist"],
  ["Publisher", "Publisher"], ["Genre", "Genre"], ["LanguageISO", "Language code, such as en"], ["Manga", "Manga"], ["Web", "Web link"], ["Summary", "Summary"]];
const MANGA_CHOICES = [["", "Not set"], ["Yes", "Yes"], ["YesAndRightToLeft", "Yes, right to left"], ["No", "No"]];
let metaPath = null;
async function openMeta(path) {
  try {
    const r = await api("meta?" + new URLSearchParams({path}));
    metaPath = path;
    $("#metaPath").textContent = `${path} (${plural(r.pages, "page")}${r.has ? "" : ", no book info yet"})`;
    $("#metaForm").innerHTML = META_FIELDS.map(([k, label]) => k === "Summary"
      ? `<label class="wide">${label}<textarea name="${k}" rows="3">${esc(r.fields[k] || "")}</textarea></label>`
      : k === "Manga" ? `<label>${label}<select name="Manga">${MANGA_CHOICES.map(([v, t]) =>
          `<option value="${v}" ${v === (r.fields.Manga || "") ? "selected" : ""}>${t}</option>`).join("")}</select></label>`
      : `<label>${label}<input name="${k}" value="${esc(r.fields[k] || "")}"></label>`).join("");
    $("#metaMsg").textContent = ""; $("#metaMsg").className = "muted";
    $("#metaDlg").showModal();
  } catch (err) { tell("That file couldn't be read", err.message); }
}
$("#metaForm").onsubmit = e => { e.preventDefault(); $("#metaSave").click(); };
$("#metaSave").onclick = async () => {
  const fields = Object.fromEntries(new FormData($("#metaForm")).entries()), msg = $("#metaMsg");
  $("#metaSave").disabled = true;
  try { await api("meta", {path: metaPath, fields}); msg.textContent = "Saved"; msg.className = "st-ok"; }
  catch (err) { msg.textContent = err.message; msg.className = "st-bad"; }
  $("#metaSave").disabled = false;
};
$("#metaPick").onclick = async () => {
  const p = await pickPaths("file", false, ["CBZ (*.cbz)", "All files (*.*)"], "CBZ file").catch(oops);
  if (p?.length) openMeta(p[0]);
};

/* ---------------- updates (installed app) and About ---------------- */
let UPD = null, updSnoozed = "";
const fmtBuild = b => {      // build stamps are UTC "YYYYmmddHHMMSS": show them in local time
  if (!b || b.length < 12) return b || "";
  const d = new Date(Date.UTC(+b.slice(0, 4), +b.slice(4, 6) - 1, +b.slice(6, 8), +b.slice(8, 10), +b.slice(10, 12)));
  return d.toLocaleString(undefined, {year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit"});
};
async function checkUpdate() {
  try { UPD = await api("update"); } catch (e) { return; }
  if (UPD.failed && !checkUpdate.told) {      // the last "Restart and update" didn't go through: say so once
    checkUpdate.told = true;
    tell("The update wasn't installed", `${UPD.failed} Details are in ${UPD.log}`);
  }
  const a = UPD.available;
  if (a && a.build !== updSnoozed) {
    $("#updateText").textContent = a.kind === "stable" ? `${APP} ${a.version} is out.`
      : a.kind === "nightly" ? `A newer nightly build is out (${fmtBuild(a.build)}).`
      : `A new version is ready: ${a.version}, built ${fmtBuild(a.build)}.`;
    $("#updateGo").textContent = a.notify_only ? "Download" : "Restart and update";   // a Mac opens the release page
    $("#updateBar").classList.remove("hidden");
  } else $("#updateBar").classList.add("hidden");
  renderAbout();
}
function renderAbout() {
  if (!CFG) return;
  const c = UPD?.current;
  $("#about").innerHTML = `<b>${esc(APP)} ${esc(CFG.app_version)}</b>${c?.build ? `, built ${esc(fmtBuild(c.build))}` : ""}${c?.commit ? ` (${esc(c.commit)})` : ""}.
    ${CFG.desktop ? "Running as an app" : "Running in a browser tab"} on ${esc(CFG.platform)}.<br>
    Settings and reading progress are kept in <span class="mono">${esc(CFG.data_dir)}</span>${UPD?.enabled && UPD.source ? `<br>Updates come from <span class="mono">${esc(UPD.source)}</span>` : ""}`;
  // a build from GitHub chooses where its updates come from; a build of your own updates from its build folder
  $("#updatesRow").classList.toggle("hidden", UPD?.kind !== "release");
  $("#updatesHint").textContent = CFG.updates === "off" ? `${APP} won't look for new versions.`
    : UPD?.notify_only ? `${APP} looks on GitHub when it starts and every few hours, and tells you when there is a new version to download.`
    : `${APP} looks on GitHub when it starts and every few hours, and asks before installing anything.`;
}
$("#updateLater").onclick = () => { updSnoozed = UPD?.available?.build || ""; $("#updateBar").classList.add("hidden"); };
$("#updateGo").onclick = async () => {
  if (UPD?.available?.notify_only) return openUrl(UPD.available.page);    // a Mac downloads it from GitHub itself
  const release = UPD?.kind === "release", was = $("#updateText").textContent;
  $$("#updateBar button").forEach(b => b.disabled = true);
  if (release) $("#updateText").textContent = "Downloading the update. This can take a minute.";
  try {
    await api("update", {});
    $("#updateText").textContent = release ? `Installing. ${APP} closes and opens again in about a minute.`
      : `Updating. ${APP} opens again in a few seconds.`;
  } catch (err) {
    $$("#updateBar button").forEach(b => b.disabled = false);
    $("#updateText").textContent = `The update wasn't installed: ${String(err.message || err).replace(/[.\s]+$/, "")}. ${was}`;
    $("#updateGo").focus();
  }
};

/* ---------------- first-run setup ---------------- */
const NAME_PRESETS = [
  ["{title} v{volume2} - {authors}{suffix}", "Title, volume and author"],
  ["{title} v{volume2}{suffix}", "Title and volume"],
  ["{title} - Volume {volume}{suffix}", "Title and the word Volume"],
];
const SETUP = {step: 0, info: null, firstTime: false};
function setupStep(n) {
  SETUP.step = n;
  $$(".setup-step").forEach(s => s.classList.toggle("hidden", +s.dataset.step !== n));
  $$("#setupSteps li").forEach((li, i) => {
    li.classList.toggle("on", i === n); li.classList.toggle("done", i < n);
    if (i === n) li.setAttribute("aria-current", "step"); else li.removeAttribute("aria-current");
  });
  $("#setupBack").classList.toggle("hidden", n === 0);
  $("#setupNext").textContent = n === 2 ? "Finish" : "Next";
  $("#setupErr").textContent = "";
  $(`.setup-step[data-step="${n}"] :is(input, select)`)?.focus({preventScroll: true});
}
function setupLibNote() {
  const v = $("#setupLib").value.trim(), n = SETUP.info?.found?.[v];
  $$("#setupSuggest button").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.path === v)));
  const known = !!SETUP.info && v in SETUP.info.found;
  $("#setupLibNote").textContent = !v || !known ? "" : n == null ? "This folder doesn't exist yet. It's created when you go on."
    : n ? `${plural(n, "folder")} found here. Each one shows as a series.` : "This folder is empty for now.";
  clearTimeout(setupLibNote.t);
  if (v && !known) setupLibNote.t = setTimeout(async () => {       // a folder typed or picked: ask whether it is there
    try { Object.assign(SETUP.info.found, (await api("setup?" + new URLSearchParams({check: v}))).found); } catch (e) { return; }
    if ($("#setupLib").value.trim() === v) setupLibNote();
  }, 350);
}
function setupNamePreview() {
  const t = $("#setupTemplate").value;
  $("#setupPreview").textContent = (fillName(t) || "Volume 3") + (bookExtFor($("#setupFormat").value) || "");
  $$("#setupNames input").forEach(r => { r.checked = r.value === t; });
}
const bookExtFor = f => { const u = String(f).toUpperCase(); return u.startsWith("CBZ") ? ".cbz" : u.startsWith("EPUB") ? ".epub" : u.startsWith("PDF") ? ".pdf" : u.startsWith("MOBI") ? ".azw3" : ""; };
function setupFormatNote() {
  const f = $("#setupFormat").value.toUpperCase(), kg = CFG?.kcc_status?.kindlegen;
  $("#setupFormatNote").textContent = f.startsWith("MOBI") && !kg ? "MOBI books need Kindle Previewer 3 installed. CBZ and EPUB work without it."
    : f.startsWith("CBZ") ? "CBZ works on most e-readers and reading apps." : "";
}
async function runSetup(firstTime) {
  SETUP.firstTime = !!firstTime;
  try { SETUP.info = await api("setup"); } catch (err) { SETUP.info = {found: {}, current: CFG.library, default: CFG.library, hakuneko: ""}; }
  if (firstTime) await saveSettings({onboarded: false}).catch(() => {});      // closed halfway: it comes back next time
  const info = SETUP.info, opts = Object.fromEntries(kccOptions().map(o => [o.dest, o])), v = CFG.kcc_opts || {};
  // step 1: folders worth offering
  const offers = [];
  if (info.hakuneko) offers.push([info.hakuneko, "Use your HakuNeko folder", info.found[info.hakuneko]]);
  if (info.current && !offers.some(o => o[0] === info.current) && librarySet()) offers.push([info.current, "Keep the folder you use now", info.found[info.current]]);
  if (info.default && !offers.some(o => o[0] === info.default)) offers.push([info.default, info.found[info.default]      // already there, with series in it: not new
    ? `Use the ${info.default.split(/[\\/]/).filter(Boolean).pop()} folder in Documents` : "Use a new folder in Documents", info.found[info.default]]);
  $("#setupSuggest").innerHTML = offers.map(([p, label, n]) => `<button type="button" data-path="${esc(p)}" aria-pressed="false">${icon("folder")}
    <span><b>${esc(label)}${n ? ` (${plural(n, "series", "series")})` : ""}</b><small>${esc(p)}</small></span></button>`).join("");
  $("#setupLib").value = info.current || info.default || "";
  setupLibNote();
  // step 2: device and format, from the converter's own lists
  const fill = (sel, o, val) => {
    if (!o) { sel.innerHTML = ""; return; }
    let html = "", grp = null;
    for (const c of o.choices || []) {
      if (c.group && c.group !== grp) { html += (grp ? "</optgroup>" : "") + `<optgroup label="${esc(c.group)}">`; grp = c.group; }
      html += `<option value="${esc(c.value)}">${esc(c.label)}</option>`;
    }
    sel.innerHTML = html + (grp ? "</optgroup>" : ""); sel.value = String(val ?? o.default ?? "");
  };
  fill($("#setupDevice"), opts.profile, v.profile); fill($("#setupFormat"), opts.format, v.format);
  $("#setupRtl").checked = v.righttoleft !== false;
  setupFormatNote();
  // step 3: names
  const cur = CFG.filename_template || NAME_PRESETS[0][0];
  $("#setupNames").innerHTML = NAME_PRESETS.map(([t, label]) => `<label><input type="radio" name="setupName" value="${esc(t)}">
    <span><b>${esc(label)}</b><small>${esc(fillName(t))}</small></span></label>`).join("");
  $("#setupTemplate").value = cur;
  setupNamePreview();
  $("#setupSkip").textContent = firstTime ? "Skip setup" : "Close";
  if (!$("#setupDlg").open) $("#setupDlg").showModal();
  setupStep(0);              // after the dialog is open: it puts the keyboard in the folder box, not on Skip
}
const librarySet = () => !CFG.first_run;
$("#setupSuggest").addEventListener("click", e => {
  const b = e.target.closest("[data-path]");
  if (b) { $("#setupLib").value = b.dataset.path; setupLibNote(); }
});
$("#setupLib").oninput = setupLibNote;
$("#setupBrowse").onclick = async () => {
  const p = await pickPaths("folder", false, null, "Manga folder").catch(oops);
  if (p?.length) { $("#setupLib").value = p[0]; setupLibNote(); }
};
$("#setupFormat").onchange = () => { setupFormatNote(); setupNamePreview(); };
$("#setupNames").addEventListener("change", e => { if (e.target.name === "setupName") { $("#setupTemplate").value = e.target.value; setupNamePreview(); } });
$("#setupTemplate").oninput = setupNamePreview;
$("#setupBack").onclick = () => setupStep(Math.max(0, SETUP.step - 1));
async function setupSave(patch) {
  const btn = $("#setupNext");
  btn.disabled = true; $("#setupErr").textContent = "";
  try { await saveSettings(patch); return true; }
  catch (err) { $("#setupErr").textContent = err.message; return false; }
  finally { btn.disabled = false; }
}
$("#setupNext").onclick = async () => {
  if (SETUP.step === 0) {
    const lib = $("#setupLib").value.trim().replace(/^"|"$/g, "");
    if (!lib) { $("#setupErr").textContent = "Choose a folder first."; return; }
    if (await setupSave({library: lib, create_library: true})) setupStep(1);
  } else if (SETUP.step === 1) {
    const dev = $("#setupDevice").value, patch = {righttoleft: $("#setupRtl").checked};
    if (dev) patch.profile = dev;
    if ($("#setupFormat").value) patch.format = $("#setupFormat").value;
    if (await setupSave({kcc_opts: patch})) { setupNamePreview(); setupStep(2); }
  } else {
    const t = $("#setupTemplate").value.trim();
    if (!/\{volume[23]?\}/.test(t)) { $("#setupErr").textContent = "The name needs {volume}, or every book would get the same name."; return; }
    if (await setupSave({filename_template: t, onboarded: true})) setupDone(true);
  }
};
$("#setupTemplate").onkeydown = $("#setupLib").onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); $("#setupNext").click(); } };
function setupDone(finished) {
  const d = $("#setupDlg");
  if (d.open) { d.dataset.done = "1"; d.close(); }
  fillSettings(); renderConvertSummary(); replan();
  LIB = null;
  loadLibrary().then(() => { if (SETUP.firstTime) showTab(LIB?.length ? "library" : "home"); });
  if (finished) toast(SETUP.firstTime ? "You're set up. Change anything later in Settings." : "Setup saved.");
  // the dialog is gone: the keyboard goes to the page you land on
  setTimeout(() => { if (!document.activeElement || document.activeElement === document.body) $(".navlist a.active")?.focus(); }, 0);
}
$("#setupSkip").onclick = () => $("#setupDlg").close();
$("#setupDlg").addEventListener("close", () => {           // Skip, Esc or Finish: never ask again by itself
  const d = $("#setupDlg");
  if (d.dataset.done) { delete d.dataset.done; return; }
  saveSettings({onboarded: true}).catch(() => {}).then(() => setupDone(false));
});
$("#setupAgain").onclick = () => runSetup(false);

/* ---------------- start ---------------- */
(async () => {
  try {
    CFG = await api("settings");
  } catch (err) {
    $("#content").insertAdjacentHTML("afterbegin", `<div class="empty-state"><strong>${esc(APP)} couldn't start</strong>${esc(err.message)}</div>`);
    return;
  }
  applyLook(); renderKccPill();
  await loadSources().catch(oops);
  try { KSCHEMA = await api("kcc/schema"); } catch (e) { KSCHEMA = {groups: [], defaults: {}}; }
  fillSettings(); renderConvert(); renderSteps();
  pollJobs();
  // the first look at GitHub happens in the background: ask again shortly for its answer
  checkUpdate(); setTimeout(checkUpdate, 20 * 1000); setInterval(checkUpdate, 5 * 60 * 1000);
  $("[data-set=updates]").addEventListener("change", () => { setTimeout(checkUpdate, 1500); setTimeout(checkUpdate, 15 * 1000); });
  try { LIB = await api("library"); } catch (e) { LIB = null; }
  showTab(LIB?.length || CFG.first_run ? "library" : "home");
  if (CFG.first_run) runSetup(true);
  else if (onTab("home")) $("#q").focus();
})();
