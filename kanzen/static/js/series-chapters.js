"use strict";
/* A series' page: the chapters and books tables. */
function renderChapters() {
  $("#chapCount").textContent = S.chapters.length;
  const pr = S.progress || {}, done = pr.read || [];
  $("#chapTable tbody").innerHTML = S.chapters.map(c => {
    const v = planData.assignment[c.name], loc = planData.local[c.name], here = loc !== undefined;
    const mark = pr.chapter === c.name && !done.includes(c.name) ? `<span class="small st-warn">Page ${(+pr.page || 0) + 1} of ${+pr.pages || 0}</span>`
      : done.includes(c.name) ? `<span class="small st-ok">Finished</span>` : "";
    return `<tr><td>${esc(c.name)}</td><td>${v != null ? esc(v) : '<span class="muted">None</span>'}</td>
      <td class="adv-only"><input class="num" type="number" min="1" data-ch="${esc(c.name)}" value="${esc(S.overrides[c.name] ?? "")}" placeholder="Auto" aria-label="Volume for ${esc(c.name)}"></td>
      <td>${here ? `<span class="st-ok">Yes</span>${loc ? ` <span class="muted small">${esc(loc)}</span>` : ""}`
        : planData.in_books?.[c.name] ? `<span class="muted" title="${esc(planData.in_books[c.name])}">In a book</span>` : `<span class="muted">No</span>`}</td>
      <td>${here ? `<button type="button" class="outline secondary small-btn" data-read="${esc(c.name)}" aria-label="Read ${esc(c.name)}">Read</button> ${mark}` : ""}</td></tr>`;
  }).join("") || `<tr><td colspan="5" class="muted">No chapters.</td></tr>`;
  const any = Object.keys(planData.local_paths || {}).length;
  $("#readBtn").classList.toggle("hidden", !any);
  const lp = planData.local_paths || {}, finished = done.includes(pr.chapter);
  $("#readBtn").textContent = !pr.chapter || !lp[pr.chapter] ? "Read"
    : !finished ? `Continue ${pr.chapter}`
    : S.chapters.some(c => lp[c.name] && !done.includes(c.name)) ? "Read next chapter" : "Read again";
}
$("#chapTable").addEventListener("change", e => {
  const inp = e.target.closest("input[data-ch]");
  if (!inp) return;
  const n = parseInt(inp.value, 10);
  if (inp.value.trim() === "" || !(n >= 1)) { delete S.overrides[inp.dataset.ch]; inp.value = ""; } else S.overrides[inp.dataset.ch] = n;
  doPlan().catch(oops);
});
$("#chapTable").addEventListener("click", e => {
  const b = e.target.closest("[data-read]");
  if (b) openReader(b.dataset.read);
});
function renderFiles() {
  const books = planData.books || [];
  $("#filesCount").textContent = books.length;
  $("#filesList").innerHTML = books.length ? books.map(b => `<div class="file-row"><span>${esc(b)}</span>
      <span class="row">${/\.cbz$/i.test(b) ? `<button type="button" class="outline secondary small-btn" data-meta="${esc(b)}">Edit info</button>` : ""}
      <button type="button" class="outline secondary small-btn" data-reveal="${esc(b)}">Show in folder</button></span></div>`).join("")
    : `<p class="muted small">No books yet. Converted volumes appear here.</p>`;
}
$("#filesList").addEventListener("click", e => {
  const sep = planData.series_dir.includes("\\") ? "\\" : "/";
  const r = e.target.closest("[data-reveal]"), m = e.target.closest("[data-meta]");
  if (r) openPath(planData.series_dir + sep + r.dataset.reveal, true);
  if (m) openMeta(planData.series_dir + sep + m.dataset.meta);
});
