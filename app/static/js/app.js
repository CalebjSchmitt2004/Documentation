/* Documentation — UI behaviour (vanilla JS, no build step) */
(function () {
  "use strict";

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  /* --------------------------------- theme -------------------------------- */
  const KEY_THEME = "itg.theme";
  function applyTheme(theme) {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem(KEY_THEME, theme); } catch (e) {}
    fetch("/prefs/theme", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ theme })
    }).catch(() => {});
  }
  try {
    const saved = localStorage.getItem(KEY_THEME);
    if (saved) document.documentElement.dataset.theme = saved;
  } catch (e) {}
  const themeBtn = $("#theme-toggle");
  if (themeBtn) {
    themeBtn.addEventListener("click", () => {
      applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
    });
  }

  /* -------------------------------- sidebar ------------------------------- */
  const sidebar = $("#sidebar");
  const KEY_SIDEBAR = "itg.sidebar";
  try {
    if (localStorage.getItem(KEY_SIDEBAR) === "collapsed" && window.innerWidth > 860) {
      sidebar.classList.add("collapsed");
    }
  } catch (e) {}

  const toggle = $("#sidebar-toggle");
  if (toggle) {
    toggle.addEventListener("click", () => {
      if (window.innerWidth <= 860) {
        sidebar.classList.toggle("mobile-open");
        if (typeof hideNavTip === "function") hideNavTip();
      } else {
        sidebar.classList.toggle("collapsed");
        if (typeof hideNavTip === "function") hideNavTip();
        try {
          localStorage.setItem(KEY_SIDEBAR,
            sidebar.classList.contains("collapsed") ? "collapsed" : "open");
        } catch (e) {}
      }
    });
  }

  $$(".nav-org").forEach((node) => {
    const link = node.querySelector(":scope > .nav-item");
    if (!link) return;
    link.addEventListener("click", (ev) => {
      if (sidebar.classList.contains("collapsed")) return;
      ev.preventDefault();
      node.classList.toggle("open");
    });
  });

  /* ------------------ tooltips for the collapsed sidebar ------------------ */
  /* When the rail is collapsed only icons are visible, so hovering (or
     tab-focusing) an item shows its label. The bubble lives on <body> so the
     sidebar's own overflow clipping cannot cut it off, and the text comes from
     the same span the expanded rail shows — one source of truth per item. */
  const navTip = document.createElement("div");
  navTip.className = "nav-tip";
  navTip.setAttribute("role", "presentation");
  navTip.setAttribute("aria-hidden", "true");
  document.body.appendChild(navTip);
  let navTipFor = null;
  let navTipTimer = null;

  function hideNavTip() {
    clearTimeout(navTipTimer);
    navTipTimer = null;
    navTip.classList.remove("show");
    navTipFor = null;
  }

  /* The visible label of a nav entry, or "" for a section heading/spacer. */
  function navItemLabel(item) {
    if (item.classList.contains("brand")) {
      const name = item.querySelector(".brand-name");
      return name ? name.textContent.replace(/\.$/, "").trim() : "";
    }
    const span = Array.from(item.children).find(
      (el) => el.tagName === "SPAN" &&
        !el.classList.contains("ico") &&
        !el.classList.contains("count") &&
        !el.classList.contains("org-dot")
    );
    if (!span) return "";
    return (span.textContent || "").trim();
  }

  function placeNavTip(item) {
    const label = navItemLabel(item);
    if (!label) return;
    navTipFor = item;
    navTip.textContent = label;
    navTip.classList.add("show");
    const r = item.getBoundingClientRect();
    const box = navTip.getBoundingClientRect();
    const gap = 12;                       // clears the caret
    let top = r.top + r.height / 2 - box.height / 2;
    top = Math.max(6, Math.min(top, window.innerHeight - box.height - 6));
    let left = r.right + gap;
    if (left + box.width > window.innerWidth - 6) {
      left = Math.max(6, r.left - box.width - gap);   // flip to the left
    }
    navTip.classList.toggle("flip", left < r.left);
    navTip.style.top = top + "px";
    navTip.style.left = left + "px";
  }

  /* Short delay so sweeping down the rail does not flash a bubble per icon. */
  function queueNavTip(item) {
    if (!sidebar || !sidebar.classList.contains("collapsed")) return;
    if (item === navTipFor) return;
    clearTimeout(navTipTimer);
    navTip.classList.remove("show");
    navTipFor = null;
    if (!navItemLabel(item)) return;
    navTipTimer = setTimeout(() => placeNavTip(item), 170);
  }

  if (sidebar) {
    sidebar.addEventListener("mouseover", (ev) => {
      const item = ev.target.closest(".nav-item, .brand");
      if (item) queueNavTip(item);
    });
    sidebar.addEventListener("mouseleave", hideNavTip);
    sidebar.addEventListener("focusin", (ev) => {
      const item = ev.target.closest(".nav-item, .brand");
      if (item && sidebar.classList.contains("collapsed")) placeNavTip(item);
    });
    sidebar.addEventListener("focusout", hideNavTip);
    sidebar.addEventListener("click", hideNavTip);
    sidebar.addEventListener("scroll", hideNavTip, { passive: true });
    window.addEventListener("resize", hideNavTip);
  }

  /* -------------------------------- toasts -------------------------------- */
  function toast(message, kind = "info", timeout = 4200) {
    const host = $("#toasts");
    if (!host) return;
    const el = document.createElement("div");
    el.className = "toast " + kind;
    const span = document.createElement("span");
    span.textContent = message;
    el.appendChild(span);
    const close = document.createElement("span");
    close.className = "close";
    close.textContent = "✕";
    close.addEventListener("click", () => el.remove());
    el.appendChild(close);
    host.appendChild(el);
    if (timeout) setTimeout(() => el.remove(), timeout);
    return el;
  }
  window.itgToast = toast;

  $$("[data-autohide]").forEach((el) => {
    setTimeout(() => el.remove(), 5000);
  });
  $$("[data-close-toast]").forEach((btn) => {
    btn.addEventListener("click", () => btn.closest(".toast").remove());
  });

  /* ---------------------------- copy & reveal ----------------------------- */
  document.addEventListener("click", async (ev) => {
    const copyBtn = ev.target.closest("[data-copy]");
    if (copyBtn) {
      ev.preventDefault();
      const value = copyBtn.dataset.copy;
      try {
        await navigator.clipboard.writeText(value);
        toast("Copied to clipboard", "success", 1800);
      } catch (e) {
        const ta = document.createElement("textarea");
        ta.value = value;
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        ta.remove();
        toast("Copied to clipboard", "success", 1800);
      }
      return;
    }

    const revealBtn = ev.target.closest("[data-reveal]");
    if (revealBtn) {
      ev.preventDefault();
      const target = document.getElementById(revealBtn.dataset.reveal);
      if (!target) return;
      const hidden = target.dataset.hidden === "1";
      target.dataset.hidden = hidden ? "0" : "1";
      target.textContent = hidden ? target.dataset.value : "•".repeat(
        Math.min(target.dataset.value.length, 16));
      revealBtn.classList.toggle("revealed", hidden);
      revealBtn.title = hidden ? "Hide" : "Reveal";
      return;
    }

    const closeBtn = ev.target.closest("[data-close-palette]");
    if (closeBtn) { closePalette(); return; }

    const opener = ev.target.closest("[data-open-modal]");
    if (opener) {
      ev.preventDefault();
      const modal = document.getElementById(opener.dataset.openModal);
      if (modal) modal.classList.add("open");
      return;
    }
    const modalClose = ev.target.closest("[data-close-modal]");
    if (modalClose) {
      ev.preventDefault();
      modalClose.closest(".modal-backdrop").classList.remove("open");
      return;
    }
    if (ev.target.classList.contains("modal-backdrop")) {
      ev.target.classList.remove("open");
    }

    const confirmBtn = ev.target.closest("[data-confirm]");
    if (confirmBtn) {
      if (!window.confirm(confirmBtn.dataset.confirm)) ev.preventDefault();
    }
  });

  /* --------------------------- command palette ---------------------------- */
  const palette = $("#palette");
  const paletteInput = $("#palette-input");
  const paletteResults = $("#palette-results");
  let paletteTimer = null;
  let paletteIndex = -1;

  function openPalette() {
    if (!palette) return;
    palette.classList.add("open");
    paletteInput.value = "";
    paletteInput.focus();
    paletteIndex = -1;
  }
  function closePalette() {
    if (palette) palette.classList.remove("open");
  }
  window.itgOpenPalette = openPalette;

  const searchTrigger = $("#search-trigger");
  if (searchTrigger) searchTrigger.addEventListener("click", openPalette);

  document.addEventListener("keydown", (ev) => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName);
    if ((ev.key === "/" && !typing) || ((ev.metaKey || ev.ctrlKey) && ev.key === "k")) {
      ev.preventDefault();
      openPalette();
    } else if (ev.key === "Escape") {
      closePalette();
      $$(".modal-backdrop.open").forEach((m) => m.classList.remove("open"));
    } else if (palette && palette.classList.contains("open")) {
      const items = $$(".palette-item", paletteResults);
      if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
        ev.preventDefault();
        if (!items.length) return;
        paletteIndex += ev.key === "ArrowDown" ? 1 : -1;
        paletteIndex = Math.max(0, Math.min(items.length - 1, paletteIndex));
        items.forEach((it, i) => it.classList.toggle("sel", i === paletteIndex));
        items[paletteIndex].scrollIntoView({ block: "nearest" });
      } else if (ev.key === "Enter") {
        if (paletteIndex >= 0 && items[paletteIndex]) {
          ev.preventDefault();
          window.location.href = items[paletteIndex].getAttribute("href");
        }
      }
    }
  });

  function renderPaletteResults(items, term) {
    paletteResults.innerHTML = "";
    if (!term) {
      const group = document.createElement("div");
      group.className = "palette-group";
      group.textContent = "Quick actions";
      paletteResults.appendChild(group);
      [
        [window.ITG_QUICK_ORGS_LABEL || "Browse organizations",
         window.ITG_QUICK_ORGS_HREF || "/organizations", "building"],
        ["Create a record", "/quick", "plus"],
        ["Open password vault", "/passwords/vault", "lock"],
        ["Activity log", "/activity", "activity"]
      ].forEach(([label, href]) => {
        const a = document.createElement("a");
        a.className = "palette-item";
        a.href = href;
        a.textContent = label;
        paletteResults.appendChild(a);
      });
      return;
    }
    if (!items.length) {
      const empty = document.createElement("div");
      empty.className = "palette-group";
      empty.textContent = "No matches for “" + term + "”";
      paletteResults.appendChild(empty);
      return;
    }
    const grouped = {};
    items.forEach((it) => {
      (grouped[it.label] = grouped[it.label] || []).push(it);
    });
    Object.keys(grouped).forEach((label) => {
      const head = document.createElement("div");
      head.className = "palette-group";
      head.textContent = label;
      paletteResults.appendChild(head);
      grouped[label].forEach((it) => {
        const a = document.createElement("a");
        a.className = "palette-item";
        a.href = it.url;
        const title = document.createElement("span");
        title.textContent = it.title;
        a.appendChild(title);
        const org = document.createElement("span");
        org.className = "org";
        org.textContent = it.organization;
        a.appendChild(org);
        paletteResults.appendChild(a);
      });
    });
    paletteIndex = -1;
  }

  if (paletteInput) {
    paletteInput.addEventListener("input", () => {
      const term = paletteInput.value.trim();
      clearTimeout(paletteTimer);
      if (!term) { renderPaletteResults([], ""); return; }
      paletteTimer = setTimeout(async () => {
        try {
          const res = await fetch("/api/search?q=" + encodeURIComponent(term));
          const json = await res.json();
          renderPaletteResults(json.results || [], term);
        } catch (e) {
          renderPaletteResults([], term);
        }
      }, 160);
    });
  }

  /* --------------------------- drag & drop upload -------------------------- */
  $$(".dropzone").forEach((zone) => {
    const input = document.getElementById(zone.dataset.input);
    if (input) zone.addEventListener("click", () => input.click());
    ["dragenter", "dragover"].forEach((name) =>
      zone.addEventListener(name, (ev) => {
        ev.preventDefault();
        zone.classList.add("drag");
      }));
    ["dragleave", "drop"].forEach((name) =>
      zone.addEventListener(name, (ev) => {
        ev.preventDefault();
        zone.classList.remove("drag");
      }));
    zone.addEventListener("drop", (ev) => {
      if (!input) return;
      input.files = ev.dataTransfer.files;
      zone.querySelector("[data-file-name]").textContent =
        Array.from(input.files).map((f) => f.name).join(", ");
      if (zone.dataset.autosubmit === "1") zone.closest("form").submit();
    });
    if (input) input.addEventListener("change", () => {
      const label = zone.querySelector("[data-file-name]");
      if (label) label.textContent =
        Array.from(input.files).map((f) => f.name + " (" + formatSize(f.size) + ")").join(", ");
      if (zone.dataset.autosubmit === "1" && input.files.length) {
        zone.closest("form").submit();
      }
    });
  });

  function formatSize(bytes) {
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1048576) return (bytes / 1024).toFixed(1) + " KB";
    if (bytes < 1073741824) return (bytes / 1048576).toFixed(1) + " MB";
    return (bytes / 1073741824).toFixed(2) + " GB";
  }
  window.itgFormatSize = formatSize;

  /* ------------------------ table sort by header link ---------------------- */
  $$("th[data-sortable]").forEach((th) => {
    th.style.cursor = "pointer";
    th.addEventListener("click", () => {
      const url = new URL(window.location.href);
      const key = th.dataset.sortable;
      const current = url.searchParams.get("sort");
      const dir = url.searchParams.get("dir") || "asc";
      if (current === key) {
        url.searchParams.set("dir", dir === "asc" ? "desc" : "asc");
      } else {
        url.searchParams.set("sort", key);
        url.searchParams.set("dir", "asc");
      }
      window.location.href = url.toString();
    });
  });

  /* --------------------------- markdown editor ---------------------------- */
  const mdInput = $("[data-markdown-editor]");
  if (mdInput) {
    const wrap = mdInput.closest(".field");
    const bar = document.createElement("div");
    bar.className = "flex wrap";
    bar.style.cssText = "gap:4px;margin-bottom:6px";
    const actions = [
      ["H2", "## "], ["H3", "### "], ["Bold", "**", "**"], ["Italic", "_", "_"],
      ["Link", "[", "](https://)"], ["List", "- "], ["Task", "- [ ] "],
      ["Code", "```\n", "\n```"], ["Table", "| Column | Column |\n| --- | --- |\n|  |  |\n"]
    ];
    actions.forEach(([label, pre, post]) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "btn btn-sm btn-ghost";
      b.textContent = label;
      b.addEventListener("click", () => insertAtCursor(mdInput, pre, post || ""));
      bar.appendChild(b);
    });
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "btn btn-sm btn-ghost";
    toggle.style.marginLeft = "auto";
    toggle.textContent = "Preview";
    bar.appendChild(toggle);
    wrap.insertBefore(bar, mdInput);

    let preview = null;
    toggle.addEventListener("click", async () => {
      if (preview) {
        preview.remove();
        preview = null;
        mdInput.classList.remove("hidden");
        toggle.textContent = "Preview";
        return;
      }
      preview = document.createElement("div");
      preview.className = "doc-body card";
      preview.style.padding = "16px";
      try {
        const res = await fetch("/api/markdown", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text: mdInput.value })
        });
        const json = await res.json();
        preview.innerHTML = json.html || "";
      } catch (e) {
        preview.textContent = "Preview unavailable";
      }
      mdInput.classList.add("hidden");
      mdInput.parentNode.insertBefore(preview, mdInput.nextSibling);
      toggle.textContent = "Edit";
    });
  }

  function insertAtCursor(el, before, after) {
    const start = el.selectionStart;
    const end = el.selectionEnd;
    const value = el.value;
    const selected = value.slice(start, end);
    el.value = value.slice(0, start) + before + selected + after + value.slice(end);
    el.selectionStart = el.selectionEnd = start + before.length + selected.length;
    el.focus();
  }

  /* ------------------------- unsaved-changes guard ------------------------ */
  $$("form[data-dirty-guard]").forEach((form) => {
    let dirty = false;
    form.addEventListener("input", () => { dirty = true; });
    form.addEventListener("submit", () => { dirty = false; });
    window.addEventListener("beforeunload", (ev) => {
      if (dirty) { ev.preventDefault(); ev.returnValue = ""; }
    });
  });

  /* -------------------------- attachment picker --------------------------- */
  $$("[data-file-picker]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const input = document.getElementById(btn.dataset.filePicker);
      if (input) input.click();
    });
  });

  /* ------------------------------ tag input ------------------------------- */
  $$("[data-tags-input]").forEach((input) => {
    const wrap = input.closest(".field");
    const chips = document.createElement("div");
    chips.className = "flex wrap";
    chips.style.marginTop = "6px";
    wrap.appendChild(chips);
    const render = () => {
      chips.innerHTML = "";
      input.value.split(",").map((t) => t.trim()).filter(Boolean).forEach((tag) => {
        const chip = document.createElement("span");
        chip.className = "tag";
        chip.textContent = tag;
        chips.appendChild(chip);
      });
    };
    input.addEventListener("input", render);
    render();
  });

  /* --------------------------- password generator ------------------------- */
  $$("[data-generate-password]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = document.getElementById(btn.dataset.generatePassword);
      if (!target) return;
      const chars = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789!@#$%^&*-_=+";
      const buf = new Uint32Array(20);
      crypto.getRandomValues(buf);
      target.value = Array.from(buf).map((n) => chars[n % chars.length]).join("");
      target.dataset.hidden = "0";
      toast("Password generated", "success", 1600);
    });
  });

  /* ------------------------------- user menu ------------------------------ */
  const userToggle = document.getElementById("user-menu-toggle");
  const userDropdown = document.getElementById("user-dropdown");
  if (userToggle && userDropdown) {
    const setOpen = (open) => {
      userDropdown.hidden = !open;
      userToggle.setAttribute("aria-expanded", open ? "true" : "false");
    };
    userToggle.addEventListener("click", (ev) => {
      ev.stopPropagation();
      setOpen(userDropdown.hidden);
    });
    // click-away and Escape both close it
    document.addEventListener("click", (ev) => {
      if (!userDropdown.hidden && !ev.target.closest("#user-menu")) setOpen(false);
    });
    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape" && !userDropdown.hidden) {
        setOpen(false);
        userToggle.focus();
      }
    });
  }


  /* --------------------------- revision preview --------------------------- */
  (function () {
    const modal = document.getElementById("rev-modal");
    if (!modal) return;
    const body = document.getElementById("rev-body");
    const whenEl = document.getElementById("rev-when");
    const byEl = document.getElementById("rev-by");
    const summary = document.getElementById("rev-summary");
    const restoreForm = document.getElementById("rev-restore-form");

    function esc(text) {
      const d = document.createElement("div");
      d.textContent = text == null ? "" : String(text);
      return d.innerHTML;
    }

    // A cheap word diff: enough to make "what changed" obvious without shipping
    // a diff library. Falls back to whole-string when there is no commonality.
    function diffWords(oldText, newText) {
      const a = String(oldText || "").split(/(\s+)/);
      const b = String(newText || "").split(/(\s+)/);
      const at = (arr, i) => (i < arr.length ? arr[i] : undefined);
      const out = [];
      let i = 0, j = 0;
      while (i < a.length || j < b.length) {
        if (at(a, i) === at(b, j)) { out.push(["same", at(a, i)]); i++; j++; continue; }
        // look ahead for a re-sync point
        let resync = -1;
        for (let k = 1; k <= 6 && resync < 0; k++) {
          if (at(a, i + k) !== undefined && at(a, i + k) === at(b, j)) resync = i + k;
          else if (at(b, j + k) !== undefined && at(b, j + k) === at(a, i)) resync = -(j + k);
        }
        if (resync > 0) {
          while (i < resync) { out.push(["del", at(a, i)]); i++; }
        } else if (resync < 0) {
          const target = -resync;
          while (j < target) { out.push(["ins", at(b, j)]); j++; }
        } else {
          if (i < a.length) { out.push(["del", at(a, i)]); i++; }
          if (j < b.length) { out.push(["ins", at(b, j)]); j++; }
        }
      }
      return out;
    }

    function renderDiff(oldText, newText) {
      const parts = diffWords(oldText, newText);
      const wrap = document.createElement("div");
      wrap.className = "rev-diff";
      let unchangedRun = 0;
      parts.forEach(([kind, text]) => {
        if (text === undefined) return;
        if (kind === "same") {
          unchangedRun++;
          // collapse long stretches of unchanged prose to keep the diff readable
          if (unchangedRun > 24) return;
          wrap.appendChild(document.createTextNode(text));
          return;
        }
        unchangedRun = 0;
        const el = document.createElement("span");
        el.className = kind === "ins" ? "diff-ins" : "diff-del";
        el.textContent = text;
        wrap.appendChild(el);
      });
      return wrap;
    }

    function showRevision(payload, restoreUrl) {
      whenEl.textContent = payload.stamp || "";
      byEl.textContent = payload.by ? "by " + payload.by : "";
      body.innerHTML = "";

      const bits = [];
      if (payload.changed && payload.changed.length) {
        bits.push(payload.changed.length + " field" +
                  (payload.changed.length === 1 ? "" : "s") + " changed");
      }
      if (payload.body_changed) bits.push("body changed");
      summary.textContent = bits.length ? bits.join(" · ") : "No textual difference";

      if (payload.changed && payload.changed.length) {
        const table = document.createElement("table");
        table.className = "data rev-fields";
        const thead = document.createElement("thead");
        thead.innerHTML = "<tr><th>Field</th><th>Was</th><th>Now</th></tr>";
        table.appendChild(thead);
        const tbody = document.createElement("tbody");
        payload.changed.forEach((c) => {
          const tr = document.createElement("tr");
          tr.innerHTML =
            "<td class='mono small'>" + esc(c.field) + "</td>" +
            "<td class='diff-del-cell'>" + (c.old ? esc(c.old) : "<span class='muted'>—</span>") + "</td>" +
            "<td class='diff-ins-cell'>" + (c.new ? esc(c.new) : "<span class='muted'>—</span>") + "</td>";
          tbody.appendChild(tr);
        });
        table.appendChild(tbody);
        body.appendChild(table);
      }

      if (payload.has_body) {
        const heading = document.createElement("div");
        heading.className = "form-section-head mt-14";
        heading.textContent = payload.body_changed
          ? "Body — red is removed, green is added"
          : "Body (unchanged)";
        body.appendChild(heading);

        if (payload.body_changed) {
          body.appendChild(renderDiff(payload.old_body, payload.new_body));
        }

        const details = document.createElement("details");
        details.className = "mt-14";
        const sum = document.createElement("summary");
        sum.className = "small muted";
        sum.textContent = "Show the full revision as it was";
        details.appendChild(sum);
        const rendered = document.createElement("div");
        rendered.className = "doc-body mt-8";
        rendered.innerHTML = payload.old_body_html || "<p class='muted'>Empty.</p>";
        details.appendChild(rendered);
        body.appendChild(details);
      } else if (!payload.changed || !payload.changed.length) {
        const p = document.createElement("p");
        p.className = "muted small mb-0";
        p.textContent = "This revision has no differences from the current version.";
        body.appendChild(p);
      }

      if (restoreUrl && payload.restorable) {
        restoreForm.action = restoreUrl;
        restoreForm.classList.remove("hidden");
      } else {
        restoreForm.classList.add("hidden");
      }

      modal.classList.add("open");
    }

    document.addEventListener("click", async (ev) => {
      const btn = ev.target.closest("[data-rev-preview]");
      if (!btn) return;
      ev.preventDefault();
      body.innerHTML = "<p class='muted small'>Loading…</p>";
      whenEl.textContent = btn.dataset.revTitle || "";
      byEl.textContent = "";
      summary.textContent = "";
      modal.classList.add("open");
      try {
        const res = await fetch(btn.dataset.revPreview, {
          headers: { Accept: "application/json" },
        });
        if (!res.ok) throw new Error("HTTP " + res.status);
        showRevision(await res.json(), btn.dataset.revRestore);
      } catch (err) {
        body.innerHTML = "";
        const p = document.createElement("p");
        p.className = "muted small mb-0";
        p.textContent = "Could not load that revision (" + err.message + ").";
        body.appendChild(p);
      }
    });
  })();

  /* ------------------------------ live expiry ----------------------------- */
  $$("[data-copy-target]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const el = document.getElementById(btn.dataset.copyTarget);
      if (el) {
        try { await navigator.clipboard.writeText(el.dataset.value || el.textContent); }
        catch (e) {}
        toast("Copied", "success", 1500);
      }
    });
  });
})();
