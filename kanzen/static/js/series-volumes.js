"use strict";
/* A series' page: the volume cards. */
let selected = null;            // Set of volume numbers; null = choose for me
let coverStamp = Date.now(), coverVol = null;

const isMade = v => v.cbz_exists && !v.stale;       // a book that got more chapters since is one to make again
let madeSeen = {title: null, vols: new Set()};        // the books this page last showed as made, to spot new ones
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
  const madeNow = new Set(vols.filter(isMade).map(v => v.volume));
  if (madeSeen.title === S.title)                   // the same series, and a book appeared since: let it glow once
    for (const n of madeNow) if (!madeSeen.vols.has(n)) {
      const card = grid.querySelector(`[data-vol="${n}"]`);
      card?.classList.add("just-made"); card?.addEventListener("animationend", () => card.classList.remove("just-made"), {once: true});
    }
  madeSeen = {title: S.title, vols: madeNow};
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
