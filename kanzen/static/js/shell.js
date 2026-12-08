"use strict";
/* The rail, tabs, settings cache, theme, advanced view and the desktop helpers every screen uses. */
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
// Activity is a drawer over the page at every width: the pages get the whole window
const drawerMode = () => true;
function setActivity(open, refocus) {
  $("#activity").classList.toggle("open", open);
  $("#activityToggle").setAttribute("aria-expanded", String(open));
  if (!open && refocus && drawerMode()) $("#activityToggle").focus();
}
// Started work never opens it by itself: as a drawer it would cover what you were doing. The badge on its
// button counts what's running.
const openActivity = () => {};
$("#activityToggle").onclick = () => setActivity(!$("#activity").classList.contains("open"));
$("#activityClose").onclick = () => setActivity(false, true);
document.addEventListener("keydown", e => {
  if (e.key !== "Escape" || !drawerMode() || !$("#activity").classList.contains("open")) return;
  if ($("dialog[open]") || Reader.isOpen()) return;          // those close first
  e.preventDefault(); setActivity(false, true);
});
$("#jobsClear").onclick = () => api("jobs/clear", {}).then(pollJobs).catch(oops);
// Shortcuts people already know from other apps: Ctrl/Cmd+, opens Settings, Ctrl/Cmd+F finds, and Back
// (Alt+Left, Cmd+[ or the mouse's back button) leaves a series page.
document.addEventListener("keydown", e => {
  if (Reader.isOpen() || $("dialog[open]")) return;
  const mod = CFG?.platform === "Darwin" ? e.metaKey : e.ctrlKey;
  if (mod && !e.altKey && e.key === ",") { e.preventDefault(); showTab("settings"); return; }
  if (mod && !e.altKey && e.key.toLowerCase() === "f") {
    e.preventDefault();          // the Library's filter when it is shown, otherwise Search
    if (onTab("library") && !$("#libTools").classList.contains("hidden")) { $("#libFilter").focus(); $("#libFilter").select(); return; }
    showTab("home");
    ($("#searchForm").classList.contains("hidden") ? $("#chooseSites") : $("#q")).focus();
    return;
  }
  const back = (e.altKey && e.key === "ArrowLeft") || (e.metaKey && e.key === "[");
  if (back && onTab("series") && !e.target.closest?.("input, select, textarea, [contenteditable]")) { e.preventDefault(); $("#seriesBack").click(); }
});
document.addEventListener("mouseup", e => {
  if (e.button === 3 && onTab("series") && !Reader.isOpen() && !$("dialog[open]")) { e.preventDefault(); $("#seriesBack").click(); }
});
