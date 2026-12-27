// One model for every test: who was measured, by which file, and what each engine lacks.
// An engine is in a test only where a file holds its measurement for that test.
// Nothing here estimates a figure. A value an engine's file does not hold stays null.

export const MIB = 1 << 20;

export const engineNames = {
  "siglake-next": "Siglake 1.0",
  quickwit: "Datadog BYOC",
  clickhouse: "ClickHouse",
  opensearch: "OpenSearch",
  duckdb: "DuckDB",
};

export const familyNames = {
  count: "Counts",
  group_by: "Group-bys",
  recent: "Time-window fetches",
};
export const familySingular = {
  count: "count",
  group_by: "group-by",
  recent: "fetch",
};

const groups = {
  ingest: ["load_wall", "throughput", "mib_per_s", "ack_throughput", "ack_mib_per_s", "load_mbps", "engine_cpu", "client_cpu", "cpu_per_m", "cores", "rows"],
  storage: ["live_bytes", "bytes_per_row", "live_files", "live_objects", "physical_bytes"],
  query: ["cold_ms", "warm_ms", "cached_ms", "cold_cpu_seconds", "warm_cpu_seconds", "cold_gets", "warm_gets", "cold_bytes", "warm_bytes", "qualified", "failed", "not_asked", "attempts"],
  cost: ["ingest_cost", "node_cost", "live_cost", "search_cost", "warm_cost"],
};
const extraMeasures = {
  mib_per_s: ["Ingest throughput as uncompressed OTLP", "MiB/s"],
  ack_throughput: ["Ingest throughput while sending (acknowledged)", "rows/s"],
  ack_mib_per_s: ["Acknowledged ingest throughput as uncompressed OTLP", "MiB/s"],
  bytes_per_row: ["Live data and indexes per row", "B/row"],
  cached_ms: ["Fully cached latency (geometric mean)", "ms"],
};
const hippodromeMeasures = {
  load_wall: ["Load time", "s"],
  throughput: ["Ingest throughput", "rows/s"],
  mib_per_s: extraMeasures.mib_per_s,
  ack_throughput: extraMeasures.ack_throughput,
  ack_mib_per_s: extraMeasures.ack_mib_per_s,
  load_mbps: ["Input throughput by the publisher's uncompressed size", "MB/s"],
  engine_cpu: ["Ingest engine CPU", "CPU-s"],
  client_cpu: ["Ingest client CPU", "CPU-s"],
  cpu_per_m: ["Engine CPU per million rows", "CPU-s/1M rows"],
  cores: ["Mean engine CPU during ingestion", "cores"],
  rows: ["Rows in settled layout", "count"],
  live_bytes: ["Live data and indexes", "bytes"],
  bytes_per_row: extraMeasures.bytes_per_row,
  live_files: ["Live data files or splits", "count"],
  live_objects: ["Live data and index objects", "count"],
  cold_ms: ["Cold latency (57-query geometric mean)", "ms"],
  warm_ms: ["Warm latency (57-query geometric mean)", "ms"],
  cached_ms: extraMeasures.cached_ms,
  cold_cpu_seconds: ["Engine CPU across 57 cold queries", "CPU-s"],
  warm_cpu_seconds: ["Engine CPU across 57 warm queries", "CPU-s"],
  cold_gets: ["Cold object GETs across 57 queries", "count"],
  warm_gets: ["Warm object GETs across 57 queries", "count"],
  cold_bytes: ["Cold object bytes across 57 queries", "bytes"],
  warm_bytes: ["Warm object bytes across 57 queries", "bytes"],
  qualified: ["Queries with a checked answer", "count"],
  attempts: ["Completed headline attempts", "count"],
  ingest_cost: ["Modeled ingest engine CPU cost", "USD"],
  node_cost: ["Modeled node cost of the load", "USD"],
  live_cost: ["Modeled live storage per month", "USD"],
  search_cost: ["Modeled cost per 1,000 cold searches", "USD"],
  warm_cost: ["Modeled cost per 1,000 warm searches", "USD"],
};
const hardMeasures = (many) => ({
  load_wall: ["Load time", "s"],
  throughput: ["Ingest throughput", "rows/s"],
  mib_per_s: extraMeasures.mib_per_s,
  ack_throughput: extraMeasures.ack_throughput,
  ack_mib_per_s: extraMeasures.ack_mib_per_s,
  engine_cpu: ["Ingest engine CPU", "CPU-s"],
  rows: ["Rows counted in the table", "count"],
  live_bytes: ["Live data and indexes", "bytes"],
  bytes_per_row: extraMeasures.bytes_per_row,
  live_files: ["Live data files or splits", "count"],
  physical_bytes: ["Physical storage including history", "bytes"],
  cold_ms: ["Cold latency (geometric mean)", "ms"],
  warm_ms: ["Warm latency (geometric mean)", "ms"],
  cached_ms: extraMeasures.cached_ms,
  cold_gets: ["Cold object GETs across the " + many, "count"],
  cold_bytes: ["Cold object bytes across the " + many, "bytes"],
  warm_gets: ["Warm object GETs across the " + many, "count"],
  warm_bytes: ["Warm object bytes across the " + many, "bytes"],
  qualified: [many[0].toUpperCase() + many.slice(1) + " with a checked answer", "count"],
  failed: [many[0].toUpperCase() + many.slice(1) + " failed", "count"],
  not_asked: [many[0].toUpperCase() + many.slice(1) + " not asked", "count"],
});

