"use strict";
/* A series' page: the run bar (get chapters, make volumes, convert), and opening the reader. */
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
  if (actions.includes("download") && !siteIsOn(S.source))
    return tell(`${srcName(S.source)} is switched off`, "Turn it on in Settings, under Sites, to download chapters. Organize and Convert work without it.");
  starting = true; updateStart();
  try {
    // Opened from the Library without the internet: get the site's latest chapter list before downloading,
    // or look the series up once if it was never set up here (for its authors and volume list).
    if (S.offline && S.id && siteIsOn(S.source) && (actions.includes("download") || !S.configured)) {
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
