"use strict";
/* Library: cards, list view, filters, sort, cover size. */
/* ---------------- library ---------------- */
let LIB = null, libSeq = 0;
async function loadLibrary() {
  const seq = ++libSeq;
  try {
    const rows = await api("library");
    if (seq !== libSeq) return;
    LIB = rows;
  } catch (err) {
    if (seq !== libSeq) return;
    if (!LIB) $("#libCards").innerHTML = `<div class="empty-state"><strong>The library couldn't be read</strong>${esc(err.message)}</div>`;
    return false;
  }
  $("#libPath").textContent = CFG?.library || "";
  renderLibrary();
  return true;
}
const fmtSize = b => !b ? "" : b >= 1e9 ? (b / 1e9).toFixed(1) + " GB" : Math.max(1, Math.round(b / 1e6)) + " MB";
function ago(t) {
  if (!t) return "";
  const s = Date.now() / 1000 - t;
  return s < 120 ? "just now" : s < 3600 ? plural(Math.round(s / 60), "minute") + " ago" : s < 86400 ? plural(Math.round(s / 3600), "hour") + " ago" : plural(Math.round(s / 86400), "day") + " ago";
}
const stateOf = r => r.status?.state || "unknown";
const readCount = r => Math.min(r.chapters, (r.reading?.read || []).length);
const isReading = r => !!r.reading?.chapter && readCount(r) < r.chapters;
const finishedLast = r => (r.reading?.read || []).includes(r.reading?.chapter);     // the reader opens the next one
const SORTS = {
  title: (a, b) => a.title.localeCompare(b.title, undefined, {numeric: true, sensitivity: "base"}),
  read: (a, b) => (b.reading?.at || 0) - (a.reading?.at || 0),
  new: (a, b) => (b.latest?.new || 0) - (a.latest?.new || 0),
  author: (a, b) => (!a.authors) - (!b.authors) || a.authors.localeCompare(b.authors, undefined, {sensitivity: "base"}),
  size: (a, b) => (b.status?.size || 0) - (a.status?.size || 0),
  added: (a, b) => (b.added || 0) - (a.added || 0),
};
const SHOWS = {
  reading: isReading,
  new: r => !!r.latest?.new,
  missing: r => !!r.status?.missing?.length,
  unconverted: r => !!r.status?.not_converted?.length,
};
const shows = (r, show) => !show || (SHOWS[show] ? SHOWS[show](r) : stateOf(r) === show);
const libCover = r => r.cover ? imgUrl(r.cover, r.source) : r.local_cover ? coverUrl(r.folder, 1) : r.thumb ? fileUrl(r.thumb) : "";
const volsText = st => st.total ? `${st.books} of ${plural(st.total, "volume")}` : st.books ? plural(st.books, "book") : "No books yet";
const chipsHtml = st => (st.chips || []).map(c => `<span class="lchip ${esc(c.kind)}" title="${esc(c.title || "")}">${esc(c.text)}</span>`).join("");
function readButton(r, cls) {
  if (!r.chapters) return "";
  const cont = isReading(r);
  const say = cont ? (finishedLast(r) ? "Read the next chapter of" : `Continue ${r.reading.chapter} of`) : readCount(r) ? "Read again:" : "Read";
  return `<button type="button" class="small-btn ${cls} ${cont ? "" : "outline secondary"}" data-readf="${esc(r.folder)}" aria-label="${esc(`${say} ${r.title}`)}" title="${cont && !finishedLast(r) ? esc(`${r.reading.chapter}, page ${(+r.reading.page || 0) + 1}`) : ""}">${cont ? (finishedLast(r) ? "Read next chapter" : `Continue ${esc(r.reading.chapter)}`) : readCount(r) ? "Read again" : "Read"}</button>`;
}
// The hero at the top: the series you read last, if you're part-way through one, else the newest series.
function heroSeries() {
  const byRead = [...LIB].sort(SORTS.read), byAdded = [...LIB].sort(SORTS.added);
  return byRead.find(isReading) || byAdded[0] || null;
}
function renderHero() {
  const r = LIB.length ? heroSeries() : null;
  $("#libHero").classList.toggle("hidden", !r);
  if (!r) return;
  const src = libCover(r), cont = isReading(r);
  $("#libHero").dataset.folder = r.folder;
  $("#heroKicker").textContent = cont ? "Continue reading" : "Newest in your library";
  $("#heroTitle").textContent = r.title;
  const where = cont && !finishedLast(r) ? `${r.reading.chapter}, page ${(+r.reading.page || 0) + 1}` : volsText(r.status || {});
  $("#heroMeta").textContent = [r.authors, where].filter(Boolean).join(" \u00b7 ");
  $("#heroActions").innerHTML = readButton(r, "hero-read") +
    `<button type="button" class="outline secondary hero-open" data-hero="open">Open series</button>`;
  for (const id of ["#heroBg", "#heroCover"]) { const im = $(id); im.classList.toggle("hidden", !src); if (src && im.getAttribute("src") !== src) im.src = src; }
  $("#heroBook").setAttribute("aria-label", `Open ${r.title}`);
  $("#heroBook").classList.toggle("hidden", !src);
}
$("#libHero").addEventListener("click", e => {
  const read = e.target.closest("[data-readf]"), folder = $("#libHero").dataset.folder;
  if (read) return Reader.open(read.dataset.readf, null, readerClosed);
  if (e.target.closest("[data-hero=open], #heroBook")) openSeries({folder});
});
function renderLibrary() {
  if (!LIB) return;
  renderHero();
  const f = $("#libFilter").value.trim().toLowerCase(), show = $("#libShow").value, list = store.get("lib-view", "grid") === "list";
  // authors, for the filter
  const authors = [...new Set(LIB.map(r => r.authors).filter(Boolean))].sort((a, b) => a.localeCompare(b));
  const sel = $("#libAuthor"), want = authors.includes(sel.value) ? sel.value : "";
  sel.innerHTML = `<option value="">All authors</option>` + authors.map(a => `<option>${esc(a)}</option>`).join("");
  sel.value = want;
  const author = CFG?.advanced ? want : "";
  const rows = LIB.filter(r => (!f || r.title.toLowerCase().includes(f) || r.folder.toLowerCase().includes(f) || r.authors.toLowerCase().includes(f))
    && (!author || r.authors === author)
    && shows(r, show));
  rows.sort((a, b) => SORTS[$("#libSort").value](a, b) || SORTS.title(a, b));

  const newTotal = LIB.filter(r => r.latest?.new).length, count = k => LIB.filter(r => stateOf(r) === k).length;
  $("#newBadge").textContent = newTotal; $("#newBadge").classList.toggle("hidden", !newTotal);
  $('.navlist a[data-tab="library"]').setAttribute("aria-label", newTotal ? `Library, ${newTotal} series with new chapters` : "Library");
  const books = LIB.reduce((a, r) => a + (r.status?.books || 0), 0), size = LIB.reduce((a, r) => a + (r.status?.size || 0), 0);
  $("#libSummary").textContent = LIB.length ? [plural(LIB.length, "series", "series"),
    `${plural(books, "book")}${size ? " (" + fmtSize(size) + ")" : ""}`,
    newTotal ? `${newTotal} with new chapters` : "", count("attention") ? `${count("attention")} need attention` : ""].filter(Boolean).join(", ") : "";
  // a few series need no filter or sort: the tools appear once the library is big enough to search
  const filtering = f || show || $("#libSort").value !== "title";
  $("#libTools").classList.toggle("hidden", !LIB.length || (!CFG?.advanced && LIB.length < 8 && !filtering));
  $("#libCheck").classList.toggle("hidden", !LIB.some(r => r.linked && siteIsOn(r.source)));
  $("#libGridBtn").setAttribute("aria-pressed", String(!list)); $("#libListBtn").setAttribute("aria-pressed", String(list));
  $("#libSize").classList.toggle("hidden", list);

  const box = $("#libCards");
  box.className = list && rows.length ? "lib-list" : "lib-grid";
  if (!rows.length) {
    box.innerHTML = LIB.length
      ? `<div class="empty-state"><strong>Nothing matches</strong>No series fits this filter.<div class="row"><button type="button" class="outline secondary" data-lib="clear">Clear filter</button></div></div>`
      : CFG && !CFG.library_exists
      ? `<div class="empty-state"><strong>Your manga folder isn't there</strong><span class="mono">${esc(CFG.library)}</span> doesn't exist. Choose another folder, or search for a series and it's created for you.
          <div class="row"><button type="button" data-lib="settings">Choose a folder</button><button type="button" class="outline secondary" data-lib="search">Find a series</button></div></div>`
      : `<div class="empty-state"><strong>Your library is empty</strong>Search for a series to download, or put folders of chapters in <span class="mono">${esc(CFG?.library || "")}</span>.
          <div class="row"><button type="button" data-lib="search">Find a series</button><button type="button" class="outline secondary" data-lib="convert">Convert files</button></div></div>`;
    return;
  }
  const site = r => r.linked ? srcName(r.source) + (r.latest?.checked ? `, checked ${ago(r.latest.checked)}` : "") : "Only on this computer";
  if (list) {
    box.innerHTML = `<div class="tablewrap"><table class="lib-table"><thead><tr><th></th><th>Title</th><th>Read</th><th>Books</th><th class="lt-hide">Status</th><th class="num lt-hide">Size</th><th></th></tr></thead><tbody>${rows.map(r => {
      const st = r.status || {};
      return `<tr class="lrow" data-folder="${esc(r.folder)}" tabindex="0" aria-label="Open ${esc(r.title)}">
        <td class="lt-cover">${coverImg(libCover(r), r.title.slice(0, 1))}</td>
        <td class="lt-title">${esc(r.title)}<small>${esc(r.authors || site(r))}</small></td>
        <td class="num">${r.chapters ? `${readCount(r)} of ${r.chapters}` : ""}</td>
        <td class="nw">${esc(volsText(st))}</td>
        <td class="lt-hide"><div class="lc-chips">${chipsHtml(st)}</div></td>
        <td class="num lt-hide">${fmtSize(st.size)}</td>
        <td class="lt-act">${readButton(r, "")}</td></tr>`;
    }).join("")}</tbody></table></div>`;
    return;
  }
  box.innerHTML = rows.map(r => {
    const st = r.status || {}, pct = r.chapters ? readCount(r) / r.chapters * 100 : 0;
    return `<div class="lcard" data-folder="${esc(r.folder)}" tabindex="0" role="group" aria-label="${esc(r.title)}: open its page">
      <div class="lc-img">${coverImg(libCover(r), r.title.slice(0, 1))}
        ${+r.latest?.new ? `<span class="lc-new">${esc(+r.latest.new)} new</span>` : ""}
        ${pct ? `<div class="lc-bar" title="${readCount(r)} of ${r.chapters} chapters read"><i style="width:${pct}%"></i></div>` : ""}</div>
      <div class="lc-body"><div class="lc-title" title="${esc(r.title)}">${esc(r.title)}</div>
        ${r.authors ? `<div class="lc-meta lc-author">${esc(r.authors)}</div>` : ""}
        <div class="lc-meta">${esc(volsText(st))}${st.size ? ", " + fmtSize(st.size) : ""}</div>
        <div class="lc-chips">${chipsHtml(st)}</div>
        <div class="lc-meta adv-only">${esc(site(r))}</div>
        <span class="lc-spacer"></span>
        ${readButton(r, "lc-read")}</div>
    </div>`;
  }).join("");
}
$("#libCards").addEventListener("click", e => {
  const act = e.target.closest("[data-lib]"), read = e.target.closest("[data-readf]"), card = e.target.closest("[data-folder]");
  if (act) {
    if (act.dataset.lib === "clear") { $("#libFilter").value = ""; $("#libShow").value = ""; $("#libAuthor").value = ""; saveFilters(); return renderLibrary(); }
    if (act.dataset.lib === "search") { showTab("home"); return $("#q").focus(); }
    return showTab(act.dataset.lib);
  }
  if (read) return Reader.open(read.dataset.readf, null, readerClosed);
  if (card) openSeries({folder: card.dataset.folder});
});
$("#libCards").addEventListener("keydown", e => {
  if ((e.key === "Enter" || e.key === " ") && e.target.matches("[data-folder]")) { e.preventDefault(); openSeries({folder: e.target.dataset.folder}); }
});
// The filter, status and author stay as you left them, between visits and after a restart.
const FILTERS = {libFilter: "lib-filter", libShow: "lib-show", libAuthor: "lib-author"};
function saveFilters() { for (const [id, key] of Object.entries(FILTERS)) store.set(key, $("#" + id).value); }
for (const [id, key] of Object.entries(FILTERS)) {
  const el = $("#" + id), was = store.get(key, "");
  if (id === "libAuthor") { if (was) el.innerHTML += `<option>${esc(was)}</option>`; }   // the list is filled with the library
  el.value = was;
  if (el.value !== was) el.value = "";             // a status that no longer exists
  el[id === "libFilter" ? "oninput" : "onchange"] = () => { saveFilters(); renderLibrary(); };
}
// "/" jumps to the filter, as in many apps, when you aren't typing somewhere else
document.addEventListener("keydown", e => {
  if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey || !onTab("library") || Reader.isOpen() || $("dialog[open]")) return;
  if (e.target.closest?.("input, select, textarea, [contenteditable]")) return;
  e.preventDefault(); $("#libFilter").focus(); $("#libFilter").select();
});
// Cover size: the width each cover gets in the grid
function setCoverSize(px) {
  const n = clamp(+px || 160, 120, 260);
  $("#libSize").value = n;
  $("#libCards").style.setProperty("--lib-card", n + "px");
  return n;
}
setCoverSize(store.get("lib-size", 160));
$("#libSize").oninput = () => store.set("lib-size", setCoverSize($("#libSize").value));
$("#libSort").value = store.get("lib-sort", "title");
if (!$("#libSort").value) $("#libSort").value = "title";
$("#libSort").onchange = () => { store.set("lib-sort", $("#libSort").value); renderLibrary(); };
$("#libGridBtn").onclick = () => { store.set("lib-view", "grid"); renderLibrary(); };
$("#libListBtn").onclick = () => { store.set("lib-view", "list"); renderLibrary(); };
// Show a busy state on a button (or link) from click to finish; a second click while busy does nothing.
async function whileBusy(el, label, work) {
  if (!el || el.getAttribute("aria-busy") === "true") return;
  const was = el.textContent;
  el.setAttribute("aria-busy", "true");
  el.setAttribute("aria-disabled", "true");
  if (el.tagName === "BUTTON") el.disabled = true;
  el.textContent = label;
  try { return await work(); }
  finally {
    el.removeAttribute("aria-busy");
    el.removeAttribute("aria-disabled");
    if (el.tagName === "BUTTON") el.disabled = false;
    el.textContent = was;
  }
}
$("#libRefresh").onclick = () => whileBusy($("#libRefresh"), "Refreshing\u2026", () => loadLibrary().then(ok => {
  if (ok) toast("Library refreshed.");
  else if (ok === false && LIB) toast("The library couldn't be read just now. This is the list from before.");
}));
$("#libCheck").onclick = () => whileBusy($("#libCheck"), "Checking\u2026", async () => {
  try { await api("updates", {}); openActivity(); toast("Checking every series for new chapters"); pollJobs(); }
  catch (err) { oops(err); }
});
