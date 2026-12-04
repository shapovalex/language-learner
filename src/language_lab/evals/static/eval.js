// The evaluator page: start a run, follow its progress, read its report and drill into cases.
// Every value from the server is set as text, never as HTML.

import { $, POLL_MS, el, getJson } from "./dom.js";
import { loadDatasets } from "./datasets.js";

const chosen = [];
let current = null; // the run id shown in the report
let timer = null;

function mean(value) {
  return value === null || value === undefined ? "–" : value.toFixed(2);
}

// "42/50": the total of the scored cases out of the most they could have scored
function total(stats) {
  return `${stats.total ?? 0}/${stats.max_total ?? 0}`;
}

function latency(stats) {
  const ms = stats.latency_ms_mean;
  return ms === null || ms === undefined ? "– ms" : `${Math.round(ms)} ms`;
}

// "#1 4.20 · 42/50 · 830 ms": the figures that compare models within and across runs
function figures(stats) {
  return `#${stats.rank ?? "–"} ${mean(stats.mean)} · ${total(stats)} · ${latency(stats)}`;
}

function renderChosen() {
  const list = $("#chosen-models");
  list.replaceChildren(
    ...chosen.map((model, index) => {
      const item = el("li", model);
      const remove = el("button", "Remove", { type: "button", "aria-label": `Remove ${model}` });
      remove.addEventListener("click", () => {
        chosen.splice(index, 1);
        renderChosen();
      });
      item.append(" ", remove);
      return item;
    }),
  );
}

function addModel() {
  const input = $("#model-input");
  for (const part of input.value.split(",")) {
    const model = part.trim();
    if (model && !chosen.includes(model)) chosen.push(model);
  }
  input.value = "";
  renderChosen();
}

async function loadModels() {
  try {
    const models = await getJson("/api/models"); // OpenRouter's, then Ollama's installed
    $("#model-options").replaceChildren(
      ...models.map((m) => el("option", null, { value: m.id, label: m.name })),
    );
  } catch {
    // The picker is a convenience: typed model ids still work
  }
}

async function loadRuns() {
  const runs = await getJson("/api/runs");
  const body = $("#runs tbody");
  body.replaceChildren(
    ...runs.map((run) => {
      const row = el("tr");
      const open = el("button", run.id, { type: "button", class: "link" });
      open.addEventListener("click", () => show(run.id));
      const cell = el("td");
      cell.append(open);
      row.append(
        cell,
        el("td", run.status),
        el("td", run.tier),
        el("td", `${run.completed}/${run.total}`),
        el("td", run.models.join(", ")),
        scores(run),
      );
      return row;
    }),
  );
  return runs;
}

// One line per model, best first: "#1 acme/alpha 4.20 (42/50)"
function scores(run) {
  const cell = el("td", null, { class: "scores" });
  for (const s of run.leaderboard ?? []) {
    cell.append(el("div", `#${s.rank ?? "–"} ${s.model} ${mean(s.mean)} (${total(s)})`));
  }
  return cell;
}

function counts(stats) {
  return `${stats.failures} fail · ${stats.judge_failures} judge · ${stats.infra_failures ?? 0} infra`;
}

function summaryTable(run) {
  const table = $("#summary");
  const columns = [];
  for (const language of run.languages) {
    for (const operation of run.operations) columns.push({ language, operation });
  }
  const head = el("tr");
  head.append(el("th", "Model"), el("th", "Overall"));
  for (const c of columns) head.append(el("th", `${c.language} / ${c.operation}`));
  const thead = el("thead");
  thead.append(head);
  const tbody = el("tbody");
  for (const m of run.summary.models) {
    const row = el("tr");
    row.append(
      el("th", m.model, { scope: "row" }),
      el("td", `${figures(m)} · ${counts(m)}`),
    );
    for (const c of columns) {
      const cell = run.summary.cells.find(
        (x) => x.model === m.model && x.language === c.language && x.operation === c.operation,
      );
      const td = el("td");
      const button = el(
        "button",
        `${figures(cell)} · ${counts(cell)}`,
        { type: "button", class: "cell", "aria-label": `${m.model} ${c.language} ${c.operation}` },
      );
      button.addEventListener("click", () => showCases(run, m.model, c.language, c.operation));
      td.append(button);
      row.append(td);
    }
    tbody.append(row);
  }
  table.replaceChildren(thead, tbody);
}

function json(value) {
  return value === null || value === undefined ? "" : JSON.stringify(value, null, 1);
}

function showCases(run, model, language, operation) {
  const results = run.results.filter(
    (r) => r.model === model && r.language === language && r.operation === operation,
  );
  $("#cases-heading").textContent = `Cases: ${model}, ${language} / ${operation}`;
  const head = el("tr");
  for (const name of ["Case", "Score", "Error", "Latency ms", "Input", "Golden", "Answer", "Rationale"]) {
    head.append(el("th", name));
  }
  const thead = el("thead");
  thead.append(head);
  const tbody = el("tbody");
  for (const r of results) {
    const row = el("tr");
    row.append(
      el("td", r.case_id),
      el("td", r.score ?? "–"),
      el("td", r.error ?? ""),
      el("td", r.latency_ms ?? ""),
    );
    for (const value of [r.input, r.golden, r.answer]) {
      const td = el("td");
      td.append(el("pre", json(value)));
      row.append(td);
    }
    row.append(el("td", r.rationale ?? ""));
    tbody.append(row);
  }
  $("#case-table").replaceChildren(thead, tbody);
  $("#cases").hidden = false;
}

async function show(id) {
  current = id;
  clearTimeout(timer);
  history.replaceState(null, "", `#run=${encodeURIComponent(id)}`);
  let run;
  try {
    run = await getJson(`/api/runs/${encodeURIComponent(id)}`);
  } catch (error) {
    $("#report").hidden = false;
    $("#report-meta").textContent = `Run ${id}: ${error.message}`;
    $("#summary").replaceChildren();
    $("#cases").hidden = true;
    return;
  }
  if (current !== id) return;
  $("#report").hidden = false;
  const models = run.models.join(", ");
  const error = run.error ? ` (${run.error})` : "";
  $("#report-meta").textContent =
    `Run ${run.id}: ${run.status}${error}, ${run.completed}/${run.total} cases, tier ${run.tier}, ` +
    `judge ${run.judge}, models ${models}`;
  if (run.summary) {
    summaryTable(run);
  } else {
    $("#summary").replaceChildren();
    $("#cases").hidden = true;
  }
  if (run.status === "running") {
    timer = setTimeout(async () => {
      await loadRuns();
      if (current === id) show(id);
    }, POLL_MS);
  } else {
    loadRuns();
  }
}

async function start(event) {
  event.preventDefault();
  addModel();
  const error = $("#start-error");
  error.textContent = "";
  const checked = (name) =>
    [...document.querySelectorAll(`input[name=${name}]:checked`)].map((i) => i.value);
  const body = {
    tier: $("#tier").value,
    models: chosen,
    languages: checked("language"),
    operations: checked("operation"),
    judge: $("#judge").value.trim(),
  };
  if (body.models.length === 0) {
    error.textContent = "Add at least one model.";
    return;
  }
  try {
    const run = await getJson("/api/runs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    await loadRuns();
    show(run.id);
  } catch (e) {
    error.textContent = e.message;
  }
}

$("#add-model").addEventListener("click", addModel);
$("#model-input").addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    addModel();
  }
});
$("#start-form").addEventListener("submit", start);

loadModels();
loadDatasets();
loadRuns().then(() => {
  const match = location.hash.match(/^#run=(.+)$/);
  if (match) show(decodeURIComponent(match[1]));
});
