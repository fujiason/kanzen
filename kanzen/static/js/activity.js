"use strict";
/* The Activity column: jobs, progress, cancel. */
/* ---------------- activity ---------------- */
let jobsSig = "", jobsDrawn = "", jobsWas = {};
// About how long a running job has left, from how fast it has gone so far (after a few items, so it settles)
const jobSeen = {};
function timeLeft(j) {
  if (j.status !== "running" || !j.total || !j.done) return "";
  const now = Date.now(), s = jobSeen[j.id + j.step] ||= {t: now, done: j.done};
  const did = j.done - s.done, secs = (now - s.t) / 1000;
  if (did < 2 || secs < 4) return "";
  const left = (j.total - j.done) * secs / did;
  return left < 45 ? "less than a minute left" : left < 90 ? "about a minute left" : `about ${Math.round(left / 60)} minutes left`;
}
const isActive = j => j.status === "running" || j.status === "queued";
function jobHtml(j) {
  const running = j.status === "running", last = j.lines[j.lines.length - 1] || "";
  const val = j.total ? j.done : (j.status === "done" ? 1 : 0);
  const counter = running && j.total ? `${j.done} of ${j.total} ${esc(j.unit || "")}` : "", left = timeLeft(j);
  const cur = (j.steps || []).indexOf(j.step);
  const steps = (j.steps || []).map((s, idx) => {
    const cls = j.status === "done" || (running && cur > idx) ? "past" : (running && s === j.step ? "now" : "");
    return `<span class="step ${cls}">${STEP_NAMES[s] || esc(s)}</span>`;
  }).join("");
  const state = running ? ({download: "Downloading", organize: "Organizing", convert: "Converting", check: "Checking"}[j.step] || "Working") :
    {queued: "Waiting", done: "Done", error: "Failed", cancelled: "Cancelled"}[j.status] || j.status;
  const dir = j.status === "done" && (j.out_dirs || [])[0];
  const many = (j.steps || []).length > 1;
  return `<div class="job ${esc(j.status)}">
    <div class="jt">${esc(j.series || j.title)}</div>
    <div class="js"><span>${j.series ? esc(j.title) : ""}</span><span class="state">${esc(state)}</span></div>
    ${isActive(j) || j.status === "done" ? `<progress ${running && !j.total ? "" : `value="${val}" max="${j.total || 1}"`}></progress>` : ""}
    ${many || counter ? `<div class="js"><span class="steps">${many ? steps : ""}</span><span>${counter}</span></div>` : ""}
    <div class="jl" title="${esc(last)}">${esc(last || (j.status === "queued" ? "Starts when the one before it finishes" : ""))}</div>
    ${left ? `<div class="jl muted">${esc(left)}</div>` : ""}
    ${!isActive(j) && (j.skipped || []).length ? `<div class="jl jskip">Skipped: book already made (${esc(j.skipped.length > 4 ? plural(j.skipped.length, "volume") : j.skipped.map(v => "v" + String(v).padStart(2, "0")).join(", "))})</div>` : ""}
    <div class="jb">
      <button type="button" class="outline secondary small-btn" data-log="${j.id}">Details</button>
      ${dir ? `<button type="button" class="outline secondary small-btn" data-jdir="${esc(dir)}">Open folder</button>` : ""}
      ${isActive(j) ? `<button type="button" class="outline secondary small-btn" data-cancel="${j.id}">Cancel</button>` : ""}
    </div></div>`;
}
let jobsTimer = 0, jobsBusy = false;
async function pollJobs() {
  try { await readJobs(); }
  finally {                 // every 1.5 s while something runs; seldom when idle or out of sight
    clearTimeout(jobsTimer);
    jobsTimer = setTimeout(pollJobs, document.hidden ? 15000 : jobsBusy ? 1500 : 5000);
  }
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) pollJobs(); });
async function readJobs() {
  let jobs;
  try { jobs = await api("jobs"); } catch (e) { return; }      // the app is closing
  const active = jobs.filter(isActive).length;
  jobsBusy = active > 0;
  lastJobs = jobs;
  const failed = jobs.filter(j => j.status === "error").length;
  $("#jobsSummary").textContent = !jobs.length ? "Nothing running" : active ? `${active} running or waiting` : failed ? `${failed} failed` : "All done";
  $("#activityBadge").textContent = active;
  $("#activityBadge").classList.toggle("hidden", !active);
  $("#jobsClear").classList.toggle("hidden", !jobs.some(j => !isActive(j)));
  const order = {running: 0, queued: 1};
  jobs.sort((a, b) => (order[a.status] ?? 2) - (order[b.status] ?? 2) || b.id - a.id);
  // draw again only when something changed, so a click on a button is never lost to a redraw
  const drawn = JSON.stringify(jobs.map(j => [j.id, j.status, j.step, j.done, j.total, j.lines[j.lines.length - 1], (j.skipped || []).length, timeLeft(j)]));
  // work that finished while you were elsewhere: say so where you are, once
  for (const j of jobs) {
    if (isActive({status: jobsWas[j.id]}) && !isActive(j)) {
      const what = j.series && j.series !== j.title ? `${j.series}, ${j.title}` : j.title;
      if (j.status === "done") toast(`${what}: ${(j.steps || []).includes("convert") ? "ready" : "done"}.`, 4000);
      else if (j.status === "error") toast(`${what} didn't finish. Open Activity for details.`, 6000);
    }
  }
  jobsWas = Object.fromEntries(jobs.map(j => [j.id, j.status]));
  renderRunProgress(jobs);
  if (drawn !== jobsDrawn) {
    jobsDrawn = drawn;
    $("#jobList").innerHTML = jobs.length ? jobs.map(jobHtml).join("") : `<p class="empty muted">Downloads and conversions appear here.</p>`;
  }
  const sig = jobs.map(j => j.id + j.status + j.done).join();
  if (sig !== jobsSig) {
    const finished = jobsSig && jobs.some(j => !isActive(j));
    jobsSig = sig;
    if (S && planData) updateStart();          // a job began or ended: its volumes are (no longer) spoken for
    replan();
    if (finished && onTab("library") && !Reader.isOpen()) loadLibrary();
  }
}
$("#jobList").addEventListener("click", e => {
  const c = e.target.closest("[data-cancel]"), l = e.target.closest("[data-log]"), d = e.target.closest("[data-jdir]");
  if (c) { c.disabled = true; c.textContent = "Cancelling"; api("cancel", {id: +c.dataset.cancel}).then(pollJobs).catch(oops); }
  if (l) showLog(+l.dataset.log);
  if (d) openPath(d.dataset.jdir);
});
pollJobs();
let logFor = null;
// the list is drawn again while Details is open, so the button that opened it is gone: find its successor
$("#logDlg").addEventListener("close", () => setTimeout(() => $(`#jobList [data-log="${logFor}"]`)?.focus(), 0));
async function showLog(id) {
  try {
    logFor = id;
    const j = await api("job?id=" + id);
    $("#logTitle").textContent = j.series ? `${j.series}: ${j.title}` : j.title;
    $("#logPre").textContent = j.lines.join("\n") || "Nothing yet.";
    $("#logDlg").showModal();
    $("#logPre").scrollTop = $("#logPre").scrollHeight;
  } catch (err) { oops(err); }
}
// The series page shows its own job's progress under the Start button, so you needn't open Activity to see it.
const RUN_VERB = {download: "Downloading", organize: "Organizing", convert: "Making books", check: "Checking"};
function renderRunProgress(jobs) {
  const box = $("#runProgress"), j = S && jobs.find(x => isActive(x) && x.series === S.title);
  box.classList.toggle("hidden", !j);
  if (!j) return;
  const bar = box.querySelector("progress");
  if (j.status === "running" && j.total) { bar.max = j.total; bar.value = j.done; } else bar.removeAttribute("value");
  box.querySelector("span").textContent = j.status === "queued" ? "Waiting for the job before it to finish"
    : [RUN_VERB[j.step] || "Working", j.total ? `${j.done} of ${j.total} ${j.unit || ""}`.trim() : "", timeLeft(j)].filter(Boolean).join(" · ");
}
