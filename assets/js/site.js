/* Progressive enhancement for the portfolio theme. Every feature degrades to
   plain, usable HTML when this script does not run. */
(function () {
  "use strict";

  var root = document.documentElement;
  var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  var prefersDark = window.matchMedia("(prefers-color-scheme: dark)");

  function store(key, value) {
    try {
      if (value === null) localStorage.removeItem(key);
      else localStorage.setItem(key, value);
    } catch (e) { /* storage unavailable: setting lasts for this page only */ }
  }

  /* ---------- theme toggle ---------- */
  function currentTheme() {
    var set = root.getAttribute("data-theme");
    if (set === "light" || set === "dark") return set;
    return prefersDark.matches ? "dark" : "light";
  }

  function initThemeToggle() {
    var btn = document.querySelector(".theme-toggle");
    if (!btn) return;
    function label() {
      var next = currentTheme() === "dark" ? "light" : "dark";
      btn.setAttribute("aria-label", "Switch to " + next + " theme");
      btn.setAttribute("title", "Switch to " + next + " theme");
    }
    btn.hidden = false;
    label();
    btn.addEventListener("click", function () {
      var next = currentTheme() === "dark" ? "light" : "dark";
      // Store nothing when the choice matches the system, so the site keeps
      // following the system setting afterwards.
      var system = prefersDark.matches ? "dark" : "light";
      if (next === system) {
        root.removeAttribute("data-theme");
        store("theme", null);
      } else {
        root.setAttribute("data-theme", next);
        store("theme", next);
      }
      label();
    });
    if (prefersDark.addEventListener) prefersDark.addEventListener("change", label);
  }

  /* ---------- looping explainer videos ---------- */
  function initVideos() {
    var frames = document.querySelectorAll("[data-video]");
    if (!frames.length) return;

    var observer = "IntersectionObserver" in window
      ? new IntersectionObserver(function (entries) {
          entries.forEach(function (entry) {
            var frame = entry.target;
            if (frame.dataset.userPaused === "1" || reduceMotion.matches) return;
            if (entry.isIntersecting) play(frame);
            else pause(frame, false);
          });
        }, { threshold: 0.35 })
      : null;

    function play(frame) {
      var v = frame.querySelector("video");
      var p = v.play();
      if (p && p.catch) p.catch(function () { setState(frame, false); });
    }
    function pause(frame, byUser) {
      frame.querySelector("video").pause();
      if (byUser) frame.dataset.userPaused = "1";
    }
    function setState(frame, playing) {
      var btn = frame.querySelector(".media-toggle");
      frame.classList.toggle("is-playing", playing);
      btn.setAttribute("aria-label", playing ? "Pause animation" : "Play animation");
      btn.setAttribute("aria-pressed", playing ? "true" : "false");
    }

    Array.prototype.forEach.call(frames, function (frame) {
      var v = frame.querySelector("video");
      var btn = frame.querySelector(".media-toggle");
      if (!v || !btn) return;
      v.removeAttribute("controls");
      v.muted = true;
      btn.hidden = false;
      setState(frame, false);

      v.addEventListener("play", function () { setState(frame, true); });
      v.addEventListener("pause", function () { setState(frame, false); });
      v.addEventListener("error", markEmpty, true);
      function markEmpty() { if (v.networkState === 3) frame.classList.add("media-frame--empty"); }

      btn.addEventListener("click", function () {
        if (v.paused) {
          frame.dataset.userPaused = "0";
          play(frame);
        } else {
          pause(frame, true);
        }
      });
      v.addEventListener("click", function () { btn.click(); });

      if (observer && v.hasAttribute("data-autoplay")) observer.observe(frame);
    });

    var onMotionChange = function () {
      if (!reduceMotion.matches) return;
      Array.prototype.forEach.call(frames, function (f) { pause(f, false); });
    };
    if (reduceMotion.addEventListener) reduceMotion.addEventListener("change", onMotionChange);
  }

  /* ---------- track filter ---------- */
  function initFilter() {
    var bar = document.querySelector(".filter");
    if (!bar) return;
    var chips = bar.querySelectorAll(".chip");
    var groups = document.querySelectorAll(".track-group");
    bar.hidden = false;

    function apply(value) {
      Array.prototype.forEach.call(chips, function (c) {
        c.setAttribute("aria-pressed", c.dataset.filter === value ? "true" : "false");
      });
      Array.prototype.forEach.call(groups, function (g) {
        g.hidden = !(value === "all" || g.dataset.track === value);
      });
    }

    bar.addEventListener("click", function (e) {
      var chip = e.target.closest(".chip");
      if (!chip) return;
      var value = chip.dataset.filter;
      apply(value);
      var url = value === "all" ? location.pathname : location.pathname + "#" + value;
      history.replaceState(null, "", url);
    });

    var hash = decodeURIComponent(location.hash.replace(/^#/, ""));
    if (hash && bar.querySelector('[data-filter="' + hash.replace(/"/g, "") + '"]')) apply(hash);
  }

  /* ---------- heading ids, anchors and table of contents ---------- */
  function slugify(text) {
    return text.toLowerCase().trim()
      .replace(/[^\w\s-]/g, "")
      .replace(/\s+/g, "-")
      .replace(/-+/g, "-") || "section";
  }

  function initHeadings() {
    var body = document.querySelector(".layout-deep-dive .deep-body, .layout-project .project-body, .layout-page .prose");
    if (!body) return [];
    var used = {};
    var heads = body.querySelectorAll("h2, h3");
    Array.prototype.forEach.call(heads, function (h) {
      if (!h.id) {
        var base = slugify(h.textContent), id = base, n = 2;
        while (used[id] || document.getElementById(id)) id = base + "-" + n++;
        h.id = id;
      }
      used[h.id] = true;
      if (!h.querySelector(".heading-anchor")) {
        var a = document.createElement("a");
        a.className = "heading-anchor";
        a.href = "#" + h.id;
        a.setAttribute("aria-label", "Link to this section");
        a.textContent = "#";
        h.appendChild(a);
      }
    });
    return heads;
  }

  function headingText(h) {
    var clone = h.cloneNode(true);
    var a = clone.querySelector(".heading-anchor");
    if (a) a.remove();
    return clone.textContent.trim();
  }

  function initToc(heads) {
    var toc = document.querySelector(".toc");
    if (!toc || heads.length < 2) return;
    var list = toc.querySelector(".toc__list");
    var currentSub = null;
    var links = [];

    Array.prototype.forEach.call(heads, function (h) {
      var li = document.createElement("li");
      var a = document.createElement("a");
      a.href = "#" + h.id;
      a.textContent = headingText(h);
      li.appendChild(a);
      links.push({ a: a, h: h });
      if (h.tagName === "H3" && currentSub) {
        currentSub.appendChild(li);
      } else {
        list.appendChild(li);
        currentSub = document.createElement("ol");
        li.appendChild(currentSub);
      }
    });
    Array.prototype.forEach.call(list.querySelectorAll("ol"), function (ol) {
      if (!ol.children.length) ol.remove();
    });
    toc.hidden = false;

    var details = toc.querySelector("details");
    var wide = window.matchMedia("(min-width: 1080px)");
    function syncOpen() { details.open = wide.matches; }
    syncOpen();
    if (wide.addEventListener) wide.addEventListener("change", syncOpen);
    list.addEventListener("click", function (e) {
      if (e.target.closest("a") && !wide.matches) details.open = false;
    });

    if (!("IntersectionObserver" in window)) return;
    var visible = {};
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) { visible[en.target.id] = en.isIntersecting; });
      var active = null;
      for (var i = 0; i < links.length; i++) {
        if (visible[links[i].h.id]) { active = links[i]; break; }
      }
      if (!active) {
        // Nothing in the band: pick the last heading above the viewport.
        for (var j = links.length - 1; j >= 0; j--) {
          if (links[j].h.getBoundingClientRect().top < 0) { active = links[j]; break; }
        }
      }
      links.forEach(function (l) {
        if (l === active) l.a.setAttribute("aria-current", "true");
        else l.a.removeAttribute("aria-current");
      });
    }, { rootMargin: "0px 0px -65% 0px" });
    links.forEach(function (l) { io.observe(l.h); });
  }

  /* ---------- code blocks: language label + copy ---------- */
  var COPY_ICON = '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/></svg>';

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
    return new Promise(function (resolve, reject) {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      var ok = false;
      try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
      ta.remove();
      if (ok) resolve(); else reject(new Error("copy failed"));
    });
  }

  function initCode() {
    var blocks = document.querySelectorAll(".prose div.highlighter-rouge, .prose figure.highlight");
    Array.prototype.forEach.call(blocks, function (block) {
      var pre = block.querySelector("pre");
      if (!pre || block.querySelector(".code-head")) return;
      var lang = "";
      var m = (block.className || "").match(/language-([\w+#-]+)/);
      if (m) lang = m[1];
      if (lang === "plaintext" || lang === "text") lang = "";

      var head = document.createElement("div");
      head.className = "code-head";
      var label = document.createElement("span");
      label.textContent = lang || "code";
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "copy-button";
      btn.innerHTML = COPY_ICON + '<span>Copy</span>';
      btn.setAttribute("aria-label", "Copy code to clipboard");
      var status = btn.querySelector("span");
      btn.addEventListener("click", function () {
        var code = pre.querySelector("code") || pre;
        copyText(code.innerText.replace(/\n$/, "")).then(function () {
          btn.classList.add("is-copied");
          status.textContent = "Copied";
        }, function () {
          status.textContent = "Press Ctrl+C";
        }).then(function () {
          setTimeout(function () { btn.classList.remove("is-copied"); status.textContent = "Copy"; }, 1800);
        });
      });
      head.appendChild(label);
      head.appendChild(btn);
      block.insertBefore(head, block.firstChild);
    });
  }

  function init() {
    initThemeToggle();
    initVideos();
    initFilter();
    initToc(initHeadings());
    initCode();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
