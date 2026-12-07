"use strict";
/* The reader. It only uses files on disk (no internet), remembers the page you stopped on and how each
   series is set up, and reads in three layouts: a long strip, one page, or two pages side by side.
   Uses the helpers in core.js; js/library.js and the series page open it with Reader.open(folder, chapterName). */
const Reader = (() => {
  const root = $("#reader"), body = $("#rdBody");
  const R = {
    open: false, folder: "", title: "", list: [], progress: {}, view: {},
    i: 0, page: 0, pages: [], sizes: [],   // the chapter and page being read
    cache: new Map(),                      // chapter index -> {pages, sizes}
    spreads: [],                           // paged layouts: [[0], [1, 2], ...] for the current chapter
    seq: 0, auto: false, paused: false, hover: false, fs: false, pin: null, strip: null,
    first: 0, last: 0, ended: false, busy: false, onClose: null, keep: [],
  };
  const FIT_LABEL = {width: "Fit width", height: "Fit height", original: "Original size"};
  const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
  const paged = () => R.view.mode !== "strip";
  const rtl = () => R.view.direction === "auto" ? CFG?.kcc_opts?.righttoleft !== false : R.view.direction === "rtl";
  const fit = () => paged() ? R.view.fit_paged : R.view.fit;
  const cur = () => R.list[R.i] || {};

  /* ---------------- data ---------------- */
  async function chapter(i) {
    if (!R.cache.has(i)) {
      const r = await api("pages?" + new URLSearchParams({path: R.list[i].path, sizes: 1}));
      R.cache.set(i, {pages: r.pages || [], sizes: r.sizes || []});
    }
    return R.cache.get(i);
  }
  const sizeOf = (c, p) => { const s = c.sizes[p]; return s && s[0] > 0 && s[1] > 0 ? s : null; };
  const isWide = (c, p) => { const s = sizeOf(c, p); return !!s && s[0] > s[1] * 1.05; };
  function preload(c, ps) {                // keeps a few decoded pictures ready, so a turn is instant
    for (const p of ps) {
      if (p < 0 || p >= c.pages.length) continue;
      const im = new Image(); im.decoding = "async"; im.src = fileUrl(c.pages[p]);
      R.keep.push(im);
    }
    if (R.keep.length > 16) R.keep.splice(0, R.keep.length - 16);
  }
  // Two-page layout: the cover alone (if chosen), a wide page alone, everything else in pairs.
  function makeSpreads(c) {
    const n = c.pages.length, out = [];
    if (R.view.mode === "single") { for (let p = 0; p < n; p++) out.push([p]); return out; }
    let p = 0;
    if (R.view.cover_offset && n) { out.push([0]); p = 1; }
    while (p < n) {
      if (isWide(c, p) || p + 1 >= n || isWide(c, p + 1)) { out.push([p]); p++; }
      else { out.push([p, p + 1]); p += 2; }
    }
    return out;
  }
  const spreadIndex = p => Math.max(0, R.spreads.findIndex(s => s.includes(p)));

  /* ---------------- opening and closing ---------------- */
  function backTo(el) {                          // lists are drawn again while reading: find the same control later
    if (!el || el === document.body) return "";
    if (el.id) return "#" + CSS.escape(el.id);
    for (const k of ["readf", "read", "folder"]) if (el.dataset && el.dataset[k] != null) return `[data-${k}="${CSS.escape(el.dataset[k])}"]`;
    return "";
  }
  function refocus() {
    if (R.open) return;
    const el = (R.opener && R.opener.isConnected && R.opener) || (R.openerSel && document.querySelector(R.openerSel))
      || document.querySelector(".navlist a.active");
    if (el && document.activeElement !== el) el.focus({preventScroll: true});
  }
  async function open(folder, name, onClose) {
    let r;
    try { r = await api("readlist?" + new URLSearchParams({folder})); }
    catch (err) { return oops(err); }
    if (!r.chapters.length) return toast("Nothing is downloaded for this series yet.");
    Object.assign(R, {open: true, folder: r.folder, title: r.title || folder, list: r.chapters, progress: r.progress || {},
                      view: {...r.reader}, cache: new Map(), keep: [], auto: false, paused: false, ended: false, onClose});
    const from = document.activeElement;         // where to put the keyboard back when the reader closes
    R.opener = from; R.openerSel = backTo(from);
    const pr = R.progress, done = pr.read || [];
    let i = name ? R.list.findIndex(c => c.name === name) : -1, page = 0;
    if (i < 0) {                           // no chapter asked for: carry on where you stopped
      i = Math.max(0, R.list.findIndex(c => c.name === pr.chapter));
      if (R.list[i].name === pr.chapter) {
        page = pr.page || 0;
        if (done.includes(pr.chapter) && page >= (pr.pages || 0) - 1 && i < R.list.length - 1) { i++; page = 0; }   // finished: the next one
      } else i = Math.max(0, R.list.findIndex(c => !done.includes(c.name)));
    } else if (R.list[i].name === pr.chapter && !done.includes(pr.chapter)) page = pr.page || 0;
    $("#rdTitle").textContent = R.title;
    root.classList.remove("hidden", "panel-on");
    document.body.classList.add("reading");
    closeOverlays();
    applyView();
    root.focus({preventScroll: true});
    wake();
    await go(i, page);
  }
  function close() {
    if (!R.open) return;
    const saved = saveProgress(true) || Promise.resolve();
    setAuto(false);
    if (R.fs) fullscreen(false);
    R.open = false; R.seq++;
    root.classList.add("hidden");
    document.body.classList.remove("reading");
    body.innerHTML = ""; R.strip = null; R.keep = [];
    if (io) io.disconnect();
    clearTimeout(hideTimer);
    const done = R.onClose, folder = R.folder;
    refocus();
    // after the page is saved, so lists show it; and once they are drawn again, back to the same control
    saved.then(() => done && done(folder, R.progress)).catch(() => {}).then(refocus);
  }

  // the width of the reading area without its scrollbar, for "Fit width" in the page modes (see css/reader.css)
  const measure = () => { if (body.clientWidth) root.style.setProperty("--rd-w", body.clientWidth + "px"); };
  new ResizeObserver(measure).observe(body);

  /* ---------------- settings of this series ---------------- */
  let viewTimer = null;
  function applyView() {
    const v = R.view;
    root.dataset.mode = v.mode; root.dataset.fit = fit(); root.dataset.rtl = rtl() ? "1" : "0"; root.dataset.bg = v.background;
    measure();
    root.style.setProperty("--rd-zoom", v.zoom / 100);
    root.style.setProperty("--rd-gap", v.gap + "px");
    $$("#rdMode button").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.mode === v.mode)));
    $("#rdFit").value = fit();
    $("#rdZoomVal").textContent = v.zoom + "%";
    $("#rdSpeed").value = v.speed;
    $("#rdDir").value = v.direction; $("#rdOffset").checked = !!v.cover_offset; $("#rdGap").value = v.gap; $("#rdBg").value = v.background;
    $("#rdOffsetRow").classList.toggle("hidden", v.mode !== "spread");
    $("#rdWheel").checked = !!v.wheel_turns; $("#rdWheelRow").classList.toggle("hidden", v.mode === "strip");
    $("#rdBright").value = v.brightness; $("#rdBrightVal").textContent = v.brightness + "%";
    $("#rdWarm").value = v.warmth; $("#rdWarmVal").textContent = v.warmth + "%";
    root.toggleAttribute("data-tint", v.brightness !== 100 || v.warmth > 0);
    root.style.setProperty("--rd-bright", v.brightness / 100);
    root.style.setProperty("--rd-warm", v.warmth / 100);
    $("#rdDirBtn").textContent = rtl() ? "Right to left" : "Left to right";
    $("#rdDirBtn").title = (rtl() ? "Reading right to left" : "Reading left to right") + ". Click to switch (D)";
    $("#rdGapRow").classList.toggle("hidden", v.mode !== "strip");
    $("#rdSlider").dir = paged() && rtl() ? "rtl" : "ltr";
    $("#rdPrev").title = "Previous chapter ([)"; $("#rdNext").title = "Next chapter (])";
  }
  // Change something, keep your place on the page, and remember it for this series.
  function setView(patch, relayout) {
    const place = placeInStrip();
    Object.assign(R.view, patch);
    if (R.view.mode !== "strip") setAuto(false);
    applyView();
    if (relayout) go(R.i, R.page);
    else if (paged()) fitPaged();
    else restorePlace(place);
    clearTimeout(viewTimer);
    const folder = R.folder, view = {...R.view};
    viewTimer = setTimeout(() => api("readerprefs", {folder, view}).catch(() => {}), 500);
  }
  const zoomBy = d => setView({zoom: clamp(Math.round((R.view.zoom + d) / 10) * 10, 30, 300)});
  function flipDirection() {
    if (!paged()) return flash("The long strip always reads downwards");
    setView({direction: rtl() ? "ltr" : "rtl"}, true);
    flash(rtl() ? "Right to left" : "Left to right");
  }

  /* ---------------- showing a chapter ---------------- */
  async function go(i, page = 0, fromEnd = false) {
    if (i < 0 || i >= R.list.length) return;
    const seq = ++R.seq;
    let c;
    try { c = await chapter(i); } catch (err) { return oops(err); }
    if (seq !== R.seq || !R.open) return;
    R.i = i; R.pages = c.pages; R.sizes = c.sizes; R.ended = false;
    R.page = clamp(fromEnd ? c.pages.length - 1 : page, 0, Math.max(0, c.pages.length - 1));
    if (paged()) {
      R.strip = null;
      R.spreads = makeSpreads(c);
      showSpread();
    } else buildStrip(i, c);
    updateUi(); buildPanel(); saveProgress();
  }
  function imgTag(c, ci, p, lazy) {
    const s = sizeOf(c, p), src = esc(fileUrl(c.pages[p]));
    const st = s ? `--ar:${s[0]}/${s[1]};--w:${s[0]}px` : "";
    return `<img ${lazy ? `data-src="${src}"` : `src="${src}"`} data-ci="${ci}" data-p="${p}" style="${st}" class="${s ? "sized" : ""}" alt="Page ${p + 1}" draggable="false">`;
  }
  function onImgLoad(e) {
    const im = e.target;
    if (im.tagName !== "IMG") return;
    im.classList.add("ok");
    if (!im.classList.contains("sized") && im.naturalWidth) {      // the size wasn't known in advance
      im.style.setProperty("--ar", `${im.naturalWidth}/${im.naturalHeight}`); im.style.setProperty("--w", im.naturalWidth + "px");
      im.classList.add("sized");
    }
    if (R.pin && Date.now() < R.pin.until) R.pin.el.scrollIntoView({block: "start"}); else R.pin = null;
  }
  body.addEventListener("load", onImgLoad, true);
  body.addEventListener("error", e => { if (e.target.tagName === "IMG") e.target.alt = "This page couldn't be opened"; }, true);

  /* ---- one page / two pages ---- */
  function showSpread() {
    const c = R.cache.get(R.i), si = spreadIndex(R.page), set = R.spreads[si] || [];
    R.page = set[0] ?? 0;
    const solo = set.length === 1, wide = solo && isWide(c, set[0]);
    body.innerHTML = c.pages.length
      ? `<div class="rd-paged${solo ? " solo" : ""}${wide ? " wide" : ""}">${set.map(p => imgTag(c, R.i, p, false)).join("")}</div>`
      : `<div class="rd-end"><b>This chapter has no pages</b></div>`;
    fitPaged();
    const next = R.spreads[si + 1] || [], after = R.spreads[si + 2] || [], prev = R.spreads[si - 1] || [];
    preload(c, [...next, ...after, ...prev]);
    if (si >= R.spreads.length - 2 && R.i < R.list.length - 1)       // near the end: get the next chapter ready
      chapter(R.i + 1).then(n => { if (R.open) preload(n, [0, 1, 2]); }).catch(() => {});
  }
  function fitPaged() {                    // start at the top, and at the side the reading direction starts from
    body.scrollTop = 0;
    body.scrollLeft = rtl() ? body.scrollWidth : 0;
  }
  function turn(d) {                       // d = +1 forward, -1 back, in reading order
    if (!paged()) return;
    const si = spreadIndex(R.page) + d;
    if (si < 0) return R.i > 0 ? go(R.i - 1, 0, true).then(() => flash(cur().name)) : flash("This is the first page");
    if (si >= R.spreads.length) return nextChapter(true);
    R.page = R.spreads[si][0];
    showSpread(); updateUi(); saveProgress();
  }
  const lastShown = () => paged() ? Math.max(...(R.spreads[spreadIndex(R.page)] || [R.page])) : R.page;

  /* ---- long strip: this chapter, with the next ones added underneath as you get near them ---- */
  let io = null;
  function buildStrip(i, c) {
    body.innerHTML = `<div class="rd-strip"></div>`;
    R.strip = body.firstChild; R.first = R.last = i;
    R.strip.innerHTML = sectionHtml(i, c, false);
    if (io) io.disconnect();
    io = new IntersectionObserver(es => {
      for (const e of es) if (e.isIntersecting) { const im = e.target; im.src = im.dataset.src; io.unobserve(im); }
    }, {root: body, rootMargin: "150% 0px 300% 0px"});
    watch();
    jumpTo(i, R.page);
  }
  function sectionHtml(i, c, sep) {
    const head = sep ? `<div class="rd-sep" data-ci="${i}" data-sep="1">Next<b>${esc(R.list[i].name)}</b></div>` : "";
    return head + c.pages.map((_, p) => imgTag(c, i, p, true)).join("");
  }
  const watch = () => $$("img[data-src]:not([src])", R.strip).forEach(im => io.observe(im));
  function jumpTo(ci, p) {
    const im = $(`img[data-ci="${ci}"][data-p="${p}"]`, R.strip);
    if (!im) { body.scrollTop = 0; return; }
    if (!im.src) im.src = im.dataset.src;
    R.pin = p > 0 || ci !== R.first ? {el: im, until: Date.now() + 2500} : null;     // hold it while pages above settle
    if (p === 0 && ci === R.first) body.scrollTop = 0; else im.scrollIntoView({block: "start"});
  }
  // The page under a line 30% down the screen, as [chapter, page, element].
  function pageAtLine() {
    if (!R.strip) return null;
    const line = body.getBoundingClientRect().top + body.clientHeight * 0.3;
    let hit = null;
    for (const im of R.strip.querySelectorAll("img")) {
      if (im.getBoundingClientRect().top <= line) hit = im; else break;
    }
    return hit || R.strip.querySelector("img");
  }
  function placeInStrip() {
    if (paged() || !R.strip) return null;
    const im = pageAtLine();
    if (!im) return null;
    const r = im.getBoundingClientRect(), top = body.getBoundingClientRect().top;
    return {im, frac: (top - r.top) / Math.max(1, r.height)};
  }
  function restorePlace(place) {
    if (!place || !place.im.isConnected) return;
    const r = place.im.getBoundingClientRect(), top = body.getBoundingClientRect().top;
    body.scrollTop += r.top - top + place.frac * r.height;
  }
  // Add or remove chapters without the page you are looking at moving.
  function steady(change) {
    const anchor = pageAtLine(), before = anchor ? anchor.getBoundingClientRect().top : 0;
    change();
    if (anchor && anchor.isConnected) body.scrollTop += anchor.getBoundingClientRect().top - before;
  }
  async function extend(dir) {
    if (R.busy || !R.strip) return;
    const i = dir > 0 ? R.last + 1 : R.first - 1;
    if (i < 0) return;
    if (i >= R.list.length) {
      if (!R.ended) {
        R.ended = true;
        R.strip.insertAdjacentHTML("beforeend", `<div class="rd-end"><b>You're up to date</b>That was the last downloaded chapter.<div class="row center" style="margin-top:1rem"><button class="rd-btn rd-wide" data-rd-close>Close the reader</button></div></div>`);
      }
      return;
    }
    R.busy = true;
    const seq = R.seq;
    try {
      const c = await chapter(i);
      if (seq !== R.seq || !R.strip) return;
      steady(() => {
        if (dir > 0) { R.strip.insertAdjacentHTML("beforeend", sectionHtml(i, c, true)); R.last = i; }
        else {
          const first = R.strip.firstElementChild;
          if (first && !first.dataset.sep) first.insertAdjacentHTML("beforebegin", `<div class="rd-sep" data-ci="${R.first}" data-sep="1">Next<b>${esc(R.list[R.first].name)}</b></div>`);
          R.strip.insertAdjacentHTML("afterbegin", sectionHtml(i, c, false)); R.first = i;
        }
        // keep at most three chapters in the page
        while (R.last - R.first > 2) {
          const drop = dir > 0 ? R.first : R.last;
          $$(`[data-ci="${drop}"]`, R.strip).forEach(n => n.remove());
          if (dir > 0) { R.first++; R.strip.querySelector("[data-sep]")?.matches(`[data-ci="${R.first}"]`) && R.strip.querySelector("[data-sep]").remove(); }
          else { R.last--; R.ended = false; R.strip.querySelector(".rd-end")?.remove(); }
        }
      });
      watch();
    } catch (err) { /* the folder went away: stay on what is shown */ }
    finally { R.busy = false; }
  }
  let scrollRaf = 0;
  function onScroll() {
    if (scrollRaf || paged() || !R.strip) return;
    scrollRaf = requestAnimationFrame(() => {
      scrollRaf = 0;
      if (paged() || !R.strip || !R.open) return;
      const im = pageAtLine();
      const room = body.scrollHeight - body.scrollTop - body.clientHeight;
      if (im) {
        let ci = +im.dataset.ci, p = +im.dataset.p;
        if (room < 4 && R.last === R.list.length - 1) {            // the very bottom: the last page counts as reached
          ci = R.last; p = Math.max(0, R.cache.get(ci).pages.length - 1);
        }
        if (ci !== R.i || p !== R.page) {
          const read = ci > R.i ? {[cur().name]: true} : null;      // scrolled past the end of a chapter
          if (ci !== R.i) { const c = R.cache.get(ci); R.i = ci; R.pages = c.pages; R.sizes = c.sizes; }
          R.page = p; updateUi(); if (read || ci !== +$("#rdPanelList").dataset.cur) buildPanel();
          saveProgress(false, read);
        }
      }
      if (room < body.clientHeight * 2.5) extend(1);
      else if (body.scrollTop < body.clientHeight * 1.5 && R.first > 0) extend(-1);
    });
  }
  body.addEventListener("scroll", onScroll, {passive: true});

  /* ---------------- moving around ---------------- */
  function scrollBy(dy) {
    R.pin = null;
    body.scrollBy({top: dy, behavior: R.auto || reduced() ? "auto" : "smooth"});
  }
  const canScroll = dir => dir > 0 ? body.scrollTop + body.clientHeight < body.scrollHeight - 2 : body.scrollTop > 2;
  function step(d, big) {                  // d = +1 forward, -1 back
    if (!paged()) return scrollBy(d * body.clientHeight * (big ? 0.9 : 0.18));
    if (canScroll(d)) return scrollBy(d * body.clientHeight * (big ? 0.9 : 0.25));
    turn(d);
  }
  function toPage(p) {
    p = clamp(p, 0, Math.max(0, R.pages.length - 1));
    if (paged()) { R.page = p; showSpread(); updateUi(); saveProgress(); }
    else { R.page = p; jumpTo(R.i, p); updateUi(); saveProgress(); }
  }
  function nextChapter(fromTurn) {
    if (R.i >= R.list.length - 1) { wake(); return flash("This is the last chapter", "Nothing after it is on this computer."); }
    const read = {[cur().name]: true};
    return go(R.i + 1, 0).then(() => { if (fromTurn) saveProgress(false, read); flash(cur().name); });
  }
  const prevChapter = () => R.i > 0 ? go(R.i - 1, 0).then(() => flash(cur().name)) : flash("This is the first chapter");

  /* ---------------- auto-scroll (long strip) ---------------- */
  let raf = 0, lastTs = 0, acc = 0;
  function setAuto(on) {
    on = !!on && !paged() && R.open;
    R.auto = on; R.paused = false;
    $("#rdAuto").setAttribute("aria-pressed", String(on));
    $("#rdAutoIcon").setAttribute("href", on ? "#i-pause" : "#i-play");
    $("#rdAuto").title = on ? "Stop auto-scroll (A)" : "Auto-scroll (A)";
    cancelAnimationFrame(raf);
    if (on) { lastTs = 0; acc = 0; R.pin = null; raf = requestAnimationFrame(tick); }
  }
  function tick(ts) {
    if (!R.auto) return;
    const dt = lastTs ? Math.min(100, ts - lastTs) : 0;
    lastTs = ts;
    if (!R.paused && !R.hover && !document.hidden) {
      acc += R.view.speed * dt / 1000;
      const whole = Math.floor(acc);
      if (whole > 0) { body.scrollTop += whole; acc -= whole; }
      if (R.ended && body.scrollTop + body.clientHeight >= body.scrollHeight - 2) { setAuto(false); wake(); return; }
    }
    raf = requestAnimationFrame(tick);
  }
  function pauseAuto(toggle) {
    if (!R.auto) return false;
    R.paused = toggle ? !R.paused : true;
    flash(R.paused ? "Auto-scroll paused" : "Auto-scroll on", R.paused ? "Press Space to carry on" : "");
    return true;
  }

  /* ---------------- toolbars that hide while you read ---------------- */
  let hideTimer = null;
  const overlayOpen = () => root.classList.contains("panel-on") || !$("#rdPop").classList.contains("hidden") || !$("#rdHelp").classList.contains("hidden")
    || !$("#rdGrid").classList.contains("hidden");
  function wake(ms = 2600) {
    root.classList.remove("chrome-off");
    clearTimeout(hideTimer);
    hideTimer = setTimeout(() => {
      if (!R.open) return;
      if (R.hover || overlayOpen() || root.querySelector(".rd-chrome :focus-visible, .rd-chrome select:focus")) return wake(ms);
      root.classList.add("chrome-off");
    }, ms);
  }
  const toggleChrome = () => root.classList.contains("chrome-off") ? wake(4000) : (clearTimeout(hideTimer), root.classList.add("chrome-off"));
  let lastMove = [0, 0];
  root.addEventListener("mousemove", e => {
    if (Math.abs(e.clientX - lastMove[0]) + Math.abs(e.clientY - lastMove[1]) < 6) return;
    lastMove = [e.clientX, e.clientY];
    wake();
  });
  for (const id of ["rdTop", "rdBottom", "rdPanel", "rdPop", "rdGrid"]) {
    $("#" + id).addEventListener("mouseenter", () => { R.hover = true; });
    $("#" + id).addEventListener("mouseleave", () => { R.hover = false; });
  }
  function closeOverlays() {
    root.classList.remove("panel-on"); $("#rdList").setAttribute("aria-expanded", "false");
    $("#rdPop").classList.add("hidden"); $("#rdMore").setAttribute("aria-expanded", "false");
    $("#rdHelp").classList.add("hidden");
    $("#rdGrid").classList.add("hidden"); $("#rdGridBtn").setAttribute("aria-expanded", "false"); $("#rdGridList").innerHTML = "";
    R.hover = false;
  }
  let flashTimer = null;
  function flash(text, sub = "", ms = 1400) {
    const f = $("#rdFlash");
    f.innerHTML = esc(text) + (sub ? `<small>${esc(sub)}</small>` : "");
    f.classList.remove("hidden");
    clearTimeout(flashTimer); flashTimer = setTimeout(() => f.classList.add("hidden"), ms);
  }

  /* ---------------- what's on screen ---------------- */
  function updateUi() {
    const n = R.pages.length, shown = lastShown();
    $("#rdChap").textContent = cur().name || "";
    const set = paged() ? R.spreads[spreadIndex(R.page)] || [] : [R.page];
    $("#rdPos").textContent = !n ? "No pages" : set.length > 1 ? `${set[0] + 1}–${set[1] + 1} / ${n}` : `${R.page + 1} / ${n}`;
    $("#rdBar").style.width = n ? `${(shown + 1) / n * 100}%` : "0";
    const s = $("#rdSlider"); s.max = Math.max(1, n); s.value = R.page + 1; s.disabled = n < 2;
    $("#rdPrev").disabled = R.i <= 0; $("#rdNext").disabled = R.i >= R.list.length - 1;
  }
  function buildPanel() {
    const done = R.progress.read || [], box = $("#rdPanelList");
    let vol, html = "";
    const sorted = R.list.some(c => c.volume);      // headings only once chapters are sorted into Volume folders
    R.list.forEach((c, i) => {
      if (sorted && c.volume !== vol) { vol = c.volume; html += `<div class="rd-vol">${esc(vol || "Not in a Volume folder yet")}</div>`; }
      const read = done.includes(c.name), here = i === R.i;
      html += `<div class="rd-ch${here ? " cur" : ""}${read ? " read" : ""}">
        <button type="button" class="mark" data-mark="${i}" aria-pressed="${read}" aria-label="${esc(c.name)} read" title="${read ? "Mark as unread" : "Mark as read"}">${icon("check")}</button>
        <button type="button" class="go" data-i="${i}"${here ? ' aria-current="true"' : ""}><span class="nm">${esc(c.name)}</span>${here && R.pages.length ? `<span class="st">${R.page + 1}/${R.pages.length}</span>` : ""}</button>
        ${i ? `<button type="button" class="upto" data-upto="${i}" title="Mark this chapter and every one before it as read" aria-label="${esc(c.name)}: mark it and every chapter before it as read">Read up to here</button>` : ""}</div>`;
    });
    box.innerHTML = html; box.dataset.cur = R.i;
    const count = done.filter(n => R.list.some(c => c.name === n)).length;
    $("#rdPanelCount").textContent = `${count} of ${R.list.length} read`;
    $("#rdUnreadAll").classList.toggle("hidden", !count);
  }
  function togglePanel(on) {
    const want = on ?? !root.classList.contains("panel-on");
    closeOverlays();
    root.classList.toggle("panel-on", want);
    $("#rdList").setAttribute("aria-expanded", String(want));
    if (want) { buildPanel(); $("#rdPanelList .cur")?.scrollIntoView({block: "center"}); wake(); }
  }

  /* ---------------- saving your place ---------------- */
  let saveTimer = null, pending = null;
  function saveBody(read) {
    return {folder: R.folder, chapter: cur().name, page: lastShown(), pages: R.pages.length, ...(read ? {read} : {})};
  }
  function saveProgress(now, read) {
    if (!R.folder || !cur().name) return;
    clearTimeout(saveTimer);
    pending = saveBody({...(pending?.read || {}), ...(read || {})});
    if (!Object.keys(pending.read).length) delete pending.read;
    const send = () => {
      const b = pending; pending = null;
      return b ? api("progress", b).then(p => { if (b.folder === R.folder) R.progress = p; }).catch(() => {}) : null;
    };
    if (now) return send();
    saveTimer = setTimeout(send, 500);
  }
  window.addEventListener("pagehide", () => {      // the window is closing: save the page right away
    if (!R.open || !R.folder) return;
    navigator.sendBeacon(withToken("/api/progress"), JSON.stringify(pending || saveBody()));
  });
  // read: {chapter name: true or false}. `again` finds the control to put the keyboard back on.
  async function mark(read, again, say) {
    try {
      R.progress = await api("progress", {...saveBody(), read});
      const there = document.activeElement?.closest?.("#rdPanel");
      buildPanel();
      if (there) ($(again) || $("#rdPanelList .cur .go"))?.focus();      // the list was drawn again: stay where you were
      if (say) flash(say);
    } catch (err) { oops(err); }
  }
  const markRead = i => mark({[R.list[i].name]: !(R.progress.read || []).includes(R.list[i].name)}, `#rdPanelList [data-mark="${i}"]`);
  // Every chapter before this one too: for a series you had read somewhere else before.
  const markUpTo = i => mark(Object.fromEntries(R.list.slice(0, i + 1).map(c => [c.name, true])), `#rdPanelList [data-upto="${i}"]`,
    `${plural(i + 1, "chapter")} marked as read`);
  async function markAllUnread() {
    const n = (R.progress.read || []).length;
    if (!n || !await ask(`Mark every chapter of ${R.title} as unread?`, `${plural(n, "chapter")} marked as read become unread. The page you are on is kept.`, "Mark as unread")) return;
    await mark(Object.fromEntries((R.progress.read || []).map(name => [name, false])), "#rdUnreadAll", "Every chapter is unread");
  }

  /* ---------------- fullscreen ---------------- */
  async function fullscreen(on) {
    const want = on ?? !R.fs;
    try {
      if (CFG?.desktop) R.fs = !!(await api("fullscreen", {on: want})).fullscreen;
      else if (want) { await root.requestFullscreen(); R.fs = true; }
      else { if (document.fullscreenElement) await document.exitFullscreen(); R.fs = false; }
    } catch (e) { R.fs = false; }
    $("#rdFull").setAttribute("aria-pressed", String(R.fs));
  }
  document.addEventListener("fullscreenchange", () => {
    if (CFG?.desktop) return;
    R.fs = !!document.fullscreenElement; $("#rdFull").setAttribute("aria-pressed", String(R.fs));
  });

  /* ---------------- mouse ---------------- */
  // Drag with the mouse to move around a page that is bigger than the window.
  let drag = null, dragged = false;
  body.addEventListener("pointerdown", e => {
    dragged = false;
    if (e.pointerType !== "mouse" || e.button !== 0 || e.target.closest("button")) return;
    if (body.scrollWidth <= body.clientWidth + 1 && body.scrollHeight <= body.clientHeight + 1) return;
    drag = {x: e.clientX, y: e.clientY, left: body.scrollLeft, top: body.scrollTop, moved: false};
  });
  window.addEventListener("pointermove", e => {
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (!drag.moved) {
      if (Math.abs(dx) + Math.abs(dy) < 6) return;
      drag.moved = true; R.pin = null; root.classList.add("dragging");
      if (R.auto && !R.paused) pauseAuto(false);
    }
    body.scrollLeft = drag.left - dx; body.scrollTop = drag.top - dy;
  });
  const endDrag = () => { if (!drag) return; dragged = drag.moved; drag = null; root.classList.remove("dragging"); };
  window.addEventListener("pointerup", endDrag);
  window.addEventListener("pointercancel", endDrag);
  body.addEventListener("click", e => {
    if (dragged) { dragged = false; return; }       // the end of a drag is not a click
    if (e.target.closest("[data-rd-close]")) return close();
    if (overlayOpen()) return closeOverlays();
    if (getSelection()?.toString()) return;
    if (!paged()) return R.auto ? pauseAuto(true) : toggleChrome();
    const x = e.clientX / window.innerWidth;
    if (x > 0.35 && x < 0.65) return toggleChrome();
    turn((x < 0.5) === rtl() ? 1 : -1);          // right-to-left: the left side goes forward
  });
  let wheelAt = 0, wheelHinted = false;
  body.addEventListener("wheel", e => {
    if (e.ctrlKey) { e.preventDefault(); return zoomBy(e.deltaY < 0 ? 10 : -10); }
    R.pin = null;
    if (!paged() || Math.abs(e.deltaY) < Math.abs(e.deltaX)) return;
    const d = e.deltaY > 0 ? 1 : -1;
    if (canScroll(d)) return;                    // a tall page scrolls first
    if (!R.view.wheel_turns) {                   // say once how to turn the page instead
      if (!wheelHinted) { wheelHinted = true; flash("Turn the page with the arrow keys or a click on its side", "Or switch on the mouse wheel in More reader settings", 3500); }
      return;
    }
    e.preventDefault();
    if (Date.now() - wheelAt > 280) { wheelAt = Date.now(); turn(d); }
  }, {passive: false});
  for (const ev of ["pointerdown", "touchstart"]) body.addEventListener(ev, () => { R.pin = null; }, {passive: true});

  /* ---------------- keyboard ---------------- */
  const KEYS = [
    ["← →", "Turn the page, following the reading direction"],
    ["↑ ↓", "Scroll a little"],
    ["Space · PageDown", "Forward one screen"],
    ["Shift+Space · PageUp", "Back one screen"],
    ["Home · End", "First or last page of the chapter"],
    ["[ · ]", "Previous or next chapter"],
    ["C", "Chapter list"],
    ["G", "All pages of this chapter, to jump to one"],
    ["D", "Switch the reading direction (one page and two pages)"],
    ["M", "Change layout: strip, page, two pages"],
    ["+ · − · 0", "Zoom in, zoom out, reset (or Ctrl+wheel). Drag a zoomed page to move it"],
    ["A", "Auto-scroll on or off (long strip). Space pauses it"],
    ["F", "Fullscreen"],
    ["?", "This list"],
    ["Esc", "Close the reader"],
  ];
  $("#rdKeys").innerHTML = KEYS.map(([k, d]) => `<dt>${k.split(" · ").map(x => x.split(" ").map(y => `<kbd>${esc(y)}</kbd>`).join("")).join(" ")}</dt><dd>${esc(d)}</dd>`).join("");
  function toggleHelp(on) {
    const want = on ?? $("#rdHelp").classList.contains("hidden"), was = !$("#rdHelp").classList.contains("hidden");
    closeOverlays();
    $("#rdHelp").classList.toggle("hidden", !want);
    if (want) { wake(); $("#rdHelpClose").focus(); }             // the keyboard goes where the shortcuts are shown
    else if (was) $("#rdHelpBtn").focus();                       // and back to the button that opened them
  }
  // Every page of this chapter, small, to jump to one.
  function toggleGrid(on) {
    const want = on ?? $("#rdGrid").classList.contains("hidden"), was = !$("#rdGrid").classList.contains("hidden");
    closeOverlays();
    if (!want) { if (was) $("#rdGridBtn").focus(); return; }
    const shown = paged() ? R.spreads[spreadIndex(R.page)] || [R.page] : [R.page];
    $("#rdGridTitle").textContent = `${cur().name || ""}: ${plural(R.pages.length, "page")}`;
    $("#rdGridList").innerHTML = R.pages.map((src, p) => `<button type="button" data-gp="${p}"${shown.includes(p) ? ' aria-current="true"' : ""} aria-label="Page ${p + 1}">
      <img src="${esc(fileUrl(src))}" loading="lazy" decoding="async" alt="" draggable="false"><span>${p + 1}</span></button>`).join("");
    $("#rdGrid").classList.remove("hidden"); $("#rdGridBtn").setAttribute("aria-expanded", "true");
    wake();
    const here = $("#rdGridList [aria-current]") || $("#rdGridList button");
    here?.scrollIntoView({block: "center"}); here?.focus({preventScroll: true});
  }
  document.addEventListener("keydown", e => {
    if (!R.open || document.querySelector("dialog[open]")) return;
    const k = e.key, typing = e.target.closest?.("input, select, textarea");
    if (k === "Escape") {
      e.preventDefault();
      if (typing) return e.target.blur();
      return overlayOpen() ? closeOverlays() : close();
    }
    if (typing || e.ctrlKey || e.metaKey || e.altKey) return;
    if (!$("#rdHelp").classList.contains("hidden")) { if (k === "?") toggleHelp(false); return; }
    if (!$("#rdGrid").classList.contains("hidden")) { if (k === "g" || k === "G") { e.preventDefault(); toggleGrid(false); } return; }
    const flip = rtl() && paged();                  // a strip reads downwards: right is always onwards
    const fwd = flip ? "ArrowLeft" : "ArrowRight", back = flip ? "ArrowRight" : "ArrowLeft";
    const moving = [fwd, back, "ArrowDown", "ArrowUp", "PageDown", "PageUp", "Home", "End"].includes(k);
    let used = true;
    if (k === " " && R.auto) pauseAuto(true);                      // Space pauses and resumes auto-scroll
    else if (moving && R.auto && !R.paused) pauseAuto(false);      // any other movement key pauses it
    if (k === " " && R.auto) { /* handled above */ }
    else if (k === fwd) paged() ? turn(1) : step(1, true);
    else if (k === back) paged() ? turn(-1) : step(-1, true);
    else if (k === "ArrowDown") step(1, false);
    else if (k === "ArrowUp") step(-1, false);
    else if (k === " ") step(e.shiftKey ? -1 : 1, true);
    else if (k === "PageDown") step(1, true);
    else if (k === "PageUp") step(-1, true);
    else if (k === "Home") toPage(0);
    else if (k === "End") toPage(R.pages.length - 1);
    else if (k === "[") prevChapter();
    else if (k === "]") nextChapter();
    else if (k === "f" || k === "F") fullscreen();
    else if (k === "a" || k === "A") { if (paged()) flash("Auto-scroll works in the long strip"); else { setAuto(!R.auto); flash(R.auto ? "Auto-scroll on" : "Auto-scroll off"); } }
    else if (k === "c" || k === "C") togglePanel();
    else if (k === "m" || k === "M") { const m = ["strip", "single", "spread"]; setView({mode: m[(m.indexOf(R.view.mode) + 1) % 3]}, true); flash({strip: "Strip", single: "Page", spread: "Two pages"}[R.view.mode]); }
    else if (k === "+" || k === "=") zoomBy(10);
    else if (k === "-" || k === "_") zoomBy(-10);
    else if (k === "0") setView({zoom: 100});
    else if (k === "?") toggleHelp();
    else if (k === "g" || k === "G") toggleGrid();
    else if (k === "d" || k === "D") flipDirection();
    else used = false;
    if (used) { e.preventDefault(); leaveChrome(); }
  });
  // A toolbar button that was clicked keeps the keyboard focus, and a focused toolbar never hides. Once a
  // reading key is used (or the button has done its work), the focus goes back to the pages.
  function leaveChrome() {
    if (!overlayOpen() && document.activeElement?.closest?.(".rd-chrome")) root.focus({preventScroll: true});
  }

  /* ---------------- buttons ---------------- */
  $("#rdClose").onclick = close;
  $("#rdList").onclick = () => togglePanel();
  $("#rdPrev").onclick = prevChapter;
  $("#rdNext").onclick = () => nextChapter();
  $$("#rdMode button").forEach(b => b.onclick = e => { setView({mode: b.dataset.mode}, true); if (e.detail) leaveChrome(); });
  $("#rdFit").onchange = () => { setView(paged() ? {fit_paged: $("#rdFit").value} : {fit: $("#rdFit").value}); $("#rdFit").blur(); flash(FIT_LABEL[fit()]); };
  // e.detail is 0 for a press of Enter or Space: someone using the keyboard stays on the button
  $("#rdZoomIn").onclick = e => { zoomBy(10); if (e.detail) leaveChrome(); };
  $("#rdZoomOut").onclick = e => { zoomBy(-10); if (e.detail) leaveChrome(); };
  $("#rdZoomVal").onclick = e => { setView({zoom: 100}); if (e.detail) leaveChrome(); };
  $("#rdAuto").onclick = () => setAuto(!R.auto);
  $("#rdSpeed").oninput = () => setView({speed: +$("#rdSpeed").value});
  $("#rdSpeed").onchange = () => $("#rdSpeed").blur();
  $("#rdMore").onclick = () => {
    const show = $("#rdPop").classList.contains("hidden");
    closeOverlays();
    $("#rdPop").classList.toggle("hidden", !show); $("#rdMore").setAttribute("aria-expanded", String(show));
  };
  $("#rdDir").onchange = () => setView({direction: $("#rdDir").value}, paged());
  $("#rdOffset").onchange = () => setView({cover_offset: $("#rdOffset").checked}, true);
  $("#rdGap").oninput = () => setView({gap: +$("#rdGap").value});
  $("#rdBg").onchange = () => setView({background: $("#rdBg").value});
  $("#rdWheel").onchange = () => setView({wheel_turns: $("#rdWheel").checked});
  $("#rdBright").oninput = () => setView({brightness: +$("#rdBright").value});
  $("#rdWarm").oninput = () => setView({warmth: +$("#rdWarm").value});
  $("#rdDirBtn").onclick = e => { flipDirection(); if (e.detail) leaveChrome(); };
  $("#rdGridBtn").onclick = () => toggleGrid();
  $("#rdGridClose").onclick = () => toggleGrid(false);
  $("#rdGridList").addEventListener("click", e => {
    const b = e.target.closest("[data-gp]");
    if (b) { toggleGrid(false); toPage(+b.dataset.gp); root.focus({preventScroll: true}); }
  });
  $("#rdUnreadAll").onclick = markAllUnread;
  $("#rdFull").onclick = () => fullscreen();
  $("#rdHelpBtn").onclick = () => toggleHelp();
  $("#rdHelpClose").onclick = () => toggleHelp(false);
  $("#rdHelp").addEventListener("click", e => { if (e.target.id === "rdHelp") toggleHelp(false); });
  $("#rdSlider").oninput = () => toPage(+$("#rdSlider").value - 1);
  $("#rdSlider").onchange = () => $("#rdSlider").blur();
  $("#rdProgress").onclick = e => {
    const r = e.currentTarget.getBoundingClientRect(); let f = (e.clientX - r.left) / r.width;
    if (paged() && rtl()) f = 1 - f;
    toPage(Math.floor(f * R.pages.length));
  };
  $("#rdPanelList").addEventListener("click", e => {
    const m = e.target.closest("[data-mark]"), upto = e.target.closest("[data-upto]");
    if (m) { e.stopPropagation(); return markRead(+m.dataset.mark); }
    if (upto) { e.stopPropagation(); return markUpTo(+upto.dataset.upto); }
    const b = e.target.closest("[data-i]");
    if (b) { togglePanel(false); go(+b.dataset.i, 0); }
  });

  return {open, close, isOpen: () => R.open, state: R};
})();