const finite = (value) => typeof value === "number" && Number.isFinite(value);

/** The publisher says "hot" for the repeated request. This site says warm. */
function warmKey(key) {
  return key.startsWith("hot_") ? "warm_" + key.slice(4) : key;
}
function warmKeys(values) {
  if (!values) return null;
  return Object.fromEntries(Object.entries(values).map(([key, value]) => [warmKey(key), value]));
}
function memo(read) {
  const kept = new Map();
  return (question) => {
    if (!kept.has(question.id)) kept.set(question.id, read(question) ?? null);
    return kept.get(question.id);
  };
}

function questionTitle(question, hippodrome) {
  if (!hippodrome) return question.description;
  const qualified = question.description.match(/\((.+)\)$/);
  if (qualified) return qualified[1];
  const filter = question.description.match(/filter=(\S+)/)?.[1]?.replaceAll(",", " + ").replaceAll("_", " ");
  const freq = { hi: "high frequency", mid: "medium frequency", lo: "low frequency" }[question.description.match(/freq=(\S+)/)?.[1]];
  return [filter, freq].filter(Boolean).join(", ") || question.description;
}

const latencies = ["cold_ms", "warm_ms", "cached_ms"];
const counters = ["cold_gets", "cold_bytes", "warm_gets", "warm_bytes"];

/** The figures over all of a set's questions of an engine that has them over some only: none, so that nothing can rank it by a mean its failures are missing from. */
const noneOf = (figures) => Object.fromEntries(Object.keys(figures).map((key) => [key, null]));

