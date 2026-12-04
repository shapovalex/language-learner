// The Datasets section: all 36 Language × Operation × Tier slots, generating them with the
// reference model, and an editor to read, correct, add and delete a dataset's cases.
// Every value from the server is set as text, never as HTML.

import { $, POLL_MS, el, getJson, sendJson } from "./dom.js";

const TIERS = ["quick", "medium", "comprehensive"];
let open = null; // {language, operation, tier} of the dataset in the editor
let pollTimer = null;
let wasGenerating = false; // the last listing had a slot generating: keep polling

const slotUrl = (s) =>
  `/api/datasets/${encodeURIComponent(s.language)}/${encodeURIComponent(s.operation)}/` +
  encodeURIComponent(s.tier);
const slotName = (s) => `${s.language} ${s.operation} ${s.tier}`;
const pretty = (value) => JSON.stringify(value, null, 2);
// The model Generate, Regenerate and Ask reference call; the server rejects a blank one
const reference = () => $("#reference").value.trim();

function parseField(name, text) {
  try {
    return JSON.parse(text);
  } catch {
    throw new Error(`${name}: not valid JSON`);
  }
}

function stateText(slot) {
  const counts = slot.cases === null || slot.cases === undefined ? "" : ` ${slot.cases} / ${slot.size}`;
  switch (slot.state) {
    case "ready":
      return `ready${counts}`;
    case "failed":
      return `failed${counts}: ${slot.error ?? ""}`;
    case "invalid":
      return "invalid file";
    case "generating":
      return "generating…";
    default:
      return `missing (${slot.size})`;
  }
}

function slotMeta(slot) {
  if (!slot.reference) return "";
  const updated = slot.updated ? `, updated ${slot.updated}` : "";
  return `${slot.reference}, created ${slot.created}${updated}`;
}

function button(text, label, onClick) {
  const node = el("button", text, { type: "button", "aria-label": label });
  node.addEventListener("click", onClick);
  return node;
}

function slotCell(slot) {
  const td = el("td", null, { "data-slot": slotName(slot), "data-state": slot.state });
  td.append(el("span", stateText(slot), { class: "state" }));
  const meta = slotMeta(slot);
  if (meta) td.append(el("small", meta, { class: "meta" }));
  const actions = el("span", null, { class: "actions" });
  const exists = slot.cases !== null && slot.cases !== undefined;
  if (slot.state !== "generating") {
    if (exists) actions.append(button("Open", `Open ${slotName(slot)}`, () => openDataset(slot)));
    if (slot.state === "missing" || (slot.state === "failed" && !exists)) {
      actions.append(button("Generate", `Generate ${slotName(slot)}`, () => generate(slot, false)));
    } else {
      actions.append(
        button("Regenerate", `Regenerate ${slotName(slot)}`, () => generate(slot, true)),
      );
    }
    if (exists || slot.state === "invalid") {
      actions.append(button("Delete", `Delete ${slotName(slot)}`, () => removeDataset(slot)));
    }
  }
  td.append(actions);
  return td;
}

export async function loadDatasets() {
  clearTimeout(pollTimer);
  let slots;
  try {
    slots = await getJson("/api/datasets");
  } catch (error) {
    $("#datasets-error").textContent = error.message;
    if (wasGenerating) pollTimer = setTimeout(loadDatasets, POLL_MS);
    return;
  }
  $("#datasets-error").textContent = "";
  const rows = new Map();
  for (const slot of slots) {
    const key = `${slot.language} / ${slot.operation}`;
    if (!rows.has(key)) rows.set(key, {});
    rows.get(key)[slot.tier] = slot;
  }
  const head = el("tr");
  head.append(el("th", "Language / Operation"), ...TIERS.map((tier) => el("th", tier)));
  const thead = el("thead");
  thead.append(head);
  const tbody = el("tbody");
  for (const [key, tiers] of rows) {
    const row = el("tr");
    row.append(el("th", key, { scope: "row" }), ...TIERS.map((tier) => slotCell(tiers[tier])));
    tbody.append(row);
  }
  $("#dataset-grid").replaceChildren(thead, tbody);
  wasGenerating = slots.some((slot) => slot.state === "generating");
  if (wasGenerating) pollTimer = setTimeout(loadDatasets, POLL_MS);
}

async function generate(slot, force) {
  $("#datasets-error").textContent = "";
  if (force && !confirm(`Replace ${slotName(slot)} with a fresh generation?`)) return;
  if (open && slotName(open) === slotName(slot)) closeEditor();
  let failure = "";
  try {
    await sendJson(`${slotUrl(slot)}/generate`, "POST", { force, reference: reference() });
  } catch (error) {
    failure = error.message;
  }
  await loadDatasets();
  if (failure) $("#datasets-error").textContent = failure;
}

async function removeDataset(slot) {
  $("#datasets-error").textContent = "";
  if (!confirm(`Delete the dataset ${slotName(slot)}? Past runs keep their own copies.`)) return;
  if (open && slotName(open) === slotName(slot)) closeEditor();
  let failure = "";
  try {
    await sendJson(slotUrl(slot), "DELETE");
  } catch (error) {
    failure = error.message;
  }
  await loadDatasets();
  if (failure) $("#datasets-error").textContent = failure;
}

