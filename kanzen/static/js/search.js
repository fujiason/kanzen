"use strict";
/* Search: sources, results. */
/* ---------------- search ---------------- */
let SOURCES = [];
const srcName = k => (SOURCES.find(x => x.key === k) || {}).name || k;

const sitesOn = () => SOURCES.filter(x => x.on);
const siteIsOn = k => SOURCES.some(x => x.key === k && x.on);
async function loadSources() {
  SOURCES = await api("sources");
  const on = sitesOn(), opts = on.map(x => `<option value="${esc(x.key)}">${esc(x.name)}</option>`).join("");
  $("#srcSel").innerHTML = opts + (on.length > 1 ? `<option value="all">All sites</option>` : "");
  $("#switchSrc").innerHTML = opts;
  $("#defSrc").innerHTML = opts;
  if (CFG) $("#srcSel").value = on.some(x => x.key === CFG.default_source) ? CFG.default_source : on[0]?.key || "";
  $("#noSites").classList.toggle("hidden", on.length > 0);
  $("#searchForm").classList.toggle("hidden", !on.length);
  renderSiteList();
}
// Settings > Sites: a switch for each site Kanzen knows. None is on until the person turns it on.
const siteHost = x => String(x.home || "").replace(/^https?:[/][/]/, "");
function renderSiteList() {
  $("#siteList").innerHTML = SOURCES.map(x => `<label><input type="checkbox" role="switch" value="${esc(x.key)}"${x.on ? " checked" : ""}>
<span>${esc(x.name)}</span> <small class="muted">${esc(siteHost(x))}</small></label>`).join("");
}
$("#siteList").addEventListener("change", async () => {
  const keys = $$("#siteList input:checked").map(i => i.value);
  try { await saveSettings({sites: keys}); } catch (err) { renderSiteList(); return oops(err); }
  await loadSources().catch(oops);
  fillSettings();                          // the default site's list changed: show the saved one again
});
$("#chooseSites").onclick = () => { showTab("settings"); $("#sitesCard").scrollIntoView({block: "start"}); $("#siteList input")?.focus({preventScroll: true}); };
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
    const on = sitesOn(), src = CFG?.advanced && $("#srcSel").value ? $("#srcSel").value
      : on.some(x => x.key === CFG?.default_source) ? CFG.default_source : on[0]?.key || "all";
    const asking = src === "all" ? on.map(x => x.name) : [srcName(src)];
    $("#results").innerHTML = `<div class="loading" aria-busy="true">Asking ${esc(asking.length > 2 ? asking.slice(0, -1).join(", ") + " and " + asking.at(-1) : asking.join(" and "))}</div>`;
    let r, note = "";
    try { r = searchReply(await api("search?" + new URLSearchParams({q, source: src}))); }
    catch (err) {               // that site is down: try the others (not the same one a second time)
      if (src === "all" || on.length < 2) throw err;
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