/** The release. It is held to the rule of the other engines: a question with an answer that was not the reference answer is failed, and has no figure. */
function nextEntrant(data) {
  const own = data.siglake,
    marks = own.marks ?? [];
  // A set of questions it has not been asked: it keeps its load and its table, and has no figure for a question.
  const pending = !own.latency;
  const reads = own.object_reads ?? {};
  const failures = data.questions
    .filter((q) => q.siglake?.answer === "differs")
    .map((q) => ({ id: q.id, name: q.name ?? q.description, failed: "wrong_answer" }));
  const whole = {
    load_wall: own.load.seconds,
    throughput: own.load.rows_per_s,
    mib_per_s: own.load.mib_per_s,
    ack_throughput: own.load.acknowledged_rows_per_s,
    ack_mib_per_s: own.load.acknowledged_mib_per_s,
    engine_cpu: own.load.engine_cpu_seconds,
    rows: own.checked.counted_rows,
    live_bytes: own.stored.bytes,
    bytes_per_row: own.stored.bytes_per_row,
    live_files: own.stored.files,
    cold_ms: own.latency?.cold_ms ?? null,
    warm_ms: own.latency?.warm_ms ?? null,
    cached_ms: own.latency?.cached_ms ?? null,
    cold_gets: reads.cold_gets ?? null,
    cold_bytes: reads.cold_bytes ?? null,
    warm_gets: reads.warm_gets ?? null,
    warm_bytes: reads.warm_bytes ?? null,
    qualified: own.checked.matching ?? null,
    failed: pending ? null : failures.length,
    not_asked: pending ? null : 0,
    ...(own.cost ?? {}),
  };
  const wrong = new Map(failures.map((failure) => [failure.id, failure]));
  const byId = new Map(data.questions.map((q) => [q.id, wrong.has(q.id) ? null : q.siglake]));
  let part = null;
  if (failures.length) {
    const held = [...byId.values()].filter(Boolean);
    const over = (keys, join) => Object.fromEntries(keys.map((key) => [key, held.length && held.every((figures) => finite(figures[key])) ? join(held.map((figures) => figures[key])) : null]));
    const figures = { ...over(latencies, geometricMean), ...over(counters, (values) => values.reduce((sum, value) => sum + value, 0)) };
    part = { questions: held.length, ...figures };
    Object.assign(whole, noneOf(figures));
    // A search is priced on its mean over every question.
    for (const key of ["search_cost", "warm_cost"]) if (key in whole) whole[key] = null;
  }
  return {
    id: "siglake-next",
    name: markedName({ label: own.name, marks }),
    full: markedName({ label: own.label, marks }),
    label: own.label,
    marks,
    subtitle: [own.stage, own.release].filter(Boolean).join(" "),
    short: own.stage ?? own.release,
    source: "Measured run",
    machine: own.machine.instance + " · " + own.machine.region,
    whole,
    units: { kind: "files", count: own.stored.files },
    perQuestion: data.questions.every((q) => q.siglake),
    query: (question) => byId.get(question.id) ?? null,
    notAsked: () => null,
    failed: (question) => wrong.get(question.id) ?? null,
    failures,
    unasked: [],
    part,
    // The file's own means of the families are over every question of each.
    families: part ? null : own.families ?? null,
    pending,
    own,
  };
}

/** The release beside the engines of the published field, each as its publisher measured it, and those of the test's file that Lake Trials ran itself. */
function hippodromeEntrants(data, field) {
  const perRow = data.input_bytes_per_row;
  const entrants = [nextEntrant(data)];
  const published = ["quickwit", "clickhouse", "opensearch", "duckdb"].filter((id) => field.engines[id]).map((id) => ({ id, name: engineNames[id], engine: field.engines[id] }));
  // `ours` is the test's own record of the engine: its figures are no publisher's, and every word beside them says so.
  const run = (data.field_runs ?? []).map((ours) => ({ id: ours.id, name: ours.label, engine: ours, ours }));
  for (const { id, name, engine, ours } of [...published, ...run]) {
    // A query of our own run with another answer than the reference's is failed, as on a hard test: it has no figure, and the run no mean over them all.
    const failures = ours?.failed ?? [],
      wrong = new Map(failures.map((failure) => [failure.id, failure]));
    const whole = Object.fromEntries(Object.entries(engine).filter(([, value]) => value === null || typeof value === "number").map(([key, value]) => [warmKey(key), value]));
    if (finite(whole.throughput)) whole.mib_per_s = (whole.throughput * perRow) / MIB;
    if (finite(whole.live_bytes) && finite(whole.rows)) whole.bytes_per_row = whole.live_bytes / whole.rows;
    if (ours) Object.assign(whole, { failed: failures.length, not_asked: 0 });
    entrants.push({
      id,
      name: ours ? markedName(ours) : name,
      label: name,
      ...(ours
        ? { marks: ours.marks ?? [], subtitle: "Lake Trials run", short: "our run", source: "Lake Trials run", machine: ours.machine + " · " + ours.region, ours }
        : { subtitle: "published", source: "Published result", machine: field.cohort.hardware + " · " + field.cohort.region }),
      whole,
      units: engine.layout_units,
      perQuestion: true,
      query: memo((q) => (wrong.has(q.id) ? null : warmKeys(engine.queries[q.id]))),
      failed: (question) => wrong.get(question.id) ?? null,
      failures,
      unasked: [],
      part: ours?.part ? warmKeys(ours.part) : null,
      version: engine.version,
      measured: engine.measurement_date,
      rounds: engine.rounds,
      loaded: { until: engine.load_until, recorded: engine.load_wall_recorded, settle_check: engine.settle_check },
      // What the publisher says its warm requests read, where that is not S3.
      warmIs: engine.warm_is ?? null,
    });
  }
  return entrants;
}

