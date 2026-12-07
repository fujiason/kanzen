"use strict";
/* Convert files. */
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
  else if (CFG.platform !== "Windows") toast("Use Add files or Add folder: dropping files onto the window only works on Windows for now.");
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
