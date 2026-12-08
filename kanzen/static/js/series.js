"use strict";
/* A series' page: its header and what it shows. The volume cards, tables and run bar are in series-*.js. */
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
// the cover, blurred, behind the top of the page: whichever picture the cover ends up showing
$("#sCover").addEventListener("load", e => { $("#sBackdrop").src = e.target.src; $("#sBackdrop").classList.remove("hidden"); });
$("#sCover").addEventListener("error", () => $("#sBackdrop").classList.add("hidden"));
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
  if (S.offline && !local && siteIsOn(S.source)) chips.push(`<span class="chip chip-act"><a href="#" id="goOnline" title="Look this series up on its site for new chapters">Check site</a></span>`);
  if (S.folder_exists) chips.push(`<span class="chip ok">In your library</span>`);
  if (S.md_id) chips.push(`<span class="chip adv-only"><a href="https://mangadex.org/title/${esc(S.md_id)}">MangaDex</a></span>`);
  if (S.associated.length) chips.push(`<span class="chip adv-only">Also called ${esc(S.associated.slice(0, 2).join(", "))}</span>`);
  $("#sChips").innerHTML = chips.join("");
  $("#goOnline")?.addEventListener("click", e => { e.preventDefault(); whileBusy(e.currentTarget, "Checking\u2026", goOnline); });
  $("#perVol").value = S.per_volume || CFG?.per_volume_default || 5;
  $("#linkBox").classList.toggle("adv-only", !local);
  $("#linkBox").classList.toggle("local", local);
  $("#linkBox").classList.toggle("hidden", !sitesOn().length);      // no site switched on: nowhere to look
  $("#linkHint").textContent = local ? "This series is only on this computer. To download more, find it on a site:" : "Site not answering or chapters missing? Try another site:";
  $("#switchSrc").value = sitesOn().find(x => x.key !== S.source)?.key || sitesOn()[0]?.key || "";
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