/** An engine's name as every table, label and line has it: with an asterisk where its record has a mark, so that no figure of that record stands without one. */
const markedName = (run) => run.label + (run.marks?.length ? "*" : "");

/**
 * Another engine of a hard test, from the record of its one Lake Trials run.
 * A question it has no figure for is one of two things, which are never added together: `failures` are those it
 * was asked and did not answer by the rule, and `unasked` those it could not be asked, with the record's reason.
 * A mean or a sum over fewer questions than the set has is not the measure the others hold, so an engine
 * without a figure for them all keeps those under `part` and has none to be ranked by.
 * In a set of questions no record of it holds, it is pending: it keeps its load and its table, and no more.
 * `marks` are what its record says it was made with that is not the test's rule or the engine's earlier settings.
 * By two kinds of them the table was made on other hardware, another machine or the test's with a disk added: the time and the rates of such a load are kept under
 * `apart`, for the same reason as `part`, and nothing can rank them or set another engine's against them. What it
 * stored is bytes, whichever machine wrote them, and is ranked with the others'.
 */
function runEntrant(data, run) {
  const perRow = data.input_bytes_per_row;
  const pending = !run.latency;
  const byId = new Map(run.operations.map((operation) => [operation.id, operation]));
  const every = !pending && run.latency.questions === data.questions.length;
  const reads = run.object_reads ?? {};
  const over = {
    cold_ms: run.latency?.cold_ms ?? null, warm_ms: run.latency?.warm_ms ?? null,
    cold_gets: reads.cold_gets ?? null, cold_bytes: reads.cold_bytes ?? null, warm_gets: reads.warm_gets ?? null, warm_bytes: reads.warm_bytes ?? null,
  };
  const failures = run.failed ?? [],
    unasked = run.not_asked ?? [];
  const figures = (question) => {
    const operation = byId.get(question.id);
    return operation?.asked && !operation.failed ? operation : null;
  };
  const marks = run.marks ?? [];
  const whole = {
    load_wall: run.load.seconds,
    throughput: run.load.rows_per_s,
    mib_per_s: (run.load.rows_per_s * perRow) / MIB,
    // The test's rows, unless its record says that its own count of them is another number.
    rows: marks.find((mark) => mark.kind === "count_not_equal")?.stated.rows_counted ?? data.rows,
    live_bytes: run.stored.bytes,
    bytes_per_row: run.stored.bytes_per_row,
    // Parts and segments are not files: the count stays with the engine's own unit.
    live_files: ["files", "splits"].includes(run.stored.units.kind) ? run.stored.units.count : null,
    physical_bytes: run.stored.physical_bytes,
    ...(every ? over : noneOf(over)),
    qualified: pending ? null : run.operations.filter((operation) => operation.asked && !operation.failed && operation.answers_equal === operation.requests).length,
    failed: pending ? null : failures.length,
    not_asked: pending ? null : unasked.length,
  };
  let apart = null;
  if (marks.some((mark) => !mark.load_ranked)) {
    apart = Object.fromEntries(["load_wall", "throughput", "mib_per_s"].map((key) => [key, whole[key]]));
    Object.assign(whole, noneOf(apart));
  }
  return {
    id: run.id,
    name: markedName(run),
    label: run.label,
    marks,
    apart,
    subtitle: "Lake Trials run",
    short: "our run",
    source: "Lake Trials run",
    machine: run.machine.replace(/^one /, "") + (run.region ? " · " + run.region : ""),
    whole,
    units: run.stored.units,
    perQuestion: true,
    query: figures,
    // Why an operation has no figure, where the record says the engine was not asked it.
    notAsked: (question) => (byId.get(question.id)?.asked === false ? byId.get(question.id).reason : null),
    // How an operation it was asked ended, where it has no figure for it.
    failed: (question) => (byId.get(question.id)?.failed ? byId.get(question.id) : null),
    // Its requests for an operation and those answered right, which the record counts for a failed one too.
    counted: (question) => byId.get(question.id) ?? null,
    failures,
    unasked,
    part: every || pending ? null : { questions: run.latency.questions, ...over },
    families: run.families ?? null,
    pending,
    version: run.version,
    measured: run.collected,
    rounds: run.rounds,
    run,
  };
}

