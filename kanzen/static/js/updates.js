"use strict";
/* The update bar and Settings > About. */
/* ---------------- updates (installed app) and About ---------------- */
let UPD = null, updSnoozed = "";
const fmtBuild = b => {      // build stamps are UTC "YYYYmmddHHMMSS": show them in local time
  if (!b || b.length < 12) return b || "";
  const d = new Date(Date.UTC(+b.slice(0, 4), +b.slice(4, 6) - 1, +b.slice(6, 8), +b.slice(8, 10), +b.slice(10, 12)));
  return d.toLocaleString(undefined, {year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit"});
};
async function checkUpdate() {
  try { UPD = await api("update"); } catch (e) { return; }
  if (UPD.failed && !checkUpdate.told) {      // the last "Restart and update" didn't go through: say so once
    checkUpdate.told = true;
    tell("The update wasn't installed", `${UPD.failed} Details are in ${UPD.log}`);
  }
  const a = UPD.available;
  if (a && a.build !== updSnoozed) {
    $("#updateText").textContent = a.kind === "stable" ? `${APP} ${a.version} is out.`
      : a.kind === "nightly" ? `A newer nightly build is out (${fmtBuild(a.build)}).`
      : `A new version is ready: ${a.version}, built ${fmtBuild(a.build)}.`;
    $("#updateGo").textContent = a.notify_only ? "Download" : "Restart and update";   // a Mac opens the release page
    $("#updateBar").classList.remove("hidden");
  } else $("#updateBar").classList.add("hidden");
  renderAbout();
}
function renderAbout() {
  if (!CFG) return;
  const c = UPD?.current;
  $("#about").innerHTML = `<b>${esc(APP)} ${esc(CFG.app_version)}</b>${c?.build ? `, built ${esc(fmtBuild(c.build))}` : ""}${c?.commit ? ` (${esc(c.commit)})` : ""}.
    ${esc(APP)} keeps your manga in order, turns it into books for your e-reader, and lets you read it here.
    There's nothing to sign up for, and it doesn't report anything about you or how you use it.<br>
    ${CFG.desktop ? "Running as an app" : "Running in a browser tab"} on ${esc(CFG.platform)}.<br>
    Settings and reading progress are kept in <span class="mono">${esc(CFG.data_dir)}</span>${UPD?.enabled && UPD.source ? `<br>Updates come from <span class="mono">${esc(UPD.source)}</span>` : ""}`;
  // a build from GitHub chooses where its updates come from; a build of your own updates from its build folder
  $("#updatesRow").classList.toggle("hidden", UPD?.kind !== "release");
  $("#updatesHint").textContent = CFG.updates === "off" ? `${APP} won't look for new versions.`
    : UPD?.notify_only ? `${APP} looks on GitHub when it starts and every few hours, and tells you when there is a new version to download.`
    : `${APP} looks on GitHub when it starts and every few hours, and asks before installing anything.`;
}
$("#updateLater").onclick = () => { updSnoozed = UPD?.available?.build || ""; $("#updateBar").classList.add("hidden"); };
$("#updateGo").onclick = async () => {
  if (UPD?.available?.notify_only) return openUrl(UPD.available.page);    // a Mac downloads it from GitHub itself
  const release = UPD?.kind === "release", was = $("#updateText").textContent;
  $$("#updateBar button").forEach(b => b.disabled = true);
  if (release) $("#updateText").textContent = "Downloading the update. This can take a minute.";
  try {
    await api("update", {});
    $("#updateText").textContent = release ? `Installing. ${APP} closes and opens again in about a minute.`
      : `Updating. ${APP} opens again in a few seconds.`;
  } catch (err) {
    $$("#updateBar button").forEach(b => b.disabled = false);
    $("#updateText").textContent = `The update wasn't installed: ${String(err.message || err).replace(/[.\s]+$/, "")}. ${was}`;
    $("#updateGo").focus();
  }
};
// "What's new": shown once after an update, so changes are noticed. Each release adds its own entry here
// (see docs/release-process.md). A new install records its version without showing anything.
const WHATS_NEW = {
  "1.2.0": [
    "You choose which download sites Kanzen may use, in Settings > Sites.",
    "Downloads and conversions say about how long is left, on the series page as well as in Activity.",
    "A book that was just made glows once on its series page, and a message says when work is finished.",
    `${navigator.platform.startsWith("Mac") ? "Cmd" : "Ctrl"}+, opens Settings, ${navigator.platform.startsWith("Mac") ? "Cmd" : "Ctrl"}+F finds, and Back leaves a series page.`,
  ],
};
function showNews() {
  const v = CFG?.app_version, seen = CFG?.seen_version;
  if (!v || seen === v) return;
  const notes = WHATS_NEW[v];
  if (!seen || CFG.first_run || !notes) { saveSettings({seen_version: v}).catch(() => {}); return; }   // nothing to tell
  $("#newsTitle").textContent = `New in ${APP} ${v}`;
  $("#newsList").innerHTML = notes.map(n => `<li>${esc(n)}</li>`).join("");
  $("#newsCard").classList.remove("hidden");
}
$("#newsOk").onclick = () => { $("#newsCard").classList.add("hidden"); saveSettings({seen_version: CFG.app_version}).catch(oops); };
