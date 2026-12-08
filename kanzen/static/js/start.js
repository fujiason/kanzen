"use strict";
/* Start: load settings, then draw the first screen. Loaded last. */
/* ---------------- start ---------------- */
(async () => {
  try {
    CFG = await api("settings");
  } catch (err) {
    $("#content").insertAdjacentHTML("afterbegin", `<div class="empty-state"><strong>${esc(APP)} couldn't start</strong>${esc(err.message)}</div>`);
    return;
  }
  applyLook(); renderKccPill();
  await loadSources().catch(oops);
  try { KSCHEMA = await api("kcc/schema"); } catch (e) { KSCHEMA = {groups: [], defaults: {}}; }
  fillSettings(); renderConvert(); renderSteps();
  pollJobs();
  // the first look at GitHub happens in the background: ask again shortly for its answer
  checkUpdate(); setTimeout(checkUpdate, 20 * 1000); setInterval(checkUpdate, 5 * 60 * 1000);
  $("[data-set=updates]").addEventListener("change", () => { setTimeout(checkUpdate, 1500); setTimeout(checkUpdate, 15 * 1000); });
  try { LIB = await api("library"); } catch (e) { LIB = null; }
  showTab(LIB?.length || CFG.first_run ? "library" : "home");
  showNews();
  if (CFG.first_run) runSetup(true);
  else if (onTab("home")) $("#q").focus();
})();