/**
 * An engine whose load of the test's rows did not complete, from the record of its attempts.
 * It has no table, so it was asked nothing: it failed no question, it is not one that has yet to be run, and it
 * has no measure of any kind. `unloaded` is its record. It has no `run`, so that nothing the page says of the
 * runs it timed is said of this engine too.
 */
function unloadedEntrant(data, record) {
  const reason = record.not_asked[0].reason;
  return {
    id: record.id,
    name: record.label,
    subtitle: "Lake Trials run",
    short: "our run",
    source: "Lake Trials run",
    machine: record.machine.replace(/^one /, "") + (record.region ? " · " + record.region : ""),
    whole: {},
    units: null,
    perQuestion: true,
    query: () => null,
    notAsked: () => reason,
    failed: () => null,
    failures: [],
    unasked: record.not_asked,
    part: null,
    families: null,
    pending: false,
    version: record.version,
    measured: record.collected,
    unloaded: record,
  };
}

/** A hard test: the release, and beside it the Lake Trials run of each engine the test's file holds a record of. */
function hardEntrants(data) {
  return [nextEntrant(data), ...data.engines.map((run) => (run.load.completed === false ? unloadedEntrant(data, run) : runEntrant(data, run)))];
}

export const unitsWord = (unit) => (unit === "operation" ? "operations" : "queries");

/**
 * A hard test's file as one of its other sets of questions sees it.
 * The file holds its first set at the top: its questions, its figures and each engine's operations. Another
 * set carries its own, and what it does not carry is the same for both: the loads and the tables they were
 * asked of. Nothing here joins the figures of two sets.
 */
function setData(file, set) {
  const own = set.siglake;
  return {
    ...file,
    unit: set.unit,
    questions: set.questions,
    siglake: {
      ...file.siglake,
      ...(own ?? {}),
      latency: own?.latency ?? null,
      checked: { ...(own?.checked ?? {}), counted_rows: file.siglake.checked.counted_rows },
      object_reads: own?.object_reads ?? null,
      families: own?.families ?? null,
      all_questions: null,
      cost: null,
      // What is said beside the load is of both sets, and what is said beside a mean is of one.
      notes: { load: file.siglake.notes?.load, ...(own?.notes ?? {}) },
    },
    engines: file.engines.map((run) => {
      const asked = set.engines.find((entry) => entry.id === run.id);
      return asked ? { ...run, ...asked } : { ...run, latency: null, operations: [], not_asked: [], failed: [], object_reads: null, checked: null, families: null };
    }),
  };
}

