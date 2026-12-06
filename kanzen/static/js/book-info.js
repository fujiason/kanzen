"use strict";
/* Book info: ComicInfo.xml in a CBZ. */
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
