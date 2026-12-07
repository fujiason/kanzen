"use strict";
/* The converter's options, built from KCC's own option list. */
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
function renderKccPill() {        // only shown when books can't be made: a working converter needs no badge
  const st = CFG?.kcc_status || {}, pill = $("#kccPill");
  pill.textContent = "Can't make books";
  pill.className = "pill bad" + (st.ok ? " hidden" : "");
  pill.setAttribute("aria-label", "Can't make books: open Settings");
  pill.title = st.detail || "The book converter didn't start. Open Settings for details.";
}