/**
 * Join a test's files into the entrants the page compares.
 * `field` is the published field, which only the Hippodrome test stands beside.
 * `set` names the set of questions to show, where the test's file holds more than one: its first otherwise.
 */
export function buildTrial({ meta, data: file, field, set: chosen }) {
  const sets = file.sets ?? [];
  const second = sets.find((entry) => entry.id === chosen && !entry.default) ?? null;
  const data = second ? setData(file, second) : file;
  const hippodrome = Boolean(data.published_field);
  const questions = data.questions.map((q) => ({ ...q, title: questionTitle(q, hippodrome) }));
  const entrants = hippodrome ? hippodromeEntrants(data, field) : hardEntrants(data);
  for (const entrant of entrants) {
    entrant.full ??= entrant.name;
    entrant.marks ??= [];
  }
  const families = hippodrome || second?.families ? Object.keys(familyNames).filter((key) => questions.some((q) => q.family === key)) : [];
  const many = unitsWord(data.unit);
  const runs = entrants.filter((entrant) => entrant.run);
  // Beside runs timed to other moments than a settled layout, the rate is not called settled.
  const hard = runs.length ? { ...hardMeasures(many), mib_per_s: ["Ingest throughput as uncompressed OTLP", "MiB/s"] } : hardMeasures(many);
  return {
    id: data.id,
    meta,
    data,
    // The sets of questions the test's file holds, the one shown, and the file's own account of it where it is not the first.
    sets: sets.map((entry) => ({ id: entry.id, unit: entry.unit, units: unitsWord(entry.unit), count: entry.count, first: Boolean(entry.default) })),
    set: (second ?? sets.find((entry) => entry.default))?.id ?? null,
    second,
    // A set no engine has been asked at these rows.
    unrun: entrants.every((entrant) => entrant.pending || entrant.unloaded),
    field: hippodrome ? field : null,
    label: data.label,
    rows: data.rows,
    perRow: data.input_bytes_per_row,
    unit: data.unit,
    units: many,
    scoring: hippodrome ? "capped" : "geomean",
    questions,
    families,
    entrants,
    // A test whose file holds one engine: nothing in it is ranked.
    lone: entrants.length === 1,
    // The other engines' own Lake Trials runs on this test, and those engines whose load of it did not complete.
    runs,
    unloaded: entrants.filter((entrant) => entrant.unloaded),
    measures: hippodrome ? hippodromeMeasures : hard,
    measureGroups: groups,
    costModel: hippodrome ? field.cost_model : null,
  };
}

export function rowsWord(rows) {
  if (rows % 1e9 === 0) return rows / 1e9 === 1 ? "1 billion" : rows / 1e9 + " billion";
  return rows.toLocaleString("en-US");
}
export function rowsShort(rows) {
  return rows % 1e9 === 0 ? rows / 1e9 + "B" : rows.toLocaleString("en-US");
}

function geometricMean(values) {
  return Math.exp(values.reduce((sum, value) => sum + Math.log(value), 0) / values.length);
}

/** Entrants with a positive latency for every one of these questions. */
export function complete(questions, entrants, attempt) {
  const key = attempt + "_ms";
  return entrants.filter((entrant) => questions.every((q) => entrant.query(q)?.[key] > 0));
}

/**
 * The published score: per question, each engine's time over the fastest of the engines
 * shown, capped at 100; the geometric mean of those; then relative to the best engine.
 */
