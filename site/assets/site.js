import { buildTrial, decimal, familyNames, familySingular, reading, rowsShort, rowsWord, unitsWord } from "./model.js";
import {
  attemptText,
  element,
  engineLabel,
  failedHow,
  failedWhy,
  flag,
  flagText,
  questionDetail,
  renderBeside,
  renderBoard,
  renderMarks,
  renderCost,
  renderGlance,
  renderIngest,
  renderLoads,
  renderMarked,
  renderMethod,
  renderOwnFacts,
  renderQueries,
  renderStorage,
  sentenceList,
  unaskedWord,
} from "./comparison.js";
import { mountCostChart } from "./cost-chart.js";

const byId = (id) => document.getElementById(id);
const finite = (value) => typeof value === "number" && Number.isFinite(value);
const queryUnits = { ms: "ms", cpu_seconds: "CPU-s", gets: "count", bytes: "bytes" };
const pageSize = 12;
const params = new URLSearchParams(location.search);

let tests = [];
let current = null, // { meta, data, field }: the files of the test on screen
  trial = null,
  entrants = [],
  costSeries = [];
let attempt = params.get("attempt") === "warm" ? "warm" : "cold",
  tab = "query",
  s3Unit = "bytes";
// The set of questions asked of a hard test: its operations unless the address or the reader names another.
let chosenSet = params.get("set");
let page = 0,
  expanded = null,
  requestNumber = 0;
const cache = new Map();
const hidden = new Set();

function assetUrl(path) {
  if (typeof path !== "string" || !/^data\/[a-zA-Z0-9._-]+\.(csv|json)$/.test(path)) throw Error("Invalid evidence path");
  return path;
}
async function json(path) {
  if (!cache.has(path)) {
    const response = await fetch(path);
    if (!response.ok) throw Error("Measurement file unavailable");
    cache.set(path, await response.json());
  }
  return cache.get(path);
}
function status(message, retry) {
  const node = byId("load-status");
  node.hidden = !message;
  node.replaceChildren(message ?? "");
  if (retry) {
    const button = element("button", "Retry");
    button.type = "button";
    button.addEventListener("click", retry);
    node.append(button);
  }
}

// --------------------------------------------------------------------- views

