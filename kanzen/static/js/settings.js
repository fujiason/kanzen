"use strict";
/* Settings. */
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
