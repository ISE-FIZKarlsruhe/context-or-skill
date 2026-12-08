/* Renders the site's figures: every .vl-chart holds a Vega-Lite specification for the light and one for the
   dark theme (written by scripts/build_site_figures.py). The figure is drawn as SVG with tooltips; switching the
   theme draws it again from the other specification. Without JavaScript or the Vega libraries, the caption and
   the data table below each figure still carry the numbers.

   Reading aids: above each figure a toolbar with the figure's reading hint, "Enlarge" (the figure across the
   window, closed with Esc) and "Copy data" (the data table as tab-separated text; copying works where downloads
   are blocked, and vega-embed's own export menu stays). The chart takes keyboard focus and is labelled with its
   caption. Vega measures text when it lays out legends and labels, so the figures are drawn once the site's sans
   (Source Sans 3) has loaded; a figure drawn earlier, after the wait timed out, is drawn again when it arrives. */
(function () {
  "use strict";

  var FONT = '"Source Sans 3"';
  var FONT_WAIT = 2500;                 // ms to wait for the web font before drawing anyway
  var fontsDone = false, waiting = [], large = null;

  function theme() {
    return document.body && document.body.getAttribute("data-md-color-scheme") === "slate" ? "dark" : "light";
  }

  // ── fonts ──────────────────────────────────────────────────────────────────────────────────
  function fontReady() {
    try { return !document.fonts || document.fonts.check("12px " + FONT); } catch (e) { return true; }
  }

  function afterFonts(cb) {
    if (fontsDone) { cb(); return; }
    waiting.push(cb);
    if (waiting.length > 1) return;
    var finish = function () {
      if (fontsDone) return;
      fontsDone = true;
      var cbs = waiting;
      waiting = [];
      for (var i = 0; i < cbs.length; i++) cbs[i]();
    };
    if (!document.fonts || !document.fonts.load) { finish(); return; }
    var loads = [document.fonts.ready];
    ["400 12px ", "600 12px "].forEach(function (f) {
      try { loads.push(document.fonts.load(f + FONT)); } catch (e) { /* the browser cannot load it: draw anyway */ }
    });
    Promise.all(loads).then(finish, finish);
    setTimeout(finish, FONT_WAIT);
  }

  // ── drawing ────────────────────────────────────────────────────────────────────────────────
  function host(el) {
    // the enlarged view reads the specifications of the figure it shows
    if (el.dataset.src) {
      var fig = document.getElementById(el.dataset.src);
      return fig ? fig.querySelector(".vl-chart") : null;
    }
    return el;
  }

  function specFor(el, t) {
    var h = host(el);
    var src = h && (h.querySelector("script.vl-" + t) || h.querySelector("script.vl-light"));
    if (!src) return null;
    try { return JSON.parse(src.textContent); } catch (e) { return undefined; }
  }

  // Panels (a facet with columns) are drawn at their own size, never shrunk to fit: as many columns as the width
  // takes (the designed number, halved until each panel is at least PANEL_MIN wide), sharing the width up to
  // `grow` times their designed width. The space left of the panels holds the y axis.
  var PANEL_MIN = 130, AXIS_ROOM = 64, ACTIONS_ROOM = 40;

  function isPanels(spec) {
    return !!(spec && spec.spec && spec.columns && typeof spec.spec.width === "number");
  }

  function fitPanels(spec, width, grow) {
    var gap = typeof spec.spacing === "number" ? spec.spacing : 20;
    var w0 = spec.spec.width, cols = spec.columns, avail = width - ACTIONS_ROOM;
    var room = function (c) { return (avail - AXIS_ROOM - (c - 1) * gap) / c; };
    while (cols > 1 && room(cols) < PANEL_MIN) cols = Math.max(1, Math.floor(cols / 2));
    spec.columns = cols;
    spec.spec.width = Math.max(Math.min(PANEL_MIN, w0), Math.floor(Math.min(room(cols), w0 * grow)));
    return spec;
  }

  function enlarge(spec, el) {
    var w = el.clientWidth || window.innerWidth * 0.9;
    var room = Math.max(300, window.innerHeight - 280);         // the title, hint and caption take the rest
    if (isPanels(spec)) {
      var w0 = spec.spec.width, h0 = spec.spec.height;
      fitPanels(spec, w, 2.2);
      if (typeof h0 === "number") spec.spec.height = Math.round(h0 * Math.min(1.5, Math.max(1, spec.spec.width / w0)));
    } else if (typeof spec.height === "number") {
      spec.height = Math.round(Math.max(spec.height, Math.min(spec.height * 1.6, room)));
    }
    return spec;
  }

  function render(el, force) {
    var t = theme();
    if (el.dataset.rendering) {                                     // draw again once the running draw ends
      if (force || el.dataset.again !== "force") el.dataset.again = force ? "force" : "1";
      return;
    }
    if (!force && el.dataset.rendered === t) return;
    var spec = specFor(el, t);
    if (spec === null) return;
    var target = el.querySelector(".vl-target");
    if (!target) {
      target = document.createElement("div");
      target.className = "vl-target";
      el.appendChild(target);
    }
    if (typeof window.vegaEmbed !== "function") {
      target.textContent = "The figure needs JavaScript and the Vega libraries; its numbers are in the data table below.";
      return;
    }
    if (spec === undefined) {
      target.textContent = "Figure specification could not be read.";
      return;
    }
    if (el.classList.contains("vl-chart--large")) spec = enlarge(spec, el);
    else if (isPanels(spec)) spec = fitPanels(spec, el.clientWidth || 600, 1.4);
    el._width = el.clientWidth;
    if (el._vega) { try { el._vega.finalize(); } catch (e) { /* already gone */ } el._vega = null; }
    el.dataset.rendering = t;
    var withFont = fontReady();
    var fig = host(el) && host(el).closest("figure");
    window.vegaEmbed(target, spec, {
      renderer: "svg",
      actions: { export: true, source: false, compiled: false, editor: false },
      downloadFileName: (fig && fig.id) || "figure",
      tooltip: { theme: t === "dark" ? "dark" : "light" }
    }).then(function (res) {
      el._vega = res;
      el.dataset.rendered = t;
      if (withFont) delete el.dataset.fontless; else el.dataset.fontless = "1";
      el.style.minHeight = "";
      finished(el);
    }).catch(function (e) {
      target.textContent = "Figure could not be drawn: " + (e && e.message ? e.message : e);
      finished(el);
    });
  }

  function finished(el) {
    delete el.dataset.rendering;
    var again = el.dataset.again;
    delete el.dataset.again;
    if (again) render(el, again === "force");
    else fit(el);
  }

  // a figure wider than its column offers the enlarged view even when it is not marked wide
  function fit(el) {
    if (el._big && el._big.hidden && el.scrollWidth > el.clientWidth + 4) el._big.hidden = false;
  }

  // ── labels, toolbar, copying ───────────────────────────────────────────────────────────────
  function figNumber(fig) {
    var all = document.querySelectorAll(".md-content__inner figure.fig");
    for (var i = 0; i < all.length; i++) if (all[i] === fig) return i + 1;
    return 0;
  }

  function captionOf(fig) {
    var cap = fig && fig.querySelector("figcaption");
    return cap ? cap.textContent.replace(/\s+/g, " ").trim() : "";
  }

  function button(label, title, onClick) {
    var b = document.createElement("button");
    b.type = "button";
    b.className = "fig-btn";
    b.textContent = label;
    b.title = title;
    b.addEventListener("click", onClick);
    return b;
  }

  function say(status, text) {
    status.textContent = text;
    clearTimeout(status._timer);
    status._timer = setTimeout(function () { status.textContent = ""; }, 5000);
  }

  function setup(el) {
    if (el._setup || el.dataset.src) return;
    el._setup = true;
    var fig = el.closest("figure");
    var n = figNumber(fig);
    el.setAttribute("tabindex", "0");
    el.setAttribute("role", "group");
    el.setAttribute("aria-label", (n ? "Figure " + n + ". " : "") + (captionOf(fig) || "Figure"));
    var bar = document.createElement("div");
    bar.className = "fig-tools";
    var hint = el.getAttribute("data-hint");
    if (hint) {
      var h = document.createElement("span");
      h.className = "fig-hint";
      h.textContent = hint;
      bar.appendChild(h);
    }
    var actions = document.createElement("span");
    actions.className = "fig-actions";
    var status = document.createElement("span");
    status.className = "fig-status";
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");
    var big = button("Enlarge", "Show the figure across the window (Esc closes it)", function () { openLarge(el, big); });
    big.hidden = !el.hasAttribute("data-wide");
    var copy = button("Copy data", "Copy the figure's data table as tab-separated text", function () { copyData(fig, status, copy); });
    copy.hidden = !(fig && fig.querySelector("details.fig-data table"));
    actions.appendChild(status);
    actions.appendChild(big);
    actions.appendChild(copy);
    bar.appendChild(actions);
    el.parentNode.insertBefore(bar, el);
    el._big = big;
  }

  function tableText(table) {
    var lines = [], trs = table.querySelectorAll("tr");
    for (var i = 0; i < trs.length; i++) {
      var cells = trs[i].querySelectorAll("th, td"), row = [];
      for (var j = 0; j < cells.length; j++) row.push(cells[j].textContent.replace(/\s+/g, " ").trim());
      lines.push(row.join("\t"));
    }
    return lines.join("\n") + "\n";
  }

  function copyText(text, keep) {
    var api = navigator.clipboard && window.isSecureContext
      ? navigator.clipboard.writeText(text) : Promise.reject(new Error("no clipboard"));
    return api.catch(function () {                                   // embedded pages may refuse the API
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.top = "0";
      ta.style.left = "-9999px";
      document.body.appendChild(ta);
      ta.select();
      var ok = false;
      try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
      document.body.removeChild(ta);
      if (keep) keep.focus();
      if (!ok) throw new Error("copy refused");
    });
  }

  function copyData(fig, status, btn) {
    var table = fig && fig.querySelector("details.fig-data table");
    if (!table) return;
    var rows = table.querySelectorAll("tbody tr").length;
    copyText(tableText(table), btn).then(function () {
      say(status, "Copied " + rows + " rows as tab-separated text.");
    }, function () {
      var details = fig.querySelector("details.fig-data");
      if (details) details.open = true;                              // last resort: select the table for the reader
      var range = document.createRange();
      range.selectNodeContents(table);
      var sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
      say(status, "The browser refused to copy. The table is selected: press Ctrl+C (Cmd+C on a Mac).");
    });
  }

  // ── the enlarged view ──────────────────────────────────────────────────────────────────────
  function hideTooltip() {
    var tip = document.getElementById("vg-tooltip-element");
    if (tip) tip.classList.remove("visible");
  }

  function openLarge(el, opener) {
    closeLarge();
    var fig = el.closest("figure");
    if (!fig || !fig.id) return;
    var n = figNumber(fig);
    var wrap = document.createElement("div");
    wrap.className = "fig-overlay";
    wrap.setAttribute("role", "dialog");
    wrap.setAttribute("aria-modal", "true");
    wrap.setAttribute("aria-labelledby", "fig-overlay-title");
    var panel = document.createElement("div");
    panel.className = "fig-overlay__panel md-typeset";
    var head = document.createElement("div");
    head.className = "fig-overlay__head";
    var title = document.createElement("p");
    title.className = "fig-overlay__title";
    title.id = "fig-overlay-title";
    title.textContent = n ? "Figure " + n : "Figure";
    var close = button("Close", "Close the enlarged figure (Esc)", closeLarge);
    head.appendChild(title);
    head.appendChild(close);
    panel.appendChild(head);
    var hint = el.getAttribute("data-hint");
    if (hint) {
      var h = document.createElement("p");
      h.className = "fig-hint";
      h.textContent = hint;
      panel.appendChild(h);
    }
    var chart = document.createElement("div");
    chart.className = "vl-chart vl-chart--large";
    chart.dataset.src = fig.id;
    chart.setAttribute("tabindex", "0");
    chart.setAttribute("role", "group");
    chart.setAttribute("aria-label", title.textContent + ". " + captionOf(fig));
    panel.appendChild(chart);
    var cap = document.createElement("p");
    cap.className = "fig-overlay__caption";
    cap.textContent = captionOf(fig);
    panel.appendChild(cap);
    wrap.appendChild(panel);
    wrap.addEventListener("click", function (e) { if (e.target === wrap) closeLarge(); });
    document.body.appendChild(wrap);
    document.documentElement.classList.add("fig-overlay-open");
    large = { wrap: wrap, chart: chart, opener: opener };
    document.addEventListener("keydown", onKey, true);
    close.focus();
    render(chart, true);
  }

  function closeLarge() {
    if (!large) return;
    var l = large;
    large = null;
    document.removeEventListener("keydown", onKey, true);
    if (l.chart._vega) { try { l.chart._vega.finalize(); } catch (e) { /* already gone */ } }
    if (l.wrap.parentNode) l.wrap.parentNode.removeChild(l.wrap);
    document.documentElement.classList.remove("fig-overlay-open");
    hideTooltip();
    if (l.opener) l.opener.focus();
  }

  function onKey(e) {
    if (!large) return;
    if (e.key === "Escape" || e.key === "Esc") {
      e.preventDefault();
      e.stopPropagation();
      closeLarge();
      return;
    }
    if (e.key !== "Tab") return;                                     // keep the focus inside the dialog
    var f = large.wrap.querySelectorAll('button:not([hidden]), [href], [tabindex]:not([tabindex="-1"]), summary');
    if (!f.length) return;
    var first = f[0], last = f[f.length - 1], at = document.activeElement;
    if (!large.wrap.contains(at)) { e.preventDefault(); first.focus(); }
    else if (e.shiftKey && at === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && at === last) { e.preventDefault(); first.focus(); }
  }

  // ── start ──────────────────────────────────────────────────────────────────────────────────
  function renderAll() {
    var charts = document.querySelectorAll(".vl-chart");
    for (var i = 0; i < charts.length; i++) setup(charts[i]);
    afterFonts(function () {
      var all = document.querySelectorAll(".vl-chart");
      for (var j = 0; j < all.length; j++) render(all[j]);
    });
  }

  if (typeof window.document$ !== "undefined" && window.document$.subscribe) {
    window.document$.subscribe(renderAll);
  } else if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", renderAll);
  } else {
    renderAll();
  }

  // the font arrived after a figure was drawn without it: draw that figure again
  if (document.fonts && document.fonts.addEventListener) {
    document.fonts.addEventListener("loadingdone", function () {
      if (!fontReady()) return;
      var stale = document.querySelectorAll(".vl-chart[data-fontless]");
      for (var i = 0; i < stale.length; i++) render(stale[i], true);
    });
  }

  // charts of the container's width follow it by themselves; panels are laid out again when the width changes
  var resizing = null;
  window.addEventListener("resize", function () {
    clearTimeout(resizing);
    resizing = setTimeout(function () {
      var charts = document.querySelectorAll(".vl-chart");
      for (var i = 0; i < charts.length; i++) {
        var el = charts[i];
        if (el.dataset.rendered && Math.abs(el.clientWidth - (el._width || 0)) > 24 && isPanels(specFor(el, theme()))) {
          render(el, true);
        } else {
          fit(el);
        }
      }
    }, 200);
  });

  // the palette toggle sets data-md-color-scheme on <body>: draw the figures again in the other theme
  var observe = function () {
    new MutationObserver(renderAll).observe(document.body, { attributes: true, attributeFilter: ["data-md-color-scheme"] });
  };
  if (document.body) observe(); else document.addEventListener("DOMContentLoaded", observe);
})();
