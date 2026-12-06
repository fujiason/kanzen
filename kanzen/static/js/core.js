"use strict";
/* Helpers shared by every screen (js/*.js) and the reader (js/reader.js). */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const fmt = n => n == null ? "?" : (Number.isInteger(n) ? String(n) : String(+n.toFixed(2)));
const plural = (n, one, many) => `${n} ${n === 1 ? one : (many || one + "s")}`;
const icon = name => `<svg class="ico" aria-hidden="true"><use href="#i-${name}"/></svg>`;
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

// The server only answers this page: every call carries the token the app put in the address it opened
// (…/#tk=<token>). It is taken out of the address at once and kept for this window only, so a reload still has it.
// The page itself never contains it: anything on this computer could ask the server for the page.
const TOKEN = (() => {
  const m = /^#tk=([^&]+)/.exec(location.hash);
  let given = "";
  try { given = m ? decodeURIComponent(m[1]) : ""; } catch (e) { /* not a token: a stray % in the address */ }
  try {
    if (given) {
      sessionStorage.setItem("kanzen-token", given);
      history.replaceState(null, "", location.pathname + location.search);
    }
    return sessionStorage.getItem("kanzen-token") || "";
  } catch (e) { return given; }
})();
const APP = $("meta[name=app-name]")?.content || "";
const AUTH = {"X-App-Token": TOKEN};
// Addresses that can't carry a header (<img>, sendBeacon) carry the token themselves.
const withToken = url => url + (url.includes("?") ? "&" : "?") + "tk=" + encodeURIComponent(TOKEN);
const fileUrl = path => withToken("/api/file?" + new URLSearchParams({path}));
const coverUrl = (title, volume, stamp) => withToken("/api/cover?" + new URLSearchParams({title, volume, ...(stamp ? {t: stamp} : {})}));
const imgUrl = (url, source) => url ? withToken("/api/img?" + new URLSearchParams({source: source || "", url})) : "";

async function api(path, body, raw) {
  let r;
  try {
    r = await fetch("/api/" + path, body === undefined ? {headers: AUTH} : raw
      ? {method: "POST", headers: AUTH, body}
      : {method: "POST", headers: {"Content-Type": "application/json", ...AUTH}, body: JSON.stringify(body)});
  } catch (e) {
    throw new Error(`${APP} isn't responding. Close it and open it again, then try again.`);
  }
  const d = await r.json().catch(() => ({}));
  if (r.status === 403 && d.error === "token") {     // restarted behind this page, or opened by typing the address
    throw new Error(TOKEN ? `${APP} was restarted. Close this window and open ${APP} again.`
                          : `Open ${APP} from its shortcut. This page was opened without its key, so it can't reach the app.`);
  }
  if (!r.ok) throw new Error(d.error || "Something went wrong. Please try again.");
  return d;
}

function toast(msg, ms = 2800) {
  const t = $("#toast");
  t.textContent = msg; t.classList.remove("hidden");
  clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.add("hidden"), ms);
}
const oops = err => toast(err?.message || String(err), 6000);

// A yes/no question in the app's own dialog (window.confirm looks foreign inside the app window).
function ask(title, text, yes = "OK", no = "Cancel") {
  return new Promise(res => {
    const d = $("#askDlg");
    $("#askTitle").textContent = title; $("#askText").textContent = text || "";
    $("#askText").classList.toggle("hidden", !text);
    $("#askYes").textContent = yes; $("#askNo").textContent = no;
    $("#askNo").classList.toggle("hidden", !no);
    const done = v => { d.onclose = null; if (d.open) d.close(); res(v); };
    $("#askYes").onclick = () => done(true);
    $("#askNo").onclick = () => done(false);
    d.onclose = () => res(false);
    d.showModal();
  });
}
const tell = (title, text) => ask(title, text, "OK", "");

// Small saved choices (library view, sort): kept in the browser, not worth a settings round trip.
const store = {
  get(k, d) { try { const v = localStorage.getItem("kanzen-" + k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem("kanzen-" + k, JSON.stringify(v)); } catch (e) { /* private mode */ } },
};
