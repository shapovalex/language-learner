// Progress screen: per Language, how many Items there are and what stage each is at, split by
// Vocabulary and Sentences, and a per-Exercise table of card states. Read-only: every mount
// reads GET /api/progress (a skeleton while it loads; an inline alert with Try again when it
// fails). Anki is the only source; nothing here is stored.

import { errorMessage, getProgress } from "../api.js";
import { languageName } from "../catalog.js";
import { alertBox, element, skeleton, tryAgain } from "../dom.js";

const STAGES = [
  ["notStarted", "Not started"],
  ["learning", "Learning"],
  ["young", "Young"],
  ["mature", "Mature"],
  ["paused", "Paused"],
];
const STATES = [
  ["new", "New"],
  ["learning", "Learning"],
  ["young", "Young"],
  ["mature", "Mature"],
  ["suspended", "Suspended"],
];
const CATEGORY_NAMES = { vocabulary: "Vocabulary", sentence: "Sentences" };
const EXERCISE_NAMES = {
  understand: "Understand",
  produce: "Produce",
  write: "Write",
  pronounce: "Pronounce",
  example: "Example",
};

function itemCount(n) {
  return n === 1 ? "1 Item" : `${n} Items`;
}

function stageTiles(stages) {
  const list = element("ul", "progress-tiles");
  list.setAttribute("aria-label", "Items by stage");
  for (const [key, label] of STAGES) {
    const tile = element("li", `progress-tile progress-tile-${key}`);
    tile.append(element("span", "progress-tile-count", String(stages[key] ?? 0)));
    tile.append(element("span", "progress-tile-label", label));
    list.append(tile);
  }
  return list;
}

// A captioned table: `columns` [key, label] after the row header, one row per [name, counts]
function countTable(caption, rowHeader, columns, rows) {
  const wrap = element("div", "progress-table-wrap");
  const table = element("table", "progress-table");
  table.append(element("caption", "progress-table-caption", caption));
  const head = element("tr");
  head.append(element("th", null, rowHeader));
  for (const [, label] of columns) head.append(element("th", null, label));
  const thead = element("thead");
  thead.append(head);
  const tbody = element("tbody");
  for (const [name, counts] of rows) {
    const row = element("tr");
    const header = element("th", null, name);
    header.scope = "row";
    row.append(header);
    for (const [key] of columns) row.append(element("td", null, String(counts[key] ?? 0)));
    tbody.append(row);
  }
  for (const th of head.children) th.scope = "col";
  table.append(thead, tbody);
  wrap.append(table);
  return wrap;
}

function languageCard(progress) {
  const name = languageName(progress.language) || progress.language;
  const card = element("section", "setup-card progress-language");
  const title = element("h2", "setup-card-title", name);
  title.id = `progress-${progress.language}`;
  card.setAttribute("aria-labelledby", title.id);
  const header = element("div", "setup-card-header");
  header.append(
    title,
    element("p", "setup-card-note progress-total", itemCount(progress.items)),
  );
  card.append(header);
  if (!progress.items) {
    card.append(element("p", "progress-empty", "No Items yet"));
    return card;
  }
  card.append(stageTiles(progress.stages));
  card.append(
    countTable(
      "Items by category",
      "Category",
      [["items", "Items"], ...STAGES],
      progress.categories.map((c) => [
        CATEGORY_NAMES[c.category] ?? c.category,
        { items: c.items, ...c.stages },
      ]),
    ),
  );
  card.append(
    countTable(
      "Cards by exercise",
      "Exercise",
      STATES,
      progress.exercises.map((row) => [EXERCISE_NAMES[row.exercise] ?? row.exercise, row]),
    ),
  );
  return card;
}

export function mount(root) {
  let mounted = true;
  const body = element("div", "progress-body");
  root.replaceChildren(element("h1", "", "Progress"), body);

  async function load() {
    body.replaceChildren(skeleton("Reading your progress from Anki…"));
    try {
      const { languages } = await getProgress();
      if (!mounted) return;
      body.replaceChildren(...languages.map(languageCard));
    } catch (error) {
      if (!mounted) return;
      body.replaceChildren(
        alertBox(
          "progress-error",
          element("p", "progress-error-body", errorMessage(error)),
          tryAgain(() => load()),
        ),
      );
    }
  }

  load();
  return () => {
    mounted = false;
    root.replaceChildren();
  };
}
