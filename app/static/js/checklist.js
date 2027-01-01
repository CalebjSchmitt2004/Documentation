/* Checklist editor + tick-from-the-record-page.
 *
 * Two jobs, both small:
 *   1. In the record form, let someone add and remove steps in the browser and
 *      save the whole list once. Steps post as parallel `__label` / `__done`
 *      lists, so the server contract is unchanged.
 *   2. On a checklist's page, tick a step and have it saved immediately,
 *      instead of opening the editor to change a single checkbox.
 */
(function () {
  "use strict";

  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

  if (window.__itgChecklist) return;
  window.__itgChecklist = true;

  /* ------------------------------- editor -------------------------------- */
  // The `__done` checkbox value is a positional index, so every time a row is
  // added or removed the indexes have to be renumbered or a tick lands on the
  // wrong step after a save.
  function renumber(host) {
    const field = host.dataset.field || "steps";
    $$(".checklist-row", host).forEach((row, index) => {
      const box = $('input[type="checkbox"]', row);
      const text = $('input[type="text"]', row);
      if (box) box.value = String(index);
      if (box) box.name = field + "__done";
      if (text) text.name = field + "__label";
      if (text) text.placeholder = "Step " + (index + 1);
    });
  }

  function addRow(host, label) {
    const rows = $(".checklist-rows", host);
    if (!rows) return null;
    const row = document.createElement("div");
    row.className = "checklist-row";

    const box = document.createElement("input");
    box.type = "checkbox";
    box.setAttribute("aria-label", "Done");

    const text = document.createElement("input");
    text.type = "text";
    text.value = label || "";
    text.maxLength = 300;

    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "icon-btn checklist-remove";
    remove.title = "Remove this step";
    remove.setAttribute("aria-label", "Remove this step");
    remove.innerHTML =
      '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
      'stroke-width="2" stroke-linecap="round"><path d="M18 6L6 18M6 6l12 12"/></svg>';

    row.appendChild(box);
    row.appendChild(text);
    row.appendChild(remove);
    rows.appendChild(row);
    renumber(host);
    return text;
  }

  document.addEventListener("click", (ev) => {
    const addBtn = ev.target.closest("[data-checklist-add]");
    if (addBtn) {
      ev.preventDefault();
      const host = addBtn.closest("[data-checklist]");
      const input = $("[data-checklist-new]", host);
      const value = input ? input.value.trim() : "";
      const text = addRow(host, value);
      if (input) {
        input.value = "";
        input.focus();
      }
      if (text) text.focus();
      return;
    }

    const removeBtn = ev.target.closest(".checklist-remove");
    if (removeBtn) {
      ev.preventDefault();
      const host = removeBtn.closest("[data-checklist]");
      const row = removeBtn.closest(".checklist-row");
      if (row) row.remove();
      if (host) renumber(host);
      return;
    }
  });

  // Enter in the "new step" box adds the step rather than submitting the form.
  document.addEventListener("keydown", (ev) => {
    if (ev.key !== "Enter") return;
    const input = ev.target.closest("[data-checklist-new]");
    if (!input) return;
    ev.preventDefault();
    const host = input.closest("[data-checklist]");
    const value = input.value.trim();
    if (!value) return;
    addRow(host, value);
    input.value = "";
    input.focus();
  });

  // A step typed but never added with Enter would otherwise be lost on save.
  document.addEventListener("submit", (ev) => {
    const form = ev.target;
    if (!form || !form.querySelector) return;
    $$("[data-checklist]", form).forEach((host) => {
      const input = $("[data-checklist-new]", host);
      if (input && input.value.trim()) {
        addRow(host, input.value.trim());
        input.value = "";
      }
      renumber(host);
    });
  });

  $$("[data-checklist]").forEach(renumber);

  /* ---------------------------- tick in place ---------------------------- */
  // Each step on the checklist page posts its own state, so ticking is one
  // request and no navigation.
  document.addEventListener("change", (ev) => {
    const box = ev.target.closest("[data-step-toggle]");
    if (!box) return;

    const url = box.dataset.stepToggle;
    const index = box.dataset.stepIndex;
    const body = new URLSearchParams();
    body.set("index", index);
    body.set("done", box.checked ? "1" : "0");

    box.disabled = true;
    box.closest(".checklist-step")?.classList.add("is-saving");

    fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/x-www-form-urlencoded",
        Accept: "application/json",
      },
      body: body.toString(),
    })
      .then((res) => res.json())
      .then((data) => {
        if (!data || !data.ok) throw new Error((data && data.error) || "Could not save");
        // reflect the authoritative state the server just wrote
        box.checked = Boolean(data.done);
        const row = box.closest(".checklist-step");
        if (row) row.classList.toggle("is-done", Boolean(data.done));
        const host = box.closest("[data-checklist-view]");
        if (host && typeof data.completed === "number") {
          const done = $("[data-checklist-count]", host);
          const bar = $("[data-checklist-bar]", host);
          const pct = $(".checklist-progress .util-label", host);
          if (done) done.textContent = data.completed + " of " + data.total + " complete";
          if (bar) bar.style.width = (data.percent || 0) + "%";
          if (pct) pct.textContent = (data.percent || 0) + "%";
          host.classList.toggle("is-complete", data.completed === data.total && data.total > 0);
        }
      })
      .catch((err) => {
        box.checked = !box.checked;          // put the tick back
        if (window.itgToast) window.itgToast(err.message || "Could not save that step", "error");
      })
      .finally(() => {
        box.disabled = false;
        box.closest(".checklist-step")?.classList.remove("is-saving");
      });
  });
})();