function route() {
  const hash = location.hash.slice(1);
  if (/^query-[A-Z]\d{2}$/.test(hash)) return "queries";
  // The methodology's parts have addresses of their own: #method-ingestion is one.
  const view = hash.startsWith("method-") ? "method" : hash;
  return ["queries", "method"].includes(view) ? view : "overview";
}
function showView() {
  const view = route();
  document.querySelectorAll("[data-tab]").forEach((link) => {
    if (link.dataset.tab === view) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  byId("hero").hidden = view !== "overview";
  for (const name of ["overview", "queries", "method"]) byId(name + "-view").hidden = !trial || view !== name;
  const label = { overview: "Lake Trials", queries: trial?.unit === "operation" ? "Operation explorer" : "Query explorer", method: "Methodology" }[view];
  document.title = view === "overview" ? "Lake Trials by Siglake" : label + " · Lake Trials by Siglake";
  if (!trial) return;
  if (view === "queries") {
    const match = location.hash.match(/^#query-([A-Z]\d{2})$/);
    if (match && trial.questions.some((q) => q.id === match[1])) {
      expanded = match[1];
      byId("search").value = "";
      byId("family").value = "all";
      page = Math.floor(filteredQuestions().findIndex((q) => q.id === expanded) / pageSize);
    }
    renderExplorer();
  }
}
/** Where a reader lands: at the part of the methodology the address names, and else at the top. */
function showPlace() {
  const part = location.hash.startsWith("#method-") && trial ? byId(location.hash.slice(1)) : null;
  if (part) part.scrollIntoView();
  else window.scrollTo(0, 0);
}
function writeUrl() {
  const url = new URL(location.href);
  url.searchParams.delete("view");
  url.searchParams.set("test", trial.id);
  if (attempt === "warm") url.searchParams.set("attempt", "warm");
  else url.searchParams.delete("attempt");
  // The first set of a test is its default and is not written. A test with one set has none to name.
  if (trial.second) url.searchParams.set("set", trial.set);
  else url.searchParams.delete("set");
  // Choices an older address may carry and the page no longer offers.
  for (const name of ["run", "reference", "rule"]) url.searchParams.delete(name);
  history.replaceState(null, "", url);
}

// ------------------------------------------------------------- test selector

function testName(meta) {
  return meta.label + " " + rowsShort(meta.rows);
}
function renderTests() {
  byId("test-tabs").replaceChildren(
    ...tests.map((meta, index) => {
      const button = element("button", undefined, "trial-tab");
      button.type = "button";
      button.dataset.test = meta.id;
      button.setAttribute("aria-pressed", String(meta.id === current?.meta.id));
      button.setAttribute("aria-keyshortcuts", String(index + 1));
      const name = element("span", undefined, "trial-name");
      name.append(element("strong", meta.label), element("span", rowsShort(meta.rows), "trial-rows"));
      const key = element("kbd", String(index + 1));
      key.setAttribute("aria-hidden", "true");
      // A test with two sets of questions names both, and is asked one at a time.
      const asked = (meta.sets ?? [{ unit: meta.unit, questions: meta.questions }]).map((set) => set.questions + " " + unitsWord(set.unit));
      button.append(name, element("span", [...asked, rowsWord(meta.rows) + " rows"].join(" · "), "trial-sub"), key);
      button.addEventListener("click", () => loadTest(meta.id));
      return button;
    }),
  );
}

// -------------------------------------------------------------- set selector

/** The second level, under the test selector: which set of questions of a hard test is on screen. */
function renderSets() {
  const bar = byId("set-bar");
  bar.hidden = trial.sets.length < 2;
  if (bar.hidden) return;
  byId("set-test").textContent = testName(current.meta);
  byId("set-tabs").replaceChildren(
    ...trial.sets.map((set) => {
      const button = element("button", set.count + " " + set.units);
      button.type = "button";
      button.dataset.set = set.id;
      button.setAttribute("aria-pressed", String(set.id === trial.set));
      button.addEventListener("click", () => setSet(set.id));
      return button;
    }),
  );
  const count = trial.questions.length + " " + trial.units;
  byId("set-about").textContent = trial.second
    ? "Counts, group-bys and time-window fetches in the shape of Hippodrome's queries" + (trial.unrun ? " · not yet run at " + rowsWord(trial.rows) + " rows" : "")
    : "The " + count + " of the 90-day workload";
}
function setSet(id) {
  if (!trial || id === trial.set || !trial.sets.some((set) => set.id === id)) return;
  chosenSet = id;
  page = 0;
  expanded = null;
  if (location.hash.startsWith("#query-")) history.replaceState(null, "", location.pathname + location.search + "#queries");
  render();
}

// ------------------------------------------------------------------ controls

function setPressed(selector, attribute, value) {
  document.querySelectorAll(selector).forEach((button) => button.setAttribute("aria-pressed", String(button.dataset[attribute] === value)));
}
function kvRows(target, values) {
  target.replaceChildren(
    ...values.map(([name, value]) => {
      const row = element("div");
      row.append(element("dt", name), element("dd", value));
      return row;
    }),
  );
}

// -------------------------------------------------------------------- ledger

function dataCell(value, unit, unasked, failure, word = "not asked") {
  const cell = element("td", unasked ? word : failure ? "failed: " + failedHow(failure) : reading(value, unit));
  cell.dataset.numeric = "true";
  if (failure) cell.dataset.state = "failed";
  if (finite(value)) cell.title = String(value) + " " + unit;
  else if (unasked) cell.title = "Not asked: " + unasked;
  else if (failure) cell.title = "Failed: " + failedWhy(failure);
  else cell.setAttribute("aria-label", "Not measured");
  return cell;
}
function engineHead(entrant) {
  const th = element("th");
  th.scope = "col";
  th.append(engineLabel(entrant, true, flag(trial, entrant)));
  return th;
}
function wideHeader(id, title, columns = entrants) {
  const tr = element("tr");
  const name = element("th", title);
  name.scope = "col";
  tr.append(name, ...columns.map(engineHead));
  byId(id).replaceChildren(tr);
}
function renderLedger() {
  const selected = byId("ledger-group").value;
  const keys = (selected === "all" ? Object.values(trial.measureGroups).flat() : trial.measureGroups[selected]).filter(
    (key) => trial.measures[key] && trial.entrants.some((entrant) => finite(entrant.whole[key]) || finite(entrant.part?.[key]) || finite(entrant.apart?.[key])),
  );
  wideHeader("ledger-head", "Measure");
  byId("ledger").replaceChildren(
    ...keys.map((key) => {
      const row = element("tr"),
        [label, unit] = trial.measures[key],
        title = element("th", label);
      title.scope = "row";
      row.dataset.metric = key;
      row.append(
        title,
        ...entrants.map((entrant) => {
          const part = entrant.part?.[key];
          const apart = entrant.apart?.[key];
          const cell = dataCell(entrant.whole[key] ?? part ?? apart, unit);
          // Of a load the test does not rank: said in the cell.
          if (finite(apart)) cell.append(element("span", "not ranked", "cell-under"));
          // Over fewer questions than the measure is of: said in the cell.
          if (finite(part)) cell.append(element("span", "over " + entrant.part.questions + " of " + trial.questions.length, "cell-under"));
          // An engine whose load did not complete has none of these: said, not dashed.
          if (entrant.unloaded) {
            cell.textContent = trial.measureGroups.ingest.includes(key) ? "not loaded" : unaskedWord(entrant);
            cell.title = "Its load did not complete";
            cell.removeAttribute("aria-label");
          }
          // An engine that has not been asked the questions on screen has no measure of them: said, not dashed.
          if (entrant.pending && trial.measureGroups.query.includes(key)) {
            cell.textContent = "not yet run";
            cell.title = "Not yet run on these " + trial.units;
            cell.removeAttribute("aria-label");
          }
          return cell;
        }),
      );
      return row;
    }),
  );
  if (!keys.length) {
    const row = element("tr"),
      cell = element("td", "No engine has a measure in this group for this test.", "empty");
    cell.colSpan = entrants.length + 1;
    row.append(cell);
    byId("ledger").append(row);
  }
  renderMarks("ledger-marks", entrants);
}

// ------------------------------------------------------------ query explorer

function shownEntrant(id) {
  return entrants.find((entrant) => entrant.id === id);
}
function filteredQuestions() {
  const text = byId("search").value.trim().toLowerCase(),
    family = byId("family").value,
    metric = byId("phase").value + "_" + byId("metric").value;
  const list = trial.questions.filter(
    (q) => (family === "all" || q.family === family) && (!text || [q.id, q.name, q.description, q.sql, q.siglake_sql, q.title].join(" ").toLowerCase().includes(text)),
  );
  const order = byId("order").value;
  if (order === "id") return list;
  const own = shownEntrant("siglake-next"),
    peer = shownEntrant("quickwit");
  const score = (q) => {
    const value = own?.query(q)?.[metric];
    if (!finite(value)) return -Infinity;
    if (order === "value") return value;
    const other = peer?.query(q)?.[metric];
    return finite(other) && other > 0 ? value / other : -Infinity;
  };
  return list.sort((a, b) => score(b) - score(a) || a.id.localeCompare(b.id));
}
function updateFilters() {
  const family = byId("family"),
    chosen = family.value;
  const present = [...new Set(trial.questions.map((q) => q.family))];
  family.replaceChildren(
    ...[["all", "All families"], ...present.map((key) => [key, familyNames[key] ?? key])].map(([value, name]) => {
      const option = element("option", name);
      option.value = value;
      return option;
    }),
  );
  family.value = trial.families.length && present.includes(chosen) ? chosen : "all";
  byId("family-label").hidden = !trial.families.length;
  const own = shownEntrant("siglake-next");
  // The ratio to the published Datadog BYOC is an order only where the test stands beside the published field.
  const order = byId("order"),
    ordered = order.value;
  const orders = [["id", trial.unit === "operation" ? "Operation ID" : "Query ID"], ["value", "Highest " + (own?.full ?? "Siglake") + " value"]];
  if (trial.field) orders.push(["gap", "Largest ratio to Datadog BYOC"]);
  order.replaceChildren(
    ...orders.map(([value, name]) => {
      const option = element("option", name);
      option.value = value;
      return option;
    }),
  );
  order.value = orders.some(([value]) => value === ordered) ? ordered : "id";
  byId("search").placeholder = "Search ID, field or SQL";
  byId("search-label").textContent = trial.unit === "operation" ? "Find an operation" : "Find a query";
  byId("queries-title").textContent = trial.unit === "operation" ? "Operation explorer" : "Query explorer";
}
function renderExplorer() {
  if (!trial) return;
  const metric = byId("metric").value,
    unit = queryUnits[metric],
    phase = byId("phase").value,
    list = filteredQuestions();
  page = Math.min(Math.max(page, 0), Math.max(0, Math.ceil(list.length / pageSize) - 1));
  // An engine that has not been asked the set of questions on screen has no column of figures for it.
  const columns = entrants.filter((entrant) => !entrant.pending);
  wideHeader("query-head", trial.unit, columns);
  const rows = [],
    start = page * pageSize;
  for (const q of list.slice(start, start + pageSize)) {
    const row = element("tr"),
      cell = element("th", undefined, "query-cell"),
      button = element("button", undefined, "query-link");
    cell.scope = "row";
    button.type = "button";
    button.id = "inspect-" + q.id;
    button.setAttribute("aria-expanded", String(expanded === q.id));
    const caret = element("span", expanded === q.id ? "▾" : "▸", "caret");
    caret.setAttribute("aria-hidden", "true");
    button.append(caret, element("span", q.id, "query-id"), element("span", (trial.families.length ? (familySingular[q.family] ?? q.family) + " · " : "") + q.title, "dim"));
    cell.append(button);
    row.append(cell);
    for (const entrant of columns) row.append(dataCell(entrant.query(q)?.[phase + "_" + metric], unit, entrant.notAsked?.(q), entrant.failed?.(q), unaskedWord(entrant)));
    rows.push(row);
    button.addEventListener("click", () => {
      expanded = expanded === q.id ? null : q.id;
      history.replaceState(null, "", location.pathname + location.search + "#" + (expanded ? "query-" + q.id : "queries"));
      renderExplorer();
      byId("inspect-" + q.id)?.focus({ preventScroll: true });
    });
    if (expanded === q.id) {
      row.className = "expanded";
      const extra = element("tr", undefined, "query-detail-row"),
        detail = element("td", undefined, "query-detail-cell");
      detail.colSpan = columns.length + 1;
      detail.append(questionDetail(trial, entrants, q));
      extra.append(detail);
      rows.push(extra);
    }
  }
  if (!list.length) {
    const row = element("tr"),
      cell = element("td", "Nothing matches these filters.", "empty");
    cell.colSpan = columns.length + 1;
    row.append(cell);
    rows.push(row);
  }
  byId("query-body").replaceChildren(...rows);
  renderMarks("explorer-marks", columns);
  byId("query-count").textContent =
    (list.length ? "Showing " + (start + 1) + "–" + Math.min(start + pageSize, list.length) + " of " + list.length + " " + trial.units : "0 " + trial.units) +
    (trial.unrun ? " · not yet run at " + rowsWord(trial.rows) + " rows" : "");
  byId("previous").disabled = page === 0;
  byId("next").disabled = start + pageSize >= list.length;
}

// ----------------------------------------------------------------- downloads

let downloadKey,
  generatedUrls = [];
function csvUrl(rows) {
  const data =
    rows
      .map((row) =>
        row
          .map((value) => {
            const text = value == null ? "" : String(value);
            return /[",\r\n]/.test(text) ? '"' + text.replaceAll('"', '""') + '"' : text;
          })
          .join(","),
      )
      .join("\r\n") + "\r\n";
  const url = URL.createObjectURL(new Blob([data], { type: "text/csv;charset=utf-8" }));
  generatedUrls.push(url);
  return url;
}
function downloadLink(id, url, name, text) {
  const link = byId(id);
  link.hidden = !url;
  if (!url) return link.removeAttribute("href");
  link.href = url;
  link.download = name;
  if (text) link.textContent = text;
}
const seriesKeys = {
  clickhouse: "clickhouse_published",
  opensearch: "opensearch_published",
  duckdb: "duckdb_published",
};
const metricOrder = ["cold_ms", "warm_ms", "cached_ms", "cold_p95_ms", "warm_p95_ms", "cold_cpu_seconds", "warm_cpu_seconds", "cold_gets", "warm_gets", "cold_bytes", "warm_bytes", "requests", "answers_equal"];
/** Every series the test's files hold, whatever is hidden. */
function exportSeries() {
  const base = buildTrial({ ...current, set: chosenSet });
  const series = base.entrants.map((entrant) => ({
    entrant,
    key: entrant.run || entrant.unloaded || entrant.ours
      ? entrant.id.replaceAll("-", "_") + "_lake_trials"
      : entrant.id === "quickwit"
        ? "datadog_byoc_published"
        : (seriesKeys[entrant.id] ?? entrant.full.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "")),
  }));
  return { base, series };
}
/** An engine's marks in the words of the test's file: what differed in how its record was made, and which of its figures are ranked. */
const markText = (entrant) => entrant.marks.map((mark) => mark.text).join(" ");
/**
 * The measures over a hard test's questions once more, each engine's over the ones it answered, with the ids of
 * those it failed and those it was not asked. The rows above these hold a figure only where it is over them all.
 */
function answeredRows(base, series) {
  if (base.field) return [];
  const over = ["cold_ms", "warm_ms", "cold_gets", "cold_bytes", "warm_gets", "warm_bytes"].map((measure) => [
    measure + "_over_answered", base.measures[measure][0] + ", over the " + base.units + " the engine answered", base.measures[measure][1],
    ...series.map(({ entrant }) => entrant.part?.[measure] ?? entrant.whole[measure]),
  ]).filter((row) => row.slice(3).some(finite));
  // The figures of a load the test does not rank are not in the rows of those it does.
  const apart = Object.values(base.measureGroups).flat().filter((measure) => series.some(({ entrant }) => finite(entrant.apart?.[measure])))
    .map((measure) => [measure + "_not_ranked", base.measures[measure][0] + ", of a load the test does not rank", base.measures[measure][1], ...series.map(({ entrant }) => entrant.apart?.[measure])]);
  const list = (name, label, read) => [name, label, "ids", ...series.map(({ entrant }) => read(entrant).join("; "))];
  const what = base.units[0].toUpperCase() + base.units.slice(1);
  // Whether each engine has a table at all, and where it has none how each attempt at its load ended.
  const loads = (name, label, read) => [name, label, "text", ...series.map(({ entrant }) => read(entrant))];
  return [
    loads("load_status", "Load", (entrant) => (entrant.unloaded ? "did not complete" : "completed")),
    loads("load_attempts", "How each attempt at a load that did not complete ended", (entrant) => entrant.unloaded?.load.attempts.map(attemptText).join(" ") ?? ""),
    ...apart,
    ...over,
    list("failed_ids", what + " failed, and how", (entrant) => entrant.failures.map((failure) => failure.id + " " + failedHow(failure))),
    list("not_asked_ids", what + " not asked", (entrant) => entrant.unasked.map((left) => left.id)),
    // What a marked record was made with that is not the test's rule or its engine's earlier settings: the last row, where any record has a mark.
    ...(series.some(({ entrant }) => entrant.marks.length) ? [loads("mark", "What differed in how a marked record was made, and whether its load is ranked", (entrant) => markText(entrant))] : []),
  ];
}
function updateDownloads() {
  // The files are of the test and of the set of questions on screen.
  const name = trial.id + (trial.second ? "-" + trial.set : "");
  if (downloadKey === name) return;
  downloadKey = name;
  for (const url of generatedUrls) URL.revokeObjectURL(url);
  generatedUrls = [];
  const { base, series } = exportSeries();
  const columns = series.flatMap(({ entrant, key: name }) =>
    metricOrder.filter((metric) => base.questions.some((q) => finite(entrant.query(q)?.[metric]))).map((metric) => ({ entrant, metric, name: name + "_" + metric })),
  );
  // On a hard test every engine has a column that says what became of each question: answered, failed and how, or not asked.
  const told = base.field ? [] : series.filter(({ entrant }) => !entrant.pending);
  const became = (entrant, q) => {
    if (entrant.unloaded) return ["not asked: load did not complete", [entrant.notAsked(q) + ".", ...entrant.unloaded.load.attempts.map(attemptText)].join(" ")];
    const failure = entrant.failed(q);
    return entrant.notAsked(q) ? ["not asked", entrant.notAsked(q)] : failure ? ["failed: " + failedHow(failure), failedWhy(failure)] : entrant.query(q) ? ["answered", ""] : ["", ""];
  };
  // How many requests a failed question had, and how many of them were answered right, its record counts as it does for any other.
  const value = ({ entrant, metric }, q) => (["requests", "answers_equal"].includes(metric) ? (entrant.counted?.(q) ?? entrant.query(q)) : entrant.query(q))?.[metric];
  const named = base.field ? [] : ["name", "siglake_sql"];
  // The last columns: the mark of each engine whose record has one, in words, on every line that carries a figure of it.
  const marked = told.filter(({ entrant }) => entrant.marks.length);
  const queryRows = [
    ["id", "family", "description", "sql", ...named, ...told.flatMap(({ key }) => [key + "_status", key + "_status_reason"]), ...columns.map((column) => column.name), ...marked.map(({ key }) => key + "_mark")],
    ...base.questions.map((q) => [q.id, q.family, q.description, q.sql, ...named.map((key) => q[key]), ...told.flatMap(({ entrant }) => became(entrant, q)), ...columns.map((column) => value(column, q)), ...marked.map(({ entrant }) => markText(entrant))]),
  ];
  const measures = Object.values(base.measureGroups)
    .flat()
    .filter((measure) => base.measures[measure] && series.some(({ entrant }) => finite(entrant.whole[measure])));
  const wholeRows = [
    ["metric", "label", "unit", ...series.map((item) => item.key)],
    ...measures.map((measure) => [measure, ...base.measures[measure], ...series.map(({ entrant }) => entrant.whole[measure])]),
    ...answeredRows(base, series),
  ];
  const queriesUrl = csvUrl(queryRows);
  const whose = base.lone ? "One engine" : "All engines";
  downloadLink("top-csv", queriesUrl, name + "-comparison-queries.csv");
  downloadLink("method-csv", queriesUrl, name + "-comparison-queries.csv", whose + " · query CSV");
  downloadLink("whole-csv", csvUrl(wholeRows), name + "-comparison-measures.csv", whose + " · aggregate CSV");
  const next = base.entrants.find((entrant) => entrant.id === "siglake-next");
  const { meta } = current;
  // The query CSV above holds all that the importer's own CSV of a hard test does, so that file is offered on Hippodrome only.
  const csv = trial.field ? meta.csv : null;
  downloadLink("trial-json", assetUrl(meta.data), meta.data.split("/").at(-1), next.full + " · test data (JSON)");
  downloadLink("trial-csv", csv ? assetUrl(csv) : null, csv?.split("/").at(-1), next.full + " · " + trial.units + " CSV");
  byId("field-json").hidden = !trial.field;
}

// -------------------------------------------------------------------- render

/** The published field stands beside a test only where it is of the same rows and holds every engine's figures for every query. */
function usableField(field, data) {
  const engines = Object.values(field?.engines ?? {});
  return (
    engines.length > 0 &&
    field.cohort?.rows === data.rows &&
    engines.every((engine) => data.questions.every((q) => engine.queries?.[q.id]?.cold_ms > 0 && engine.queries[q.id].hot_ms > 0))
  );
}
function view() {
  return { trial, entrants, hidden, tab, attempt, s3Unit, redraw: renderResults };
}
function renderResults() {
  renderBoard(view());
  renderQueries(view());
}
function render() {
  const { meta } = current;
  trial = buildTrial({ ...current, set: chosenSet });
  if (trial.entrants.every((entrant) => hidden.has(entrant.id))) trial.entrants.forEach((entrant) => hidden.delete(entrant.id));
  entrants = trial.entrants.filter((entrant) => !hidden.has(entrant.id));
  writeUrl();
  renderTests();
  renderSets();
  updateFilters();
  // A test of one engine has no engine to choose, and a comparison of S3 traffic needs a cold count to compare.
  document.querySelectorAll(".choose-engines").forEach((button) => (button.hidden = trial.lone));
  const counted = trial.entrants.some((entrant) => finite(entrant.whole.cold_bytes) || finite(entrant.part?.cold_bytes));
  document.querySelector('[data-race="s3"]').hidden = !counted;
  if (!counted && tab === "s3") tab = "query";
  setPressed("[data-race]", "race", tab);
  setPressed("[data-attempt]", "attempt", attempt);
  setPressed("[data-s3]", "s3", s3Unit);
  byId("phase").value = attempt;

  // The engines in the test with these questions, one whose load did not complete among them. In a set nobody was asked at these rows there are none.
  const measured = trial.entrants.filter((entrant) => !entrant.pending).length;
  const count = trial.questions.length + " " + trial.units;
  byId("hero-subtitle").textContent =
    (trial.unrun ? count + " · not yet run · " : measured + (measured === 1 ? " engine" : " engines") + " · " + count + " · ") + rowsShort(trial.rows) +
    (trial.field ? " OTel log rows" : " log rows over 90 days");
  const next = trial.entrants.find((entrant) => entrant.id === "siglake-next");
  const timed = trial.runs.filter((entrant) => !entrant.pending);
  const note = [
    testName(meta),
    trial.second ? count : "",
    trial.unrun ? "not yet run at " + rowsWord(trial.rows) + " rows" : "",
    next.pending ? "" : next.full + " " + next.own.release,
    trial.field
      ? ["published " + sentenceList(trial.entrants.filter((entrant) => entrant.id !== "siglake-next" && !entrant.ours).map((entrant) => entrant.name)), ...trial.entrants.filter((entrant) => entrant.ours).map((entrant) => "Lake Trials run of " + entrant.name)].join(" · ")
      : timed.length ? "Lake Trials run" + (timed.length === 1 ? "" : "s") + " of " + sentenceList(timed.map((entrant) => entrant.name)) : "",
    ...trial.unloaded.map((entrant) => entrant.name + ": " + flagText(trial, entrant)),
  ].filter(Boolean).join(" · ");
  for (const name of ["overview", "queries", "method"]) byId(name + "-note").textContent = note;
  document.querySelectorAll("[data-trial-name]").forEach((node) => (node.textContent = testName(meta)));

  const telemetry = byId("published-telemetry");
  telemetry.closest("details").hidden = !trial.field;
  if (trial.field) kvRows(telemetry, Object.entries(trial.field.engines).map(([id, engine]) => [id === "quickwit" ? "Datadog BYOC" : engine.label, engine.storage_telemetry]));

  renderResults();
  renderIngest(view());
  renderStorage(view());
  costSeries = renderCost(view());
  renderOwnFacts(view());
  byId("method-lede").textContent = "How the " + testName(meta) + " test was run. Every figure on this page is read from a published file.";
  for (const id of ["method-list", "method-glance"]) renderGlance(view(), byId(id));
  renderMethod(view(), byId("method-list-full"));
  renderLoads(view());
  renderMarked(view());
  renderBeside(view());
  byId("ledger-summary").textContent = "All measures of the " + testName(meta) + " test";
  renderLedger();
  const unasked = ", not yet run on these " + trial.units;
  kvRows(byId("method-identity"), [
    ["Test", testName(meta)],
    ...(trial.sets.length > 1 ? [["Asked", count]] : []),
    ["Input rows", decimal(trial.rows, 0)],
    [next.full, "release " + next.own.release + (next.pending ? unasked : "")],
    ...(trial.field
      ? [
          ["Published field", trial.field.cohort.publisher], ["Published data revision", trial.field.cohort.data_revision],
          ...trial.entrants.filter((entrant) => entrant.ours).map((entrant) => [entrant.name + " run", entrant.ours.engine + ", " + entrant.ours.measurement_date + ", by Lake Trials"]),
        ]
      : [
          ...trial.runs.map((entrant) => [entrant.name + " run", entrant.run.engine + ", " + entrant.run.collected + (entrant.pending ? unasked : "")]),
          ...trial.unloaded.map((entrant) => [entrant.name + " run", entrant.unloaded.engine + ", " + entrant.unloaded.collected + ", " + flagText(trial, entrant)]),
        ]),
  ]);
  updateDownloads();
  if (picker.open) updatePicker();
  showView();
  drawCost();
}

async function loadTest(id) {
  const seq = ++requestNumber;
  const meta = tests.find((entry) => entry.id === id) ?? tests[0];
  try {
    if (!trial) status("Loading measurements…");
    const data = await json(assetUrl(meta.data));
    if (data.id !== meta.id || data.rows !== meta.rows || data.questions.length !== meta.questions) throw Error("Invalid test");
    // The index and the file must name the same sets of questions, each with as many.
    const sets = data.sets ?? [];
    if ((meta.sets ?? []).length !== sets.length || sets.some((set, index) => set.id !== meta.sets[index].id || set.count !== meta.sets[index].questions)) throw Error("Invalid test");
    // The test's file says whether it stands beside the published field.
    const field = data.published_field ? await json("data/published-field.json") : null;
    if (data.published_field && !usableField(field, data)) throw Error("Invalid field");
    if (seq !== requestNumber) return;
    if (current?.meta.id !== meta.id) {
      page = 0;
      expanded = null;
    }
    current = { meta, data, field };
    status("");
    render();
  } catch {
    if (seq !== requestNumber) return;
    if (trial) {
      render();
      status("Could not load " + testName(meta) + ". Showing " + testName(current.meta) + ".", () => loadTest(id));
    } else {
      showView();
      byId("top-csv").hidden = true;
      status("Could not load the measurements.", () => loadTest(id));
    }
  }
}
async function start() {
  try {
    tests = (await json("data/runs.json")).tests;
    if (!Array.isArray(tests) || !tests.length) throw Error("Missing tests");
    renderTests();
    await loadTest(tests.find((entry) => entry.id === params.get("test"))?.id ?? tests[0].id);
    if (location.hash.startsWith("#method-")) showPlace();
  } catch {
    cache.delete("data/runs.json");
    status("Could not load the test index.", start);
  }
}

// -------------------------------------------------------------------- events

for (const id of ["search", "family", "metric", "phase", "order"])
  byId(id).addEventListener(id === "search" ? "input" : "change", () => {
    page = 0;
    expanded = null;
    if (location.hash.startsWith("#query-")) history.replaceState(null, "", location.pathname + location.search + "#queries");
    if (id === "phase" && trial) return setAttempt(byId("phase").value);
    renderExplorer();
  });
function movePage(delta) {
  expanded = null;
  page += delta;
  if (location.hash.startsWith("#query-")) history.replaceState(null, "", location.pathname + location.search + "#queries");
  renderExplorer();
}
byId("previous").addEventListener("click", () => movePage(-1));
byId("next").addEventListener("click", () => movePage(1));
byId("ledger-group").addEventListener("change", () => {
  if (trial) renderLedger();
});

function setTab(value) {
  tab = value;
  setPressed("[data-race]", "race", tab);
  renderBoard(view());
}
function setAttempt(value) {
  attempt = value;
  setPressed("[data-attempt]", "attempt", attempt);
  byId("phase").value = attempt;
  writeUrl();
  renderResults();
  renderExplorer();
}
function setS3(value) {
  s3Unit = value;
  setPressed("[data-s3]", "s3", s3Unit);
  renderBoard(view());
}
document.querySelectorAll("[data-race]").forEach((button) => button.addEventListener("click", () => trial && setTab(button.dataset.race)));
document.querySelectorAll("[data-attempt]").forEach((button) => button.addEventListener("click", () => trial && setAttempt(button.dataset.attempt)));
document.querySelectorAll("[data-s3]").forEach((button) => button.addEventListener("click", () => trial && setS3(button.dataset.s3)));

// The engine palette.
const picker = byId("engine-dialog");
function updatePicker() {
  const list = byId("engine-options");
  const shown = trial.entrants.filter((entrant) => !hidden.has(entrant.id));
  const focused = document.activeElement?.dataset?.engineOption;
  const option = (entrant) => {
    const item = element("li"),
      button = element("button", undefined, "palette-option");
    button.type = "button";
    button.setAttribute("role", "checkbox");
    button.dataset.engineOption = entrant.id;
    const checked = !hidden.has(entrant.id);
    button.setAttribute("aria-checked", String(checked));
    const only = checked && shown.length === 1;
    if (only) button.setAttribute("aria-disabled", "true");
    const box = element("span", checked ? "✓" : "", "palette-box");
    box.setAttribute("aria-hidden", "true");
    button.append(box, engineLabel(entrant), element("span", [flagText(trial, entrant), entrant.machine].filter(Boolean).join(" · "), "palette-machine"));
    button.addEventListener("click", () => {
      if (only) return;
      if (hidden.has(entrant.id)) hidden.delete(entrant.id);
      else hidden.add(entrant.id);
      render();
    });
    item.append(button);
    return item;
  };
  list.replaceChildren(...trial.entrants.map(option));
  byId("engine-count").textContent = shown.length + " / " + trial.entrants.length + " shown";
  if (focused) list.querySelector('[data-engine-option="' + focused + '"]')?.focus();
}
function togglePicker() {
  if (picker.open) picker.close();
  else if (trial && !trial.lone) {
    updatePicker();
    picker.showModal();
    byId("engine-options").querySelector("button")?.focus();
  }
}
document.querySelectorAll(".choose-engines").forEach((button) => button.addEventListener("click", togglePicker));
picker.addEventListener("click", (event) => {
  if (event.target !== picker) return;
  const box = picker.getBoundingClientRect();
  if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) picker.close();
});
picker.addEventListener("keydown", (event) => {
  if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
  const options = [...byId("engine-options").querySelectorAll("button")];
  const index = options.indexOf(document.activeElement);
  const target = event.key === "Home" ? 0 : event.key === "End" ? options.length - 1 : (index + (event.key === "ArrowDown" ? 1 : options.length - 1)) % options.length;
  event.preventDefault();
  options[target]?.focus();
});
for (const id of ["all-engines", "reset-engines"])
  byId(id).addEventListener("click", () => {
    hidden.clear();
    render();
  });

// A shortcut changes what is chosen and leaves the keyboard's place where it was, so what it chooses is marked
// as a click marks it. A browser rings whatever takes the keyboard's place after a key: that ring is for a
// reader who came to a control with the Tab key, and for that reader alone the place follows the tabs.
let tabbing = false;
window.addEventListener("keydown", (event) => { if (event.key === "Tab") tabbing = true; }, true);
window.addEventListener("pointerdown", () => { tabbing = false; }, true);
function shortcut(event) {
  event.preventDefault();
  // Chrome rings a button a click left the keyboard's place on, once any key is pressed.
  const held = document.activeElement;
  if (!tabbing && held instanceof HTMLElement && held !== document.body) held.blur();
}
window.addEventListener("keydown", (event) => {
  if (event.defaultPrevented || event.isComposing || !trial) return;
  const command = (event.ctrlKey || event.metaKey) && !event.altKey && (event.key.toLowerCase() === "k" || event.code === "Space");
  if (command) {
    event.preventDefault();
    if (!event.repeat) togglePicker();
    return;
  }
  if (picker.open || event.ctrlKey || event.metaKey || event.altKey || event.target?.isContentEditable || event.target?.closest?.("input, textarea, select")) return;
  const key = event.key.toLowerCase();
  const test = tests[Number(event.key) - 1];
  if (/^[1-9]$/.test(event.key) && test) {
    shortcut(event);
    loadTest(test.id);
    return;
  }
  if (key === "w") {
    shortcut(event);
    setAttempt(attempt === "cold" ? "warm" : "cold");
    return;
  }
  if (key === "g") {
    shortcut(event);
    setS3(s3Unit === "bytes" ? "gets" : "bytes");
    return;
  }
  if (key === "a" && trial.sets.length > 1) {
    shortcut(event);
    setSet(trial.sets[(trial.sets.findIndex((set) => set.id === trial.set) + 1) % trial.sets.length].id);
    return;
  }
  const buttons = Array.from(byId("race-tabs").querySelectorAll("[data-race]")).filter((button) => !button.hidden);
  const index = buttons.findIndex((button) => button.dataset.race === tab);
  let target = buttons.find((button) => button.getAttribute("aria-keyshortcuts") === key);
  if (event.key === "ArrowLeft") target = buttons[(index + buttons.length - 1) % buttons.length];
  if (event.key === "ArrowRight") target = buttons[(index + 1) % buttons.length];
  if (target) {
    const among = tabbing && buttons.includes(document.activeElement);
    shortcut(event);
    if (route() !== "overview") {
      history.pushState(null, "", location.pathname + location.search + "#overview");
      showView();
    }
    setTab(target.dataset.race);
    if (among) target.focus();
  }
});
window.addEventListener("hashchange", () => {
  showView();
  showPlace();
  drawCost();
});

const drawCost = mountCostChart(byId("cost-chart"), byId("cost-tip"), () => costSeries);
const themeButton = byId("theme");
function setTheme(light) {
  document.documentElement.dataset.theme = light ? "light" : "dark";
  const label = light ? "Switch to dark theme" : "Switch to light theme";
  themeButton.setAttribute("aria-label", label);
  themeButton.title = label;
  themeButton.textContent = light ? "☾" : "☼";
  document.querySelector('meta[name="theme-color"]').content = getComputedStyle(document.documentElement).getPropertyValue("--paper").trim();
  drawCost();
}
let savedTheme;
try {
  savedTheme = localStorage.getItem("appearance");
} catch {}
setTheme(savedTheme === "light");
themeButton.addEventListener("click", () => {
  setTheme(document.documentElement.dataset.theme !== "light");
  try {
    localStorage.setItem("appearance", document.documentElement.dataset.theme);
  } catch {}
});
showView();
start();
import("./lake.js")
  .then(({ mountLake }) => {
    const button = byId("motion");
    button.hidden = false;
    mountLake(byId("lake"), button);
  })
  .catch(() => {
    byId("motion").hidden = true;
  });
