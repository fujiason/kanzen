"use strict";
/* The first-run setup. */
/* ---------------- first-run setup ---------------- */
const NAME_PRESETS = [
  ["{title} v{volume2} - {authors}{suffix}", "Title, volume and author"],
  ["{title} v{volume2}{suffix}", "Title and volume"],
  ["{title} - Volume {volume}{suffix}", "Title and the word Volume"],
];
const SETUP = {step: 0, info: null, firstTime: false, askFirst: false};
const setupSitesPicked = () => $$("#setupSites input:checked").map(i => i.value);
// The last step: a first title to look for only makes sense with an empty library and a site to look on.
const setupLast = () => SETUP.askFirst && setupSitesPicked().length ? 4 : 3;
function setupStep(n) {
  SETUP.step = n;
  $$(".setup-step").forEach(s => s.classList.toggle("hidden", +s.dataset.step !== n));
  $$("#setupSteps li").forEach((li, i) => {
    li.classList.toggle("on", i === n); li.classList.toggle("done", i < n);
    if (i === n) li.setAttribute("aria-current", "step"); else li.removeAttribute("aria-current");
  });
  $("#setupBack").classList.toggle("hidden", n === 0);
  $("#setupNext").textContent = n === setupLast() ? "Finish" : "Next";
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
  SETUP.askFirst = false; $("#setupFirstLi").classList.add("hidden"); $("#setupFirst").value = "";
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
  // step 4: sites, each off unless it is already on
  $("#setupSites").innerHTML = SOURCES.map(x => `<label><input type="checkbox" role="switch" value="${esc(x.key)}"${x.on ? " checked" : ""}>
    <span><b>${esc(x.name)}</b><small>${esc(siteHost(x))}</small></span></label>`).join("");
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
$("#setupSites").addEventListener("change", () => {
  $("#setupFirstLi").classList.toggle("hidden", setupLast() !== 4);
  $("#setupNext").textContent = setupLast() === 3 ? "Finish" : "Next";
});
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
    if (await setupSave({library: lib, create_library: true})) {
      SETUP.askFirst = !(SETUP.info?.found?.[lib] > 0);      // an empty library: offer to find a first series
      $("#setupFirstLi").classList.toggle("hidden", setupLast() !== 4);
      setupStep(1);
    }
  } else if (SETUP.step === 1) {
    const dev = $("#setupDevice").value, patch = {righttoleft: $("#setupRtl").checked};
    if (dev) patch.profile = dev;
    if ($("#setupFormat").value) patch.format = $("#setupFormat").value;
    if (await setupSave({kcc_opts: patch})) { setupNamePreview(); setupStep(2); }
  } else if (SETUP.step === 2) {
    const t = $("#setupTemplate").value.trim();
    if (!/\{volume[23]?\}/.test(t)) { $("#setupErr").textContent = "The name needs {volume}, or every book would get the same name."; return; }
    if (await setupSave({filename_template: t})) setupStep(3);
  } else if (SETUP.step === 3) {
    const sites = setupSitesPicked(), last = setupLast() === 3;
    if (!await setupSave(last ? {sites, onboarded: true} : {sites})) return;
    await loadSources().catch(() => {});
    if (last) setupDone(true); else setupStep(4);
  } else {
    if (await setupSave({onboarded: true})) setupDone(true, $("#setupFirst").value.trim());
  }
};
$("#setupTemplate").onkeydown = $("#setupLib").onkeydown = $("#setupFirst").onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); $("#setupNext").click(); } };
function setupDone(finished, first = "") {
  const d = $("#setupDlg");
  if (d.open) { d.dataset.done = "1"; d.close(); }
  fillSettings(); renderConvertSummary(); replan();
  LIB = null;
  loadLibrary().then(() => {
    if (first) {                                   // the title asked for in the last step: look for it now
      showTab("home"); $("#q").value = first; $("#searchForm").requestSubmit(); $("#q").focus();
    } else if (SETUP.firstTime) showTab(LIB?.length ? "library" : "home");
  });
  if (finished) toast(first ? `You're set up. Searching for "${first}".`
    : SETUP.firstTime ? "You're set up. Change anything later in Settings." : "Setup saved.");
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