function closeEditor() {
  open = null;
  $("#dataset-editor").hidden = true;
  $("#dataset-cases").replaceChildren();
}

function textarea(label, value, rows = 8) {
  const wrap = el("label", null, { class: "field" });
  const area = el("textarea", null, { rows: String(rows), spellcheck: "false" });
  area.value = pretty(value);
  wrap.append(el("span", label), area);
  return { wrap, area };
}

// The reference model's answer to `inputArea`'s input into `goldenArea`; not saved
async function askReference(inputArea, goldenArea, error) {
  error.textContent = "";
  try {
    const input = parseField("input", inputArea.value);
    const reply = await sendJson(`${slotUrl(open)}/answer`, "POST", { input, reference: reference() });
    goldenArea.value = pretty(reply.golden);
  } catch (e) {
    error.textContent = e.message;
  }
}

function caseBlock(c) {
  const block = el("article", null, { class: "case", "data-case": c.id });
  const input = textarea(`Input ${c.id}`, c.input, 4);
  const golden = textarea(`Golden ${c.id}`, c.golden);
  const error = el("p", null, { role: "alert", class: "error" });
  const status = el("span", null, { role: "status", class: "hint" });
  const save = button("Save", `Save ${c.id}`, async () => {
    error.textContent = "";
    status.textContent = "";
    try {
      const body = {
        input: parseField("input", input.area.value),
        golden: parseField("golden", golden.area.value),
      };
      const dataset = await sendJson(`${slotUrl(open)}/cases/${encodeURIComponent(c.id)}`, "PUT", body);
      const saved = dataset.cases.find((x) => x.id === c.id);
      input.area.value = pretty(saved.input);
      golden.area.value = pretty(saved.golden);
      editorMeta(dataset);
      status.textContent = "Saved.";
      loadDatasets();
    } catch (e) {
      error.textContent = e.message;
    }
  });
  const ask = button("Ask reference", `Ask reference ${c.id}`, () =>
    askReference(input.area, golden.area, error),
  );
  const remove = button("Delete", `Delete ${c.id}`, async () => {
    error.textContent = "";
    if (!confirm(`Delete case ${c.id}?`)) return;
    try {
      const dataset = await sendJson(`${slotUrl(open)}/cases/${encodeURIComponent(c.id)}`, "DELETE");
      block.remove(); // only this case: unsaved edits in the others stay
      editorMeta(dataset);
      loadDatasets();
    } catch (e) {
      error.textContent = e.message;
    }
  });
  const actions = el("div", null, { class: "actions" });
  actions.append(save, ask, remove, status);
  block.append(el("h4", c.id), input.wrap, golden.wrap, actions, error);
  return block;
}

function addBlock(dataset) {
  const template = Object.fromEntries(Object.keys(dataset.cases[0]?.input ?? {}).map((k) => [k, ""]));
  const block = el("article", null, { class: "case new-case" });
  const input = textarea("New input", template, 4);
  const golden = textarea("New golden", {});
  const reset = () => {
    input.area.value = pretty(template);
    golden.area.value = pretty({});
  };
  const error = el("p", null, { role: "alert", class: "error" });
  const add = button("Add case", "Add case", async () => {
    error.textContent = "";
    try {
      const body = {
        input: parseField("input", input.area.value),
        golden: parseField("golden", golden.area.value),
      };
      const saved = await sendJson(`${slotUrl(open)}/cases`, "POST", body);
      block.before(caseBlock(saved.cases[saved.cases.length - 1])); // only the new case
      editorMeta(saved);
      reset();
      loadDatasets();
    } catch (e) {
      error.textContent = e.message;
    }
  });
  const ask = button("Ask reference", "Ask reference for the new case", () =>
    askReference(input.area, golden.area, error),
  );
  const actions = el("div", null, { class: "actions" });
  actions.append(add, ask);
  block.append(el("h4", "Add a case"), input.wrap, golden.wrap, actions, error);
  return block;
}

function editorMeta(dataset) {
  const updated = dataset.updated ? `, updated ${dataset.updated}` : "";
  $("#dataset-meta").textContent =
    `${dataset.cases.length} cases, reference ${dataset.reference}, created ${dataset.created}${updated}`;
}

function renderEditor(dataset) {
  $("#dataset-heading").textContent =
    `Dataset ${dataset.language} / ${dataset.operation} / ${dataset.tier}`;
  editorMeta(dataset);
  $("#dataset-cases").replaceChildren(...dataset.cases.map(caseBlock), addBlock(dataset));
  $("#dataset-editor").hidden = false;
}

async function openDataset(slot) {
  $("#datasets-error").textContent = "";
  open = { language: slot.language, operation: slot.operation, tier: slot.tier };
  try {
    renderEditor(await getJson(slotUrl(open)));
  } catch (error) {
    closeEditor();
    $("#datasets-error").textContent = error.message;
  }
}

$("#close-dataset").addEventListener("click", closeEditor);
