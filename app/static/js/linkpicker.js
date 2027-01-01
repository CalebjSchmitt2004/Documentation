/* Searchable "link picker" — the replacement for a multi-select that needed
 * Cmd-click to deselect.
 *
 * Two surfaces share this code:
 *   - the form card, where the chips post back as `related_ids`
 *   - the record rail, which POSTs additions straight away
 *
 * Behaviour is driven by data attributes so no per-page scripting is needed:
 *   [data-link-picker]        opens the dialog
 *   [data-link-tokens]        the chip list for a picker (id in data-for)
 *   script[data-link-source]  the JSON payload of pickable records
 */
(function () {
  "use strict";

  // A page may include this script more than once (the base layout loads it,
  // and a partial could too). Two instances would build two dialogs sharing one
  // id and fight over the same chips, so the second include is a no-op.
  if (window.__itgLinkPicker) return;
  window.__itgLinkPicker = true;

  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

  let dialog = null;
  let state = null;   // {target, mode, selected:Set, entries:[], active:0, filter:""}

  /* ------------------------------ payload -------------------------------- */
  function payload() {
    const node = $('script[data-link-source]');
    if (!node) return [];
    try {
      const raw = JSON.parse(node.textContent || "[]");
      // flatten {label, entries:[{value,label,sub,collection}]} groups
      const flat = [];
      (raw || []).forEach((group) => {
        (group.entries || []).forEach((entry) => {
          flat.push({ ...entry, group: group.label });
        });
      });
      return flat;
    } catch (e) {
      return [];
    }
  }

  function iconFor(collection) {
    // A tiny inline glyph per collection keeps the list scannable without
    // pulling the whole icon macro into JS.
    const paths = {
      configurations: "M3 5h18M3 12h18M3 19h18",
      networks: "M12 3v6M6 21v-4a2 2 0 012-2h8a2 2 0 012 2v4",
      racks: "M4 4h16v6H4zM4 14h16v6H4z",
      passwords: "M15 7a4 4 0 11-8 0 4 4 0 018 0zM12 11v6",
      documents: "M6 3h9l3 3v15H6z",
      contacts: "M12 12a4 4 0 100-8 4 4 0 000 8zM4 21v-2a4 4 0 014-4h8a4 4 0 014 4v2",
      locations: "M12 21s7-7 7-12a7 7 0 10-14 0c0 5 7 12 7 12z",
      subnets: "M4 6h16M4 12h16M4 18h16",
    };
    const d = paths[collection] || "M10 13a5 5 0 007.5.5l3-3a5 5 0 00-7-7L12 5";
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("class", "ico");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "2");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(ns, "path");
    path.setAttribute("d", d);
    svg.appendChild(path);
    return svg;
  }

  /* ------------------------------- dialog -------------------------------- */
  function buildDialog() {
    const wrap = document.createElement("div");
    wrap.className = "modal-backdrop";
    wrap.id = "link-picker";
    wrap.innerHTML = [
      '<div class="modal wide lp" role="dialog" aria-modal="true" aria-labelledby="lp-title">',
      '  <div class="modal-head">',
      '    <h2 id="lp-title">Add related items</h2>',
      '    <span class="spacer"></span>',
      '    <button type="button" class="icon-btn" data-lp-close aria-label="Close">',
      '      <svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M18 6L6 18M6 6l12 12"/></svg>',
      "    </button>",
      "  </div>",
      '  <div class="lp-search">',
      '    <svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="8"/><path d="M21 21l-4.35-4.35"/></svg>',
      '    <input type="search" id="lp-input" placeholder="Search by name, type, IP, folder…"',
      '           autocomplete="off" aria-controls="lp-results" aria-describedby="lp-count">',
      "  </div>",
      '  <div class="lp-body">',
      '    <div class="lp-filters" id="lp-filters" role="group" aria-label="Filter by type"></div>',
      '    <div class="lp-results" id="lp-results" role="listbox" aria-multiselectable="true"',
      '         aria-label="Available records" tabindex="-1"></div>',
      "  </div>",
      '  <div class="modal-foot">',
      '    <span class="muted small" id="lp-count" role="status" aria-live="polite">0 selected</span>',
      '    <span class="spacer"></span>',
      '    <button type="button" class="btn" data-lp-close>Cancel</button>',
      '    <button type="button" class="btn btn-primary" id="lp-confirm">Add 0</button>',
      "  </div>",
      "</div>",
    ].join("");
    document.body.appendChild(wrap);
    return wrap;
  }

  function ensureDialog() {
    if (!dialog) dialog = buildDialog();
    return dialog;
  }

  function renderFilters() {
    const host = $("#lp-filters");
    if (!host) return;
    const entries = state.entries;
    const counts = new Map();
    entries.forEach((e) => {
      counts.set(e.collection, (counts.get(e.collection) || 0) + 1);
    });
    host.innerHTML = "";

    const all = document.createElement("button");
    all.type = "button";
    all.className = "lp-filter";
    all.dataset.filter = "";
    all.setAttribute("aria-pressed", state.collection === "" ? "true" : "false");
    all.textContent = "All";
    const allN = document.createElement("span");
    allN.className = "n";
    allN.textContent = String(entries.length);
    all.appendChild(allN);
    host.appendChild(all);

    Array.from(counts.keys())
      .sort()
      .forEach((coll) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "lp-filter";
        btn.dataset.filter = coll;
        btn.setAttribute("aria-pressed", state.collection === coll ? "true" : "false");
        const label = (entries.find((e) => e.collection === coll) || {}).group || coll;
        btn.appendChild(document.createTextNode(label));
        const n = document.createElement("span");
        n.className = "n";
        n.textContent = String(counts.get(coll));
        btn.appendChild(n);
        host.appendChild(btn);
      });
  }

  function visibleEntries() {
    const term = state.filter.toLowerCase();
    return state.entries.filter((e) => {
      if (state.collection && e.collection !== state.collection) return false;
      if (!term) return true;
      const hay = [e.label, e.sub, e.group, e.value].join(" ").toLowerCase();
      return hay.indexOf(term) !== -1;
    });
  }

  function renderResults() {
    const host = $("#lp-results");
    if (!host) return;
    const rows = visibleEntries();
    host.innerHTML = "";

    if (!rows.length) {
      const empty = document.createElement("div");
      empty.className = "lp-empty";
      empty.textContent = state.entries.length
        ? "No matches for “" + state.filter + "”."
        : "There is nothing else in this organization to link to yet.";
      host.appendChild(empty);
      if (state.filter) {
        const clear = document.createElement("button");
        clear.type = "button";
        clear.className = "btn btn-sm";
        clear.textContent = "Clear search";
        clear.addEventListener("click", () => {
          state.filter = "";
          $("#lp-input").value = "";
          renderResults();
        });
        empty.appendChild(document.createElement("br"));
        empty.appendChild(clear);
      }
      state.active = -1;
      return;
    }

    if (state.active >= rows.length) state.active = rows.length - 1;

    rows.forEach((entry, index) => {
      const on = state.selected.has(entry.value);
      const row = document.createElement("button");
      row.type = "button";
      row.className = "lp-row" + (on ? " is-on" : "") + (index === state.active ? " is-active" : "");
      row.setAttribute("role", "option");
      row.setAttribute("aria-selected", on ? "true" : "false");
      row.dataset.value = entry.value;
      row.dataset.index = String(index);

      const tick = document.createElement("span");
      tick.className = "lp-tick";
      tick.setAttribute("aria-hidden", "true");
      tick.innerHTML = on
        ? '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6L9 17l-5-5"/></svg>'
        : "";
      row.appendChild(tick);

      row.appendChild(iconFor(entry.collection));

      const text = document.createElement("span");
      text.className = "lp-text";
      const name = document.createElement("span");
      name.className = "lp-name";
      name.textContent = entry.label || entry.value;
      text.appendChild(name);
      if (entry.sub) {
        const sub = document.createElement("span");
        sub.className = "lp-sub";
        sub.textContent = entry.sub;
        text.appendChild(sub);
      }
      row.appendChild(text);

      const kind = document.createElement("span");
      kind.className = "lp-kind";
      kind.textContent = entry.group || entry.collection;
      row.appendChild(kind);

      host.appendChild(row);
    });
  }

  function renderCount() {
    const n = state.selected.size;
    const count = $("#lp-count");
    if (count) count.textContent = n + " selected";
    const confirm = $("#lp-confirm");
    if (confirm) {
      confirm.textContent = (state.mode === "append" ? "Add " : "Apply ") + n;
      confirm.disabled = state.mode === "append" && n === 0;
    }
  }

  function refresh() {
    renderFilters();
    renderResults();
    renderCount();
  }

  function toggle(value) {
    if (state.selected.has(value)) state.selected.delete(value);
    else state.selected.add(value);
    const n = state.selected.size;
    const count = $("#lp-count");
    if (count) {
      // announce without re-rendering the whole list, so focus stays put
      count.textContent = n + " selected";
    }
    const confirm = $("#lp-confirm");
    if (confirm) {
      confirm.textContent = (state.mode === "append" ? "Add " : "Apply ") + n;
      confirm.disabled = state.mode === "append" && n === 0;
    }
    const row = $('#lp-results .lp-row[data-value="' + CSS.escape(value) + '"]');
    if (row) {
      const on = state.selected.has(value);
      row.classList.toggle("is-on", on);
      row.setAttribute("aria-selected", on ? "true" : "false");
      const tick = $(".lp-tick", row);
      if (tick) {
        tick.innerHTML = on
          ? '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6L9 17l-5-5"/></svg>'
          : "";
      }
    }
  }

  function moveActive(delta) {
    const rows = visibleEntries();
    if (!rows.length) return;
    state.active = Math.max(0, Math.min(rows.length - 1, state.active + delta));
    $$("#lp-results .lp-row").forEach((row) => {
      const isActive = Number(row.dataset.index) === state.active;
      row.classList.toggle("is-active", isActive);
      if (isActive) row.scrollIntoView({ block: "nearest" });
    });
  }

  function open(target, mode, initial) {
    ensureDialog();
    state = {
      target,
      mode,
      selected: new Set(initial || []),
      entries: payload(),
      active: -1,
      filter: "",
      collection: "",
    };
    const input = $("#lp-input");
    input.value = "";
    refresh();
    dialog.classList.add("open");
    setTimeout(() => input.focus(), 30);
    document.body.style.overflow = "hidden";
    state.previousFocus = document.activeElement;
  }

  function close() {
    if (!dialog) return;
    dialog.classList.remove("open");
    document.body.style.overflow = "";
    if (state && state.previousFocus && state.previousFocus.focus) {
      state.previousFocus.focus();
    }
    state = null;
  }

  /* ------------------------------ chip lists ----------------------------- */
  function tokensHost(forId) {
    return document.querySelector('[data-link-tokens][data-for="' + forId + '"]');
  }

  function chipFor(ref, label, collection, removable) {
    const chip = document.createElement("span");
    chip.className = "link-chip" + (removable ? " is-removable" : "");
    chip.dataset.value = ref;
    chip.appendChild(iconFor(collection));
    const text = document.createElement("span");
    text.className = "link-chip-text";
    text.textContent = label || ref;
    chip.appendChild(text);
    if (removable) {
      const x = document.createElement("button");
      x.type = "button";
      x.className = "link-chip-x";
      x.setAttribute("aria-label", "Remove " + (label || ref));
      x.title = "Remove";
      x.innerHTML =
        '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"><path d="M18 6L6 18M6 6l12 12"/></svg>';
      x.addEventListener("click", () => removeChip(chip));
      chip.appendChild(x);
    }
    return chip;
  }

  function syncHiddenInputs(host) {
    // The server contract stays `related_ids` repeated. Rebuild from chips so
    // a removed chip really disappears from the POST.
    const form = host.closest("form");
    if (!form) return;
    $$('input[type="hidden"][data-link-value]', form).forEach((n) => n.remove());
    $$(".link-chip", host).forEach((chip) => {
      const input = document.createElement("input");
      input.type = "hidden";
      input.name = "related_ids";
      input.value = chip.dataset.value;
      input.setAttribute("data-link-value", "1");
      form.appendChild(input);
    });
  }

  function addChips(host, entries, removable) {
    const existing = new Set($$(".link-chip", host).map((c) => c.dataset.value));
    entries.forEach((entry) => {
      if (existing.has(entry.value)) return;
      host.appendChild(chipFor(entry.value, entry.label, entry.collection, removable));
    });
    syncHiddenInputs(host);
  }

  function removeChip(chip) {
    const host = chip.parentElement;
    chip.remove();
    syncHiddenInputs(host);
    const empty = host.querySelector(".lp-none");
    if (empty && !host.querySelector(".link-chip")) empty.hidden = false;
  }

  /* ----------------------------- wiring up ------------------------------- */
  document.addEventListener("click", (ev) => {
    const opener = ev.target.closest("[data-link-picker]");
    if (opener) {
      ev.preventDefault();
      const forId = opener.dataset.linkPicker;
      const host = tokensHost(forId);
      const current = host
        ? $$(".link-chip", host).map((c) => c.dataset.value)
        : [];
      const mode = opener.dataset.linkMode || "replace";
      open(forId, mode, current);
      return;
    }

    if (ev.target.closest("[data-lp-close]")) {
      close();
      return;
    }

    const filterBtn = ev.target.closest(".lp-filter");
    if (filterBtn) {
      state.collection = filterBtn.dataset.filter;
      state.active = -1;
      renderFilters();
      renderResults();
      return;
    }

    const row = ev.target.closest(".lp-row");
    if (row) {
      toggle(row.dataset.value);
      return;
    }

    if (ev.target.id === "lp-confirm") {
      confirmSelection();
      return;
    }

    if (dialog && ev.target === dialog) close();
  });

  function confirmSelection() {
    if (!state) return;
    const host = tokensHost(state.target);
    const chosen = state.entries.filter((e) => state.selected.has(e.value));

    if (state.mode === "append") {
      // post straight away: the rail has no form to submit later
      const form = document.createElement("form");
      form.method = "post";
      const action = host && host.dataset.linkAction;
      if (!action) return;
      form.action = action;
      chosen.forEach((e) => {
        const input = document.createElement("input");
        input.type = "hidden";
        input.name = "related_ids";
        input.value = e.value;
        form.appendChild(input);
      });
      document.body.appendChild(form);
      form.submit();
      return;
    }

    if (host) {
      // replace mode: rebuild the chips to exactly the chosen set, preserving
      // any ref that is no longer in the payload (a stale/foreign link) so
      // confirmation never silently drops data the picker could not show.
      const known = new Set(state.entries.map((e) => e.value));
      const keep = $$(".link-chip", host)
        .map((c) => c.dataset.value)
        .filter((v) => !known.has(v));
      const keepChips = $$(".link-chip", host).filter(
        (c) => !known.has(c.dataset.value)
      );
      host.innerHTML = "";
      keepChips.forEach((c) => host.appendChild(c));
      addChips(host, chosen, true);
      void keep;
    }
    close();
  }

  document.addEventListener("keydown", (ev) => {
    if (!dialog || !dialog.classList.contains("open")) return;
    if (ev.key === "Escape") {
      ev.preventDefault();
      close();
    } else if (ev.key === "ArrowDown") {
      ev.preventDefault();
      moveActive(1);
    } else if (ev.key === "ArrowUp") {
      ev.preventDefault();
      moveActive(-1);
    } else if (ev.key === "Enter") {
      // Enter in the search field should toggle the highlighted row, not
      // submit whatever form happens to be around the dialog.
      const rows = visibleEntries();
      if (state.active >= 0 && rows[state.active]) {
        ev.preventDefault();
        toggle(rows[state.active].value);
      }
    } else if (ev.key === "Tab") {
      // keep focus inside the dialog
      const focusables = $$(
        'button, input, [tabindex]:not([tabindex="-1"])',
        dialog
      ).filter((el) => !el.disabled && el.offsetParent !== null);
      if (!focusables.length) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (ev.shiftKey && document.activeElement === first) {
        ev.preventDefault();
        last.focus();
      } else if (!ev.shiftKey && document.activeElement === last) {
        ev.preventDefault();
        first.focus();
      }
    }
  });

  document.addEventListener("input", (ev) => {
    if (ev.target.id === "lp-input") {
      state.filter = ev.target.value.trim();
      state.active = -1;
      renderResults();
    }
  });

  /* --------------------------- initial chips ----------------------------- */
  // Chips arrive server-rendered; make sure the hidden inputs match so a form
  // submitted without touching the picker still posts the right refs.
  $$("[data-link-tokens]").forEach((host) => syncHiddenInputs(host));
})();