export function cappedScores(questions, entrants, attempt) {
  const key = attempt + "_ms";
  const field = complete(questions, entrants, attempt);
  if (!field.length || !questions.length) return new Map();
  const totals = field.map(() => 0);
  for (const question of questions) {
    const times = field.map((entrant) => entrant.query(question)[key]);
    const best = Math.min(...times);
    times.forEach((time, index) => {
      totals[index] += Math.log(Math.min(100, time / best));
    });
  }
  const means = totals.map((total) => Math.exp(total / questions.length));
  const best = Math.min(...means);
  return new Map(
    field.map((entrant, index) => [
      entrant.id,
      { score: means[index] / best, rank: 1 + means.filter((mean) => mean < means[index]).length },
    ]),
  );
}

/**
 * The order of the engines that have no rank in a comparison over a set's questions. First those that answered every
 * question and whose files hold no such measure, so that none that failed one stands above them. Then those that did
 * not: the most questions answered first, then the fewest failed, then by name. Their means are over different
 * questions, so no mean orders them. Then those not yet asked the set, and last those whose load did not complete.
 */
export function unrankedOrder(entrants) {
  const group = (entrant) => (entrant.unloaded ? 3 : entrant.pending ? 2 : entrant.part ? 1 : 0);
  const within = (a, b) => b.part.questions - a.part.questions || a.failures.length - b.failures.length || a.name.localeCompare(b.name);
  return [...entrants].sort((a, b) => group(a) - group(b) || (group(a) === 1 ? within(a, b) : 0));
}

/** Of some of a set's questions, how many an engine answered, failed and was not asked, and its mean over those it answered. */
export function answeredOf(trial, entrant, questions, attempt, family = null) {
  const key = attempt + "_ms";
  const times = questions.map((q) => entrant.query(q)?.[key]).filter((time) => time > 0);
  const stated = questions === trial.questions ? entrant.part : family ? entrant.families?.[family] : null;
  return {
    of: questions.length,
    answered: times.length,
    failed: questions.filter((q) => entrant.failed?.(q)).length,
    unasked: questions.filter((q) => entrant.notAsked?.(q)).length,
    value: !times.length ? null : stated?.questions === times.length && finite(stated[key]) ? stated[key] : geometricMean(times),
  };
}

/**
 * The like-for-like figure beside an engine with a figure for some of the questions only: what another engine's
 * mean is over those same questions, and how many times that the first one's is. Null where either lacks one.
 */
export function overSame(trial, entrant, peer, attempt) {
  const key = attempt + "_ms";
  const mine = answeredOf(trial, entrant, trial.questions, attempt);
  const theirs = trial.questions.filter((q) => entrant.query(q)?.[key] > 0).map((q) => peer.query(q)?.[key]);
  if (!theirs.length || !theirs.every((time) => time > 0)) return null;
  const value = geometricMean(theirs);
  return { questions: theirs.length, value, ratio: mine.value / value };
}

/** The same of what the cold requests asked of the store: another engine's sum over the questions this one answered. */
export function readOverSame(trial, entrant, peer) {
  const held = trial.questions.filter((q) => entrant.query(q)).map((q) => peer.query(q));
  if (!held.length || !held.every((figures) => finite(figures?.cold_bytes) && finite(figures.cold_gets))) return null;
  const sum = (key) => held.reduce((total, figures) => total + figures[key], 0);
  return { questions: held.length, cold_bytes: sum("cold_bytes"), cold_gets: sum("cold_gets") };
}

/** Rank by one whole-run measure, lowest first. Entrants without it are returned apart, those whose load did not complete last. */
export function rankBy(entrants, read) {
  const have = entrants.filter((entrant) => finite(read(entrant)) && read(entrant) > 0);
  const sorted = [...have].sort((a, b) => read(a) - read(b));
  const least = sorted.length ? read(sorted[0]) : null;
  const rows = sorted.map((entrant, index) => ({ entrant, value: read(entrant), ratio: read(entrant) / least, rank: index + 1 }));
  rows.forEach((row, index) => {
    if (index && row.value === rows[index - 1].value) row.rank = rows[index - 1].rank;
  });
  const without = entrants.filter((entrant) => !have.includes(entrant));
  return { rows, without: [...without.filter((entrant) => !entrant.unloaded), ...without.filter((entrant) => entrant.unloaded)] };
}

