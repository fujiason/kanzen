// Runs before the page is drawn, so the window doesn't flash the wrong theme while settings load.
// js/shell.js keeps "kanzen-theme" in step with the Theme setting (auto, dark or light).
(function () {
  var t = "auto";
  try { t = JSON.parse(localStorage.getItem("kanzen-theme")) || "auto"; } catch (e) { /* first run, or private mode */ }
  var dark = t === "dark" || (t !== "light" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
})();