/**
 * Query standings for the engines shown: the capped score where every question is held, else the geometric mean.
 * Only an engine that answered every one of the questions has a rank. The others follow in the order of unrankedOrder.
 */
export function queryStandings(trial, entrants, attempt, questions = trial.questions, family = null) {
  const key = attempt + "_ms";
  const whole = questions === trial.questions;
  const mean = (entrant) => {
    if (whole && finite(entrant.whole[key])) return entrant.whole[key];
    // A family's mean as the engine's file states it, where it has a figure for every question of the family.
    const stated = family ? entrant.families?.[family] : null;
    if (stated && stated.questions === questions.length && finite(stated[key])) return stated[key];
    const times = questions.map((q) => entrant.query(q)?.[key]);
    return times.every((time) => time > 0) ? geometricMean(times) : null;
  };
  if (trial.scoring === "capped") {
    const scores = cappedScores(questions, entrants, attempt);
    const rows = entrants
      .filter((entrant) => scores.has(entrant.id))
      .map((entrant) => ({ entrant, ratio: scores.get(entrant.id).score, rank: scores.get(entrant.id).rank, value: mean(entrant) }))
      .sort((a, b) => a.rank - b.rank || a.ratio - b.ratio);
    return { rows, without: unrankedOrder(entrants.filter((entrant) => !scores.has(entrant.id))) };
  }
  const { rows, without } = rankBy(entrants, mean);
  return { rows, without: unrankedOrder(without) };
}

export function decimal(value, digits) {
  return value.toLocaleString("en-US", { maximumFractionDigits: digits });
}

/** A measurement as text. An unavailable one is an en dash. */
export function reading(value, unit) {
  if (!finite(value)) return "–";
  if (unit === "ms") return value < 1000 ? decimal(value, 1) + " ms" : decimal(value / 1000, 2) + " s";
  if (unit === "s") {
    const seconds = Math.round(value);
    if (seconds < 60) return seconds + " s";
    if (seconds < 3600) return Math.floor(seconds / 60) + "m " + String(seconds % 60).padStart(2, "0") + "s";
    return Math.floor(seconds / 3600) + "h " + String(Math.floor((seconds % 3600) / 60)).padStart(2, "0") + "m";
  }
  if (unit === "bytes") {
    for (const [scale, label] of [[1e12, "TB"], [1e9, "GB"], [1e6, "MB"], [1e3, "kB"]])
      if (value >= scale) return decimal(value / scale, value >= scale * 100 ? 0 : value >= scale * 10 ? 1 : 2) + " " + label;
    return decimal(value, 0) + " B";
  }
  if (unit === "USD") return "$" + value.toFixed(value < 0.1 ? 4 : value < 100 ? 2 : 0);
  if (unit === "count") return decimal(value, 0);
  if (unit === "rows/s") return decimal(value, 0) + " rows/s";
  if (unit === "MiB/s") return decimal(value, value < 100 ? 1 : 0) + " MiB/s";
  if (unit === "B/row") return decimal(value, 1) + " B";
  if (unit === "CPU-s") return decimal(value, value < 1 ? 4 : value < 100 ? 1 : 0) + " CPU-s";
  if (unit === "CPU-h") return (value < 3600 ? (value / 3600).toFixed(2) : (value / 3600).toFixed(1)) + " CPU h";
  if (unit === "GETs") return (value >= 1e3 ? decimal(value / 1e3, 1) + "k" : decimal(value, 0)) + " GETs";
  return decimal(value, value < 1 ? 3 : 2) + " " + unit;
}

export function times(ratio) {
  if (!finite(ratio)) return "–";
  return (ratio >= 100 ? decimal(ratio, 0) : ratio >= 10 ? ratio.toFixed(1) : ratio.toFixed(2)) + "×";
}
