// What the page says and draws of an engine that fails some or all of a test. Every record here is made up.
//   node --test "tests/*.test.mjs"
import assert from "node:assert/strict";
import { test } from "node:test";
import { all, byId, hasClass, openPage, words } from "./document.mjs";
import { answeredOf, buildTrial, overSame, queryStandings, unrankedOrder } from "../site/assets/model.js";
import { questionDetail, renderBoard, renderIngest, renderMethod, renderOwnFacts, renderQueries, renderStorage } from "../site/assets/comparison.js";

const ids = (count, letter) => Array.from({ length: count }, (_, index) => letter + String(index + 1).padStart(2, "0"));
const mean = (values) => (values.length ? Math.exp(values.reduce((sum, value) => sum + Math.log(value), 0) / values.length) : null);
const familyOf = (index) => ["count", "group_by", "recent"][index % 3];

/** An engine's answers to a set. `ends` says of a question that it failed ("timeout", "wrong_answer", …) or was not asked ("unasked"); every other took `ms`. */
function answers(questions, ms, ends = {}) {
  const operations = questions.map(({ id, description }, index) => {
    const end = id in ends ? ends[id] : ends.every;
    if (end === "unasked") return { id, name: description, asked: false, reason: "its adapter has no form of " + id };
    if (end) return { id, name: description, asked: true, requests: 13, answers_equal: end === "timeout" ? 12 : 0, failed: end };
    return { id, name: description, asked: true, requests: 18, answers_equal: 18, cold_ms: ms * (index + 1), warm_ms: ms, cold_gets: 10, cold_bytes: 1e6, warm_gets: 1, warm_bytes: 1e3 };
  });
  const held = operations.filter((operation) => operation.cold_ms);
  const over = (list) => ({ questions: list.length, cold_ms: mean(list.map((o) => o.cold_ms)), warm_ms: mean(list.map((o) => o.warm_ms)) });
  return {
    operations,
    latency: over(held),
    families: Object.fromEntries(["count", "group_by", "recent"].map((family) => [family, { of: questions.filter((q) => q.family === family).length, ...over(held.filter((o) => questions.find((q) => q.id === o.id).family === family)) }])),
    object_reads: held.length ? { cold_gets: 10 * held.length, cold_bytes: 1e6 * held.length, warm_gets: held.length, warm_bytes: 1e3 * held.length, counted: "its own counters" } : null,
    failed: operations.filter((o) => o.failed),
    not_asked: operations.filter((o) => !o.asked),
    checked: { requests: 18 * held.length, equal: 18 * held.length },
    warm_gets_none: false,
    warm_from_local_disk: false,
    protocol: "Asked by the rule.",
    rounds: 3,
  };
}
function run(name, seconds, answered) {
  return {
    id: name.toLowerCase(), label: name, engine: name + " 1.0", version: "1.0", collected: "2026-01-02", machine: "one test.large", region: null, adapter: null, setup: {}, notes: [],
    load: { seconds, rows_per_s: 1e9 / seconds, settled_seconds: seconds, quiet_seconds: 0, until: "every row could be searched", input: { what: "the rows", files: 1, bytes: 1e9, mib_per_s: 1 }, phases: null },
    stored: { bytes: 1e9 * seconds, bytes_per_row: seconds, units: { kind: "files", count: 1 }, physical_bytes: null, objects: null, after_queries: { bytes: null, objects: null } },
    ...answered,
  };
}
/** An engine whose load did not complete, as a test's file holds it, and as its second set does. */
const never = (questions) => ({
  operations: questions.map(({ id, description }) => ({ id, name: description, asked: false, reason: "no table: the load did not complete" })),
  not_asked: questions.map(({ id, description }) => ({ id, name: description, reason: "no table: the load did not complete" })),
  latency: null, families: null, object_reads: null, checked: null, failed: [],
});
const unloaded = (name) => ({
  id: name.toLowerCase(), label: name, engine: name + " 1.0", version: "1.0", collected: "2026-01-02", machine: "one test.large", region: null, adapter: null, setup: {}, notes: [], stored: null,
  load: {
    completed: false,
    attempts: [
      { attempt: 1, memory_limit: "48GB", memory_limit_is: "the published setting", seconds: 4093, into: "sort", corpus_share_read: 0.66, temporary_file_bytes: 3675848118272, ended_by: "the kernel", ended_in_its_own_words: "Killed process 1" },
      { attempt: 2, ended_by: "its own error", ended_in_its_own_words: "Out of room" },
    ],
    temporary_directory: "a disk added for the load",
    input: { what: "the rows", files: 1, bytes: 1e9 },
  },
  ...never(sixteen),
});
const questionsOf = (count, letter, own = () => ({})) =>
  ids(count, letter).map((id, index) => ({
    id, name: null, family: familyOf(index), description: "question " + id, sql: "SELECT 1 WHERE " + id, siglake_sql: "SELECT 1",
    siglake: { cold_ms: 10 * (index + 1), warm_ms: 5, cached_ms: 1, answer: "matches", cold_gets: 2, cold_bytes: 2e5, warm_gets: 0, warm_bytes: 0, ...own(id) },
  }));
function release(questions) {
  return {
    name: "Siglake 1.0", label: "Siglake 1.0", stage: null, release: "1.0", measured: "2 January, release 1.0", turns: 3, asks: 3,
    machine: { instance: "test.large", region: "nowhere-1", description: "made up", architecture: "arm64" },
    load: { seconds: 100, rows_per_s: 1e7, mib_per_s: 10, until: "no merge of rows just written was under way", at_rest: { seconds: 125, rows_per_s: 8e6 }, left: { old_merges_at_work: 2, rows_at_work: 9000, rows_due: 13000 }, after: { merges: 5, old_merges: 7, folds: 3, fold_rows: 11000 }, acknowledged_rows_per_s: 1e7, acknowledged_mib_per_s: 10, engine_cpu_seconds: 1 },
    stored: { bytes: 1e9, bytes_per_row: 1, data_bytes_per_row: 0.9, index_bytes_per_row: 0.1, files: 2 },
    ...releaseAnswers(questions),
  };
}
function releaseAnswers(questions) {
  const over = (key) => mean(questions.map((q) => q.siglake[key]));
  return {
    latency: { questions: questions.length, cold_ms: over("cold_ms"), warm_ms: over("warm_ms"), cached_ms: over("cached_ms") },
    checked: { matching: questions.filter((q) => q.siglake.answer === "matches").length, questions: questions.length, counted_rows: 1e9 },
    object_reads: { cold_gets: 2 * questions.length, cold_bytes: 2e5 * questions.length, warm_gets: 0, warm_bytes: 0, counted: "the medians" },
  };
}

const sixteen = questionsOf(16, "H");
const forty = questionsOf(41, "G");
/** The file of a hard test with the given engines' answers to its operations and, by name, to its second set. */
function fileOf(engines, { questions = sixteen, second = null, rows = 1e10, uncounted = false } = {}) {
  const file = { id: "hard-10b", label: "Hard corpus", unit: "operation", rows, input_bytes_per_row: 800, published_field: false, siglake: release(questions), engines, questions };
  if (uncounted) file.siglake.object_reads = null;
  if (second)
    file.sets = [
      { id: "operations", unit: "operation", count: questions.length, default: true },
      { id: "shaped", unit: "query", count: forty.length, families: {}, reference: null, siglake: releaseAnswers(forty), questions: forty, engines: Object.entries(second).map(([id, answered]) => ({ id, ...answered })) },
    ];
  return file;
}
const trial = (engines, { set = null, ...how } = {}) => buildTrial({ meta: {}, data: fileOf(engines, how), field: null, set });
const view = (built, changes = {}) => ({ trial: built, entrants: built.entrants, tab: "query", attempt: "cold", s3Unit: "bytes", redraw() {}, ...changes });
const lanes = (id) => byId(id).nodes.map(words);
const named = (built, name) => built.entrants.find((entrant) => entrant.name === name);
const order = (built, attempt = "cold") => {
  const { rows, without } = queryStandings(built, built.entrants, attempt);
  return [rows.map((row) => row.entrant.name), without.map((entrant) => entrant.name)];
};
const exceptFirst = (count, end) => Object.fromEntries(ids(16, "H").slice(count).map((id) => [id, end]));

// Alpha answers all. Beta skips the two slowest by failing them and is faster on the rest than anyone. Gamma cannot
// be asked one. Delta answers two. Epsilon answers none.
const mixed = () =>
  trial([
    run("Epsilon", 500, answers(sixteen, 1, { every: "timeout", H16: "unasked" })),
    run("Delta", 400, answers(sixteen, 1, { ...exceptFirst(2, "timeout"), H05: "wrong_answer" })),
    run("Alpha", 200, answers(sixteen, 40)),
    run("Beta", 50, answers(sixteen, 1, { H15: "timeout", H16: "error" })),
    run("Gamma", 300, answers(sixteen, 30, { H16: "unasked", H15: "unasked" })),
  ]);

test("an engine that failed a question is never ranked, however fast it is on the others", () => {
  const built = mixed();
  assert.deepEqual(order(built), [["Siglake 1.0", "Alpha"], ["Gamma", "Beta", "Delta", "Epsilon"]]);
  assert.deepEqual(order(built, "warm"), [["Siglake 1.0", "Alpha"], ["Gamma", "Beta", "Delta", "Epsilon"]]);
  const beta = named(built, "Beta");
  assert.equal(beta.whole.cold_ms, null);
  assert.ok(beta.part.cold_ms < named(built, "Siglake 1.0").whole.cold_ms);
  assert.equal(beta.part.questions, 14);
});

test("failed and not asked are counted apart", () => {
  const built = mixed();
  const counts = Object.fromEntries(built.entrants.map((entrant) => [entrant.name, [entrant.whole.qualified, entrant.whole.failed, entrant.whole.not_asked]]));
  assert.deepEqual(counts, { "Siglake 1.0": [16, 0, 0], Epsilon: [0, 15, 1], Delta: [2, 14, 0], Alpha: [16, 0, 0], Beta: [14, 2, 0], Gamma: [14, 0, 2] });
});

test("the second figure is of the same questions", () => {
  const built = mixed();
  const same = overSame(built, named(built, "Delta"), named(built, "Siglake 1.0"), "cold");
  assert.equal(same.questions, 2);
  assert.ok(Math.abs(same.value - Math.sqrt(10 * 20)) < 1e-9);
  assert.ok(Math.abs(same.ratio - 0.1) < 1e-9);
  assert.equal(overSame(built, named(built, "Epsilon"), named(built, "Siglake 1.0"), "cold"), null);
});

test("the leaderboard flags each such engine in words, with its figure, how many it is over and what it failed", () => {
  renderBoard(view(mixed()));
  assert.equal(byId("race-ranks").nodes.length, 2);
  assert.equal(
    byId("race-rule").textContent,
    "Engines that answered all 16 operations are ranked by their mean over the 16; below them, without a rank, come those that did not, most answered first and then fewest failed.",
  );
  const [gamma, beta, delta, epsilon] = lanes("race-rest");
  assert.match(gamma, /not asked 2 of 16 answered 14 .*over 14 of 16.*Not asked: H15 question H15 Not asked: H16 question H16/);
  assert.doesNotMatch(gamma, /failed/i);
  assert.match(beta, /failed 2 of 16 answered 14 .* ms over 14 of 16 Over the same 14, Siglake 1\.0's mean is .* and Beta's is 0\.10× that\./);
  assert.match(beta, /Failed, deadline: H15 question H15 \(12 of its 13 requests answered right\) Failed, error: H16 question H16/);
  assert.match(delta, /failed 14 of 16 answered 2 .*over 2 of 16.*Show which: 14 failed Failed, deadline \(13\): H03 .*Failed, wrong answer: H05/);
  assert.match(epsilon, /failed 15 of 16 answered none, not asked 1 no figure Show which: 15 failed, 1 not asked/);
  for (const lane of byId("race-rest").nodes) {
    assert.equal(all(lane, hasClass("rank"))[0].getAttribute("aria-label"), "Not ranked");
    assert.equal(all(lane, hasClass("bar")).length, 0);
  }
});

test("a long list of failures is one step away, and stays open when the page is drawn again", () => {
  const built = mixed();
  const boxes = () => all(byId("race-rest"), (node) => node.tagName === "DETAILS");
  renderBoard(view(built));
  assert.deepEqual(boxes().map((box) => box.open), [false, false]);
  boxes()[0].open = true;
  boxes()[0].listeners.toggle();
  renderBoard(view(built, { attempt: "warm" }));
  assert.deepEqual(boxes().map((box) => box.open), [true, false]);
  boxes()[0].open = false;
  boxes()[0].listeners.toggle();
});

test("the sums of S3 traffic follow the same rule", () => {
  renderBoard(view(mixed(), { tab: "s3" }));
  assert.deepEqual(lanes("race-ranks").map((text) => text.match(/Siglake 1\.0|Alpha/)[0]), ["Siglake 1.0", "Alpha"]);
  const [gamma, beta, delta, epsilon] = lanes("race-rest");
  assert.match(gamma, /14 MB over 14 of 16 In 140 GETs\. Over the same 14, Siglake 1\.0 asked for 2\.8 MB in 28 GETs\./);
  assert.match(beta, /failed 2 of 16/);
  assert.match(delta, /2 MB over 2 of 16/);
  assert.match(epsilon, /Epsilon .*answered none, not asked 1 no figure/);
  assert.match(byId("race-rule").textContent, /ranked by their sum over the 16/);
});

test("loading and storage are ranked for every engine, whatever it failed", () => {
  renderBoard(view(mixed(), { tab: "ingest" }));
  assert.deepEqual(byId("race-ranks").nodes.map((lane) => lane.dataset.engine), ["beta", "siglake-next", "alpha", "gamma", "delta", "epsilon"]);
  assert.equal(byId("race-rule").hidden, true);
  assert.equal(byId("race-rest").hidden, true);
  renderIngest(view(mixed()));
});

test("a question that ended the engine is told apart from a late one, and the record's words stand with it", () => {
  const killed = answers(sixteen, 1, { H06: "ended_engine", H13: "timeout" });
  const say = (id, reason) => Object.assign(killed.operations.find((operation) => operation.id === id), { ended_engine: 3, reason });
  say("H06", "each cold request took the engine past its memory limit.");
  say("H13", "late in two rounds; in the third it ended the engine");
  const built = trial([run("Beta", 50, killed)]);
  renderBoard(view(built));
  assert.match(lanes("race-rest")[0], /Failed, ended the engine: H06 .*Failed, deadline: H13/);
  renderQueries(view(built));
  const rows = byId("group-results").nodes[0].nodes.slice(1);
  assert.equal(words(rows[5].nodes[2]), "failed ended the engine");
  assert.match(rows[5].nodes[2].title, /^Failed: a request of it ended the engine's own process, and .* reference answer\. Each cold request took the engine past its memory limit$/);
  assert.match(rows[12].nodes[2].title, /^Failed: a request was not answered within a deadline.*\. Late in two rounds; in the third it ended the engine$/);
});

test("no cell of the table is a blank or a dash where a question was failed or not asked", () => {
  const built = mixed();
  renderQueries(view(built));
  const [summary, ...rows] = byId("group-results").nodes[0].nodes;
  const cells = (row) => row.nodes.slice(1).map(words);
  assert.deepEqual(cells(summary).map((text) => text.replace(/[\d.,]+ m?s\b/, "T")), [
    "1.00× #1 T", "failed 15 of 16 not asked 1 none answered", "failed 14 of 16 T over 2", "4.00× #2 T", "failed 2 of 16 T over 14", "not asked 2 of 16 T over 14",
  ]);
  assert.equal(rows.length, 16);
  for (const row of rows) for (const cell of row.nodes.slice(1)) assert.match(words(cell), /^(\d|failed (deadline|wrong answer|error)$|not asked$)/);
  assert.equal(cells(rows[4])[2], "failed wrong answer");
  assert.equal(cells(rows[15])[1], "not asked");
  assert.match(rows[14].nodes[5].title, /^Failed: a request was not answered within a deadline.* 12 of its 13 requests gave the reference answer$/);
  assert.match(rows[15].nodes[6].title, /^Not asked: its adapter has no form of H16$/);
  const notes = words(byId("group-note"));
  assert.match(notes, /Epsilon failed 15 of the 16 operations, was not asked 1 and answered none\./);
  assert.match(notes, /Not asked: H16 question H16 \. Why: its adapter has no form of H16\./);
  assert.match(notes, /An operation is failed when any one of its requests is\./);
});

test("a question's detail says who failed it and how", () => {
  const built = mixed();
  const text = words(questionDetail(built, built.entrants, built.questions[15]));
  assert.match(text, /Beta Lake Trials run failed: error/);
  assert.match(text, /Gamma Lake Trials run not asked/);
  assert.match(text, /Beta failed this operation: a request ended in an error/);
  assert.match(text, /Gamma was not asked this operation: its adapter has no form of H16\./);
});

test("the method names the rule, both states and every question", () => {
  const built = mixed();
  const target = document.createElement("dl");
  renderMethod(view(built), target);
  const text = words(target);
  assert.match(text, /Failed and not asked Failed: an operation an engine was asked, of which at least one request passed the deadline/);
  assert.match(text, /Delta failed 14 of the 16 operations and answered 2\. Failed, deadline: H03 .*Over the 2 it answered, its means are/);
  assert.match(text, /Epsilon answered none of these operations, so it has no reads to sum\./);
  assert.doesNotMatch(text, /0 of 0|undefined|NaN|null/);
  renderOwnFacts(view(built));
  const facts = words(byId("own-facts"));
  assert.match(facts, /Against Epsilon Lake Trials run: no operation that both answered\. It failed 15 of the 16 operations, was not asked 1 and answered none\./);
  assert.match(facts, /Against Delta Lake Trials run: cold, faster on 0 of 2 both answered/);
});

test("where every other engine failed something, the one that answered all is first and the rest follow", () => {
  const built = trial([run("Delta", 400, answers(sixteen, 1, exceptFirst(1, "timeout"))), run("Epsilon", 500, answers(sixteen, 1, { every: "timeout" }))]);
  renderBoard(view(built));
  assert.match(lanes("race-ranks")[0], /^1 Siglake 1\.0 .*1\.00×/);
  assert.equal(byId("race-rest").nodes.length, 2);
  // With that engine hidden nobody has a rank, and the page says so.
  renderBoard(view(built, { entrants: built.entrants.slice(1) }));
  assert.equal(byId("race-ranks").hidden, true);
  assert.match(byId("race-rule").textContent, /^No engine shown has a figure over all 16 operations\. /);
  assert.doesNotMatch(lanes("race-rest")[0], /Over the same/);
  renderQueries(view(built, { entrants: built.entrants.slice(1) }));
});

test("a set an engine was never asked is neither a failure nor a gap", () => {
  const second = { alpha: answers(forty, 20), beta: answers(forty, 1, { every: "timeout", G01: null, G02: "wrong_answer" }) };
  const engines = [run("Alpha", 200, answers(sixteen, 40)), run("Beta", 50, answers(sixteen, 2)), run("Gamma", 300, answers(sixteen, 30, { H16: "timeout" }))];
  const built = trial(engines, { second, set: "shaped" });
  const gamma = named(built, "Gamma");
  assert.equal(gamma.pending, true);
  assert.equal(gamma.part, null);
  assert.deepEqual([gamma.failures, gamma.unasked, gamma.whole.failed], [[], [], null]);
  assert.deepEqual(order(built), [["Siglake 1.0", "Alpha"], ["Beta", "Gamma"]]);
  renderBoard(view(built));
  assert.match(lanes("race-rest")[1], /Gamma Lake Trials run .*not yet run on these queries/);
  // Families: one Beta has a figure in and two it has none in.
  renderQueries(view(built));
  const rows = byId("group-results").nodes[0].nodes.map(words);
  assert.match(rows[0], /failed 40 of 41 .* over 1$/);
  assert.match(rows[1], /counts .*failed 13 of 14 .* over 1$/);
  assert.match(rows[2], /group-bys .*failed 14 of 14 none answered$/);
  // The same engines on the first set: nothing is joined.
  const first = trial(engines, { second });
  assert.deepEqual(order(first), [["Beta", "Siglake 1.0", "Alpha"], ["Gamma"]]);
});

test("an engine that failed nothing in a family is compared there, whatever it failed elsewhere", () => {
  const recent = Object.fromEntries(forty.filter((q) => q.family === "recent").map((q) => [q.id, "timeout"]));
  const built = trial([run("Alpha", 200, answers(sixteen, 40))], { second: { alpha: answers(forty, 20, recent) }, set: "shaped" });
  renderQueries(view(built));
  const rows = byId("group-results").nodes[0].nodes.map(words);
  assert.match(rows[1], /counts .*2\.00×/);
  assert.match(rows[3], /time-window fetches .*failed 13 of 13 none answered/);
});

test("the release is held to the same rule: a wrong answer of its own is a failure", () => {
  const questions = questionsOf(16, "H", (id) => (id === "H16" ? { answer: "differs" } : {}));
  const built = trial([run("Alpha", 200, answers(questions, 40))], { questions });
  const own = named(built, "Siglake 1.0");
  assert.equal(own.whole.cold_ms, null);
  assert.equal(own.part.questions, 15);
  assert.ok(Math.abs(own.part.cold_ms - mean(questions.slice(0, 15).map((q) => q.siglake.cold_ms))) < 1e-9);
  assert.deepEqual(order(built), [["Alpha"], ["Siglake 1.0"]]);
  renderBoard(view(built));
  assert.match(lanes("race-rest")[0], /failed 1 of 16 answered 15 .*Failed, wrong answer: H16/);
  renderQueries(view(built));
  renderOwnFacts(view(built));
  assert.match(words(byId("own-facts")), /over the 15 of the 16 operations it answered/);
});

test("engines that answered as many are ordered by fewest failed, then by name, under those that answered all without the measure", () => {
  const like = (name, questions, failed, more = {}) => ({ name, pending: false, part: { questions, cold_gets: 1 }, failures: Array(failed).fill({}), ...more });
  const list = [like("C", 3, 2), like("No figures", 0, 0, { part: null }), like("Not run", 0, 0, { part: null, pending: true }), like("B", 3, 1), like("A", 3, 2), like("D", 9, 7)];
  assert.deepEqual(unrankedOrder(list).map((entrant) => entrant.name), ["No figures", "D", "B", "A", "C", "Not run"]);
});

test("an engine that answered all and has no count of its reads stands above every one that failed", () => {
  const questions = questionsOf(16, "H", () => ({ cold_gets: null, cold_bytes: null }));
  const engines = [run("Beta", 50, answers(questions, 1, { H15: "timeout" })), { ...run("Zeta", 60, answers(questions, 1, { H15: "timeout", H16: "timeout" })), object_reads: null }];
  const file = trial(engines, { questions, uncounted: true });
  renderBoard(view(file, { tab: "s3" }));
  assert.deepEqual(byId("race-ranks").nodes.map((lane) => lane.dataset.engine), ["siglake-next"]);
  assert.match(lanes("race-ranks")[0], /Siglake 1\.0 .*no object-read counts in its dataset/);
  assert.deepEqual(byId("race-rest").nodes.map((lane) => lane.dataset.engine), ["beta", "zeta"]);
  assert.match(lanes("race-rest")[1], /failed 2 of 16 answered 14 no object-read counts in its record/);
  assert.match(byId("race-rule").textContent, /^No engine shown has a figure over all 16 operations\. /);
});

test("a mean over part of a set is the file's own where the file states it", () => {
  const built = mixed();
  const delta = named(built, "Delta");
  assert.deepEqual(answeredOf(built, delta, built.questions, "cold"), { of: 16, answered: 2, failed: 14, unasked: 0, value: delta.part.cold_ms });
});

// Zeta's load did not complete. Alpha answered all, Beta failed two, Theta has yet to be asked the second set.
const withUnloaded = (set = null) =>
  trial([unloaded("Zeta"), run("Beta", 50, answers(sixteen, 1, { H15: "timeout", H16: "error" })), run("Alpha", 200, answers(sixteen, 40)), run("Theta", 300, answers(sixteen, 50))], {
    set,
    second: { zeta: never(forty), beta: answers(forty, 1, { G01: "timeout" }), alpha: answers(forty, 40) },
  });

test("an engine whose load did not complete is last and unranked in every comparison, in the same words", () => {
  for (const set of [null, "shaped"]) {
    const built = withUnloaded(set);
    assert.equal(order(built)[1].at(-1), "Zeta");
    for (const tab of ["query", "ingest", "storage", "s3"]) {
      renderBoard(view(built, { tab }));
      assert.ok(!lanes("race-ranks").some((lane) => lane.includes("Zeta")), tab);
      const last = lanes("race-rest").at(-1);
      assert.match(last, /Zeta .*load did not complete in 2 attempts: no table, so nothing was asked no figure Show how each attempt ended Attempt 1, with a memory limit of 48GB, the published setting: ended 4,093 s into the sort, with about 66% of the corpus read and 3\.68 TB in temporary files, by the kernel: “Killed process 1”\. Attempt 2: ended by its own error: “Out of room”\./);
      assert.doesNotMatch(last, /failed|not asked|not yet/i);
      assert.equal(all(byId("race-rest").nodes.at(-1), hasClass("rank"))[0].getAttribute("aria-label"), "Not ranked");
      assert.match(byId("race-rule").textContent, /An engine whose load did not complete has no table, was asked nothing and comes last, without a rank\.$/);
    }
  }
});

test("words stand in the place of its latencies, rates and stored size, and the others' places are as without it", () => {
  for (const set of [null, "shaped"]) {
    const built = withUnloaded(set);
    renderQueries(view(built));
    renderIngest(view(built));
    renderStorage(view(built));
    const drawn = Object.fromEntries(["group-results", "group-note", "ingest-results", "ingest-note", "storage-results", "storage-note"].map((id) => [id, words(byId(id))]));
    assert.doesNotMatch(Object.values(drawn).join(" "), /undefined|NaN|null|Infinity/);
    const [summary, ...rows] = byId("group-results").nodes[0].nodes;
    const column = 1 + built.entrants.filter((entrant) => !entrant.pending).findIndex((entrant) => entrant.name === "Zeta");
    assert.equal(words(summary.nodes[column]), "load did not complete nothing asked");
    if (!set) for (const row of rows) assert.equal(words(row.nodes[column]), "no table");
    assert.match(drawn["group-note"], /Zeta was asked none of the \d+ (operations|queries): its load did not complete, in 2 attempts/);
    assert.match(drawn["ingest-results"], /Zeta .*load did not complete in 2 attempts: no rate and no load time/);
    assert.match(drawn["storage-results"], /Zeta .*load did not complete in 2 attempts: no table, so no stored size/);
    assert.match(drawn["ingest-note"], /Zeta 's load did not complete, in 2 attempts\. It was given the rows: 1 file, 1 GB\. Its temporary files were on a disk added for the load\. .*“Killed process 1”.*“Out of room”/);
  }
  const without = trial([run("Alpha", 200, answers(sixteen, 40)), run("Theta", 300, answers(sixteen, 50))]);
  assert.deepEqual(order(withUnloaded())[0], order(without)[0]);
});

test("the method and a question's detail say that the load is what failed", () => {
  for (const [set, id] of [[null, "H02"], ["shaped", "G02"]]) {
    const built = withUnloaded(set);
    const target = document.createElement("dl");
    renderMethod(view(built), target);
    renderOwnFacts(view(built));
    const method = words(target);
    assert.match(method, /Load did not complete .*It failed no (operation|query): it was asked none\. Zeta, 2 attempts\. Its temporary files were on a disk added for the load\. Attempt 1, .*“Killed process 1”\. Attempt 2: .*“Out of room”/);
    assert.match(words(byId("own-facts")), /Against Zeta Lake Trials run: its load did not complete, so nothing was asked of it\./);
    const box = questionDetail(built, built.entrants, built.questions.find((q) => q.id === id));
    assert.match(words(box), /Zeta .*not asked: its load did not complete/);
    assert.doesNotMatch(method + words(box) + words(byId("own-facts")), /undefined|NaN|null|Zeta (failed|has not)/);
  }
});

test("where no other engine has a table, the release is first of one and nothing breaks", () => {
  const built = trial([unloaded("Zeta")]);
  assert.deepEqual(order(built), [["Siglake 1.0"], ["Zeta"]]);
  const target = document.createElement("dl");
  for (const draw of [renderBoard, renderQueries, renderIngest, renderStorage, renderOwnFacts, (seen) => renderMethod(seen, target)]) draw(view(built));
  const drawn = ["race-ranks", "race-rest", "group-results", "group-note", "ingest-results", "ingest-note", "storage-results", "own-facts"].map((id) => words(byId(id)));
  assert.doesNotMatch([...drawn, words(target)].join(" "), /undefined|NaN|null|for \.|: \./);
});

// ------------------------------------------------------------- records with a mark

// The marks of a test's file, as the importer writes them. Every word here is made up.
const attempt = (file) => ({ file, rows: 1e10, collected: "2026-01-01", machine: "one test.large", attempts: [{ attempt: 1, ended_by: "its own error", ended_in_its_own_words: "Out of room" }] });
const markOf = (kind, line, load_ranked, more) => ({ kind, line, load_ranked, differs: ["What " + kind + " is of."], why: "Why it was.", reading: "How to read it.", text: line + ". What " + kind + " is of. How to read it.", ...more });
const settingsMark = markOf("settings_changed", "two settings differ from its first configuration", true, { means: "What they do.", earlier_attempt: attempt("attempt-10b-lambda-first.json") });
const waitMark = markOf("adapter_wait_not_kept", "its load took longer than its adapter waits", true, { means: "What the wait is." });
const machineMark = markOf("load_machine_changed", "its table was made on a larger machine", false, { load_machine: "one big.large with 256 GiB of memory", earlier_attempt: attempt("attempt-10b-delta-first.json") });
const marked = (engine, ...marks) => ({ ...engine, marks });
// Delta's table was made on a larger machine, faster and smaller than any, and it answered five. Lambda's settings and
// Omicron's wait differ, and both answered all. Alpha has no mark and Zeta no table.
const five = exceptFirst(5, "timeout");
const markedFile = (set = {}) =>
  fileOf(
    [
      marked(run("Delta", 10, answers(sixteen, 1, five)), machineMark), marked(run("Lambda", 50, answers(sixteen, 30)), settingsMark),
      marked(run("Omicron", 400, answers(sixteen, 50)), waitMark), run("Alpha", 200, answers(sixteen, 40)), unloaded("Zeta"),
    ],
    { second: { delta: answers(forty, 1, { G01: "timeout" }), lambda: answers(forty, 30), alpha: answers(forty, 40), zeta: never(forty), ...set } },
  );
const markedTrial = (set = null) => buildTrial({ meta: {}, data: markedFile(), field: null, set });
const underTable = ["* Delta: its table was made on a larger machine; see Methodology .", "* Lambda: two settings differ from its first configuration; see Methodology .", "* Omicron: its load took longer than its adapter waits; see Methodology ."];
const drawnMarks = (id) => byId(id).nodes.map(words);

test("a marked record is its engine's one entry, with an asterisk wherever the engine is named", () => {
  const built = markedTrial();
  assert.deepEqual(built.entrants.map((entrant) => entrant.name), ["Siglake 1.0", "Delta*", "Lambda*", "Omicron*", "Alpha", "Zeta"]);
  for (const tab of ["query", "ingest", "storage", "s3"]) {
    renderBoard(view(built, { tab }));
    const names = [...byId("race-ranks").nodes, ...byId("race-rest").nodes].map((lane) => words(all(lane, hasClass("engine-name"))[0]));
    assert.deepEqual([...names].sort(), ["Alpha", "Delta*", "Lambda*", "Omicron*", "Siglake 1.0", "Zeta"], tab);
    assert.deepEqual(drawnMarks("race-marks"), underTable);
  }
  const heads = (id) => all(byId(id), hasClass("engine-name")).map(words);
  renderQueries(view(built));
  assert.deepEqual(heads("group-head"), ["Siglake 1.0", "Delta*", "Lambda*", "Omicron*", "Alpha", "Zeta"]);
  renderIngest(view(built));
  renderStorage(view(built));
  for (const id of ["ingest-results", "storage-results"]) assert.deepEqual([...heads(id)].sort(), ["Alpha", "Delta*", "Lambda*", "Omicron*", "Siglake 1.0", "Zeta"]);
  // Under each table, one line for each mark of the engines in it.
  for (const id of ["group-marks", "ingest-marks", "storage-marks"]) assert.deepEqual(drawnMarks(id), underTable, id);
  assert.equal(all(byId("group-marks"), (node) => node.tagName === "A")[0].href, "#method");
  const detail = questionDetail(built, built.entrants, built.questions[0]);
  assert.deepEqual(all(detail, hasClass("detail-note")).map(words).filter((text) => text.startsWith("*")), underTable);
});

test("a table without a marked record has no asterisk and no line under it", () => {
  const built = markedTrial();
  const plain = built.entrants.filter((entrant) => !entrant.marks.length);
  for (const draw of [renderBoard, renderQueries, renderIngest, renderStorage]) draw(view(built, { entrants: plain }));
  for (const id of ["race-marks", "group-marks", "ingest-marks", "storage-marks"]) assert.deepEqual([byId(id).hidden, drawnMarks(id)], [true, []], id);
  const target = document.createElement("dl");
  renderMethod(view(built, { entrants: plain }), target);
  assert.doesNotMatch(["race-ranks", "race-rest", "group-head", "ingest-results", "storage-results"].map((id) => words(byId(id))).join(" ") + words(target), /\*|Records with a mark/);
  // The second set was not asked of Omicron: it has no column there, and no line.
  renderQueries(view(markedTrial("shaped")));
  assert.deepEqual(drawnMarks("group-marks"), underTable.slice(0, 2));
});

test("the load of a table made on another machine is in no ranking and no ratio, however fast it is", () => {
  const built = markedTrial();
  const delta = built.entrants[1];
  assert.deepEqual(["load_wall", "throughput", "mib_per_s"].map((key) => delta.whole[key]), [null, null, null]);
  renderBoard(view(built, { tab: "ingest" }));
  assert.match(words(byId("race-note")), / vs the fastest ranked \(lower is better\)$/);
  // Every ratio is as it would be without Delta, which would have been first by far.
  const seen = lanes("race-ranks");
  assert.deepEqual(seen.map((text) => text.match(/[\d.]+×/)[0]), ["1.00×", "2.00×", "4.00×", "8.00×"]);
  assert.ok(!seen.some((text) => text.includes("Delta")));
  const [lane] = byId("race-rest").nodes;
  assert.match(words(lane), /^– Delta\* Lake Trials run not ranked its table was made on one big\.large with 256 GiB of memory 100,000,000 rows\/s/);
  assert.doesNotMatch(words(lane), /×/);
  assert.equal(all(lane, hasClass("bar")).length, 0);
  assert.equal(all(lane, hasClass("rank"))[0].getAttribute("aria-label"), "Not ranked");
  assert.match(byId("race-rule").textContent, /^An engine whose table was made on other hardware than the test's has its load shown without a rank, and nothing is compared with it\./);
  renderIngest(view(built));
  const rows = (id) => byId(id).nodes.map(words);
  assert.deepEqual(rows("ingest-results").map((text) => text.match(/^(\S+) ([A-Z][a-z]+)/).slice(1).join(" ")), ["1 Lambda", "2 Siglake", "3 Alpha", "4 Omicron", "– Delta", "– Zeta"]);
  assert.match(rows("ingest-results")[4], /^– Delta\* Lake Trials run 100,000,000 76,294 10 s – not ranked$/);
  assert.match(rows("ingest-results")[1], /2\.00×$/);
  assert.match(words(byId("ingest-note")), /The time shown is not the end of all merging\. Merges of older files were still going on: 2 were at work on 9,000 rows, and merges and folds of 13,000 more rows were due\. The server went on for 25 s more, its own wait for the table to go quiet included, on 7 merges of older files, 3 folds that put 11,000 late rows into their days, and 5 other merges\. The table was at rest 2m 05s after the first request, which is .*\. The engine CPU shown is to that moment\./);
  assert.match(words(byId("ingest-note")), /Delta\*: timed until every row could be searched, 10 s in.* The load ran on one big\.large with 256 GiB of memory, other hardware than the test's, so it is not ranked\./);
  // Delta's time is less than the first's, so what the ratios are to is said to be the fastest of the ranked.
  assert.match(words(byId("ingest-head")), /vs fastest ranked$/);
  // With every other engine hidden there is still no place and no ratio.
  renderBoard(view(built, { tab: "ingest", entrants: [delta] }));
  assert.equal(byId("race-ranks").hidden, true);
  renderIngest(view(built, { entrants: [delta] }));
  assert.doesNotMatch(words(byId("ingest-results")), /×|\b1 Delta/);
});

test("what a table made on another machine stores is ranked as every engine's is, before the release where it is less", () => {
  const file = markedFile();
  Object.assign(file.engines.find((engine) => engine.id === "delta").stored, { bytes: 0.5e9, bytes_per_row: 0.5 });
  const built = buildTrial({ meta: {}, data: file, field: null, set: null });
  renderBoard(view(built, { tab: "storage" }));
  assert.match(words(byId("race-note")), /^stored size vs the smallest \(lower is better\)$/);
  const seen = lanes("race-ranks");
  assert.equal(seen.length, 5);
  assert.match(seen[0], /^1 Delta\* Lake Trials run 1\.00× 500 MB 1 file$/);
  assert.match(seen[1], /^2 Siglake 1\.0 1\.0 2\.00× 1 GB/);
  // Only the engine without a table is under the ranked ones, and no word there or beside them says that a table is not ranked.
  assert.deepEqual(lanes("race-rest").map((text) => text.split(" ")[1]), ["Zeta"]);
  assert.doesNotMatch(byId("race-rule").textContent + seen.join(" "), /other hardware|another machine|not ranked/);
  renderStorage(view(built));
  const rows = byId("storage-results").nodes.map(words);
  assert.match(words(byId("storage-head")), /vs smallest$/);
  assert.equal(rows[0], "1 Delta* Lake Trials run 500 MB 1 file 0.5 1.00×");
  assert.match(rows[1], /^2 Siglake 1\.0 .* 2\.00×$/);
  assert.deepEqual(rows.map((text) => text.split(" ")[0]), ["1", "2", "3", "4", "5", "–"]);
});

test("its questions stand by the rule of every engine: flagged, over what it answered, and under those that answered all", () => {
  const built = markedTrial();
  assert.deepEqual(order(built), [["Siglake 1.0", "Lambda*", "Alpha", "Omicron*"], ["Delta*", "Zeta"]]);
  renderBoard(view(built));
  assert.match(lanes("race-rest")[0], /^– Delta\* Lake Trials run failed 11 of 16 answered 5 .* over 5 of 16 Over the same 5, Siglake 1\.0's mean is .* and Delta\*'s is 0\.10× that\. Show which: 11 failed Failed, deadline \(11\): H06 /);
});

test("a marked record that is ranked is ranked as any other", () => {
  const built = markedTrial();
  const plain = trial([run("Lambda", 50, answers(sixteen, 30)), run("Omicron", 400, answers(sixteen, 50)), run("Alpha", 200, answers(sixteen, 40))]);
  const places = (made, attempt) => queryStandings(made, made.entrants, attempt).rows.map((row) => [row.entrant.id, row.rank, row.ratio]);
  for (const kind of ["cold", "warm"]) assert.deepEqual(places(built, kind), places(plain, kind));
  assert.equal(built.entrants.find((entrant) => entrant.id === "lambda").whole.load_wall, 50);
});

test("the method has a part for the marked records, with what the test's file says of each and the earlier attempt's file", () => {
  for (const set of [null, "shaped"]) {
    const target = document.createElement("dl");
    renderMethod(view(markedTrial(set)), target);
    const part = target.nodes.find((row) => words(row).startsWith("Records with a mark"));
    const text = words(part);
    assert.match(text, /^Records with a mark An engine has one record at a size\. An asterisk beside its name says/);
    assert.match(text, /\* Delta, Hard corpus at 10 billion rows What differed: What load_machine_changed is of\. Why: Why it was\. Reading its figures: How to read it\. The earlier attempt: a load of 10 billion rows on one test\.large, 1 January 2026, which did not complete\. Attempt 1: ended by its own error: “Out of room”\. Its record: attempt-10b-delta-first\.json \./);
    assert.match(text, /\* Lambda, Hard corpus at 10 billion rows What differed: What settings_changed is of\. Why: Why it was\. What it means: What they do\. Reading its figures:/);
    assert.match(text, /\* Omicron, Hard corpus at 10 billion rows What differed: What adapter_wait_not_kept is of\. Why: Why it was\. What it means: What the wait is\. Reading its figures: How to read it\.$/);
    assert.deepEqual(all(part, (node) => node.tagName === "A").map((link) => link.href), ["attempt-10b-delta-first.json", "attempt-10b-lambda-first.json"].map((name) => "https://github.com/siglake/lake-trials/blob/main/trials/records/" + name));
    assert.match(words(target), /Delta\*: its table was made on one big\.large with 256 GiB of memory, and its questions were asked on the machine named above\./);
    assert.doesNotMatch(words(target), /undefined|NaN|null/);
  }
});

const csvRows = (text) => text.trim().split("\r\n").map((line) => [...line.matchAll(/(?:^|,)(?:"((?:[^"]|"")*)"|([^,]*))/g)].map((cell) => (cell[1] ?? cell[2]).replaceAll('""', '"')));
const pageOf = (file, address) => {
  const units = (file.sets ?? []).map(({ id, unit, count }) => ({ id, unit, questions: count }));
  return openPage({ "data/runs.json": { tests: [{ id: file.id, label: file.label, rows: file.rows, unit: file.unit, questions: file.questions.length, data: "data/made-up.json", sets: units }] }, "data/made-up.json": file }, address);
};

test("the page's other tables and its CSV files carry the marks", async () => {
  const { download } = await pageOf(markedFile());
  const heads = (id) => all(byId(id), hasClass("engine-name")).map(words);
  assert.deepEqual(heads("ledger-head"), ["Siglake 1.0", "Delta*", "Lambda*", "Omicron*", "Alpha", "Zeta"]);
  assert.deepEqual(drawnMarks("ledger-marks"), underTable);
  const loading = words(byId("ledger").nodes.find((row) => row.dataset.metric === "load_wall"));
  assert.equal(loading, "Load time 1m 40s 10 s not ranked 50 s 6m 40s 3m 20s not loaded");
  const queries = csvRows(await download("method-csv"));
  assert.deepEqual(queries[0].slice(-3), ["delta_lake_trials_mark", "lambda_lake_trials_mark", "omicron_lake_trials_mark"]);
  assert.equal(queries.length, 17);
  for (const line of queries.slice(1)) assert.deepEqual(line.slice(-3), [machineMark.text, settingsMark.text, waitMark.text]);
  const measures = csvRows(await download("whole-csv"));
  const row = (name) => measures.find((line) => line[0] === name)?.slice(3);
  assert.equal(measures.at(-1)[0], "mark");
  assert.deepEqual(row("mark"), ["", machineMark.text, settingsMark.text, waitMark.text, "", ""]);
  // A reader who ranks the row of load times has no figure there of a load the test does not rank.
  assert.deepEqual([row("load_wall"), row("load_wall_not_ranked")], [["100", "", "50", "400", "200", ""], ["", "10", "", "", "", ""]]);
  // What it stored is ranked, and stands in the row of the others'.
  assert.equal(row("live_bytes")[1], "10000000000");
  assert.deepEqual(measures.map((line) => line[0]).filter((name) => name.endsWith("_not_ranked")).sort(), ["load_wall_not_ranked", "mib_per_s_not_ranked", "throughput_not_ranked"]);
});

test("an engine whose own count is not the rows it was sent has that count in the table of figures, and the others the test's rows", async () => {
  const short = markOf("count_not_equal", "it failed the check of its row count, 3 short of the 1,000 it was sent", true, { stated: { rows_sent: 1000, rows_counted: 997 } });
  const file = fileOf([marked(run("Alpha", 10, answers(sixteen, 1)), short), run("Beta", 50, answers(sixteen, 30))]);
  await pageOf(file);
  const counted = words(byId("ledger").nodes.find((row) => row.dataset.metric === "rows")).split(" ");
  assert.deepEqual(counted.slice(-2), ["997", file.rows.toLocaleString("en-US")]);
});

test("the explorer names a marked engine with its asterisk and says the mark under its table", async () => {
  await pageOf(markedFile(), "?set=shaped#queries");
  assert.deepEqual(all(byId("query-head"), hasClass("engine-name")).map(words), ["Siglake 1.0", "Delta*", "Lambda*", "Alpha", "Zeta"]);
  assert.deepEqual(drawnMarks("explorer-marks"), underTable.slice(0, 2));
});

test("the CSV files of a test without a marked record say nothing of marks", async () => {
  const { download } = await pageOf(fileOf([run("Alpha", 200, answers(sixteen, 40))]));
  assert.doesNotMatch((await download("method-csv")) + (await download("whole-csv")), /mark|not_ranked/);
  assert.deepEqual(drawnMarks("ledger-marks"), []);
});

/** The Hippodrome test beside a made-up published field, with one engine Lake Trials ran itself or none. */
function besideTheField(ours, more = {}, own = () => {}) {
  const queries = questionsOf(6, "Q");
  const engine = (label, ms, more = {}) => ({
    label, version: "1.0", measurement_date: "2026-01-02", load_wall: 100 * ms, load_until: "its last merge had ended", throughput: 1e9 / (100 * ms), engine_cpu: 10, rows: 1e9, live_bytes: 1e9 * ms, live_files: 2, layout_units: { kind: "splits", count: 2 },
    cold_ms: ms, hot_ms: ms / 2, cold_gets: 60, cold_bytes: 6e6, hot_gets: 6, hot_bytes: 6e5, rounds: 3, attempts: 54, ingest_cost: 1, node_cost: 1, live_cost: 1, search_cost: 1, hot_cost: 1, storage_telemetry: "Counted.",
    queries: Object.fromEntries(queries.map((q) => [q.id, { cold_ms: ms, hot_ms: ms / 2, cold_gets: 10, cold_bytes: 1e6, hot_gets: 1, hot_bytes: 1e5 }])), ...more,
  });
  const field = {
    cohort: { rows: 1e9, publisher: "A Publisher", data_revision: "abc", dataset: "logs", uncompressed_bytes: 1e12, hardware: "test.large", region: "nowhere-2", storage: "S3" },
    cost_model: { node_hour: 1, vcpus: 4, decimal_gb_month: 0.02, thousand_gets: 0.0004 },
    engines: { quickwit: engine("Datadog BYOC", 60), clickhouse: engine("ClickHouse", 90) },
  };
  const run = { ...engine("Quickwit", 70), id: "quickwit-oss", engine: "Quickwit 9.9", version: "9.9", machine: "test.large", region: "nowhere-3", rule: "a rule of the publisher's", checked: { queries: 6, answers: 18, equal: 18, reference: "a third program" }, notes: ["A note of the run."], ...more };
  const file = { ...fileOf([], { questions: queries, rows: 1e9 }), id: "hippodrome-1b", label: "Hippodrome", unit: "query", published_field: true, ...(ours ? { field_runs: [run] } : {}) };
  file.siglake.cost = { ingest_cost: 1, node_cost: 1, live_cost: 1, search_cost: 1, warm_cost: 1 };
  own(file.siglake);
  return openPage({ "data/runs.json": { tests: [{ id: file.id, label: file.label, rows: file.rows, unit: file.unit, questions: 6, data: "data/made-up.json" }] }, "data/made-up.json": file, "data/published-field.json": field });
}

test("a run of ours beside the published field is scored with it and said to be ours wherever it stands", async () => {
  const { download } = await besideTheField(true);
  const board = lanes("race-ranks").join(" | ");
  assert.match(board, /Quickwit Lake Trials run/);
  assert.match(board, /Datadog BYOC published/);
  assert.equal(words(byId("overview-note")), "Hippodrome 1B · Siglake 1.0 1.0 · published Datadog BYOC and ClickHouse · Lake Trials run of Quickwit");
  const method = words(byId("method-list-full"));
  assert.match(method, /Published engines: one test\.large each, in nowhere-2, S3\. Quickwit, a Lake Trials run: one test\.large in nowhere-3, its index in S3 in the same region\./);
  assert.match(method, /Quickwit, a Lake Trials run and not a figure of the publisher's: Quickwit 9\.9 from its public image, asked on 2 January 2026: a rule of the publisher's\. Three rounds, reduced by the published statistic\. A note of the run\./);
  assert.match(method, /Published engines: this site did not check their answers\. Quickwit, a Lake Trials run: 18 of 18 answers compared are the reference's, one try of each query a round\. The reference: a third program\./);
  assert.match(method, /Lake Trials run · 9\.9 · median of 3 rounds/);
  assert.match(words(byId("ingest-note")), /Quickwit, a Lake Trials run: loaded by SearchBench's Quickwit adapter/);
  assert.doesNotMatch(method, /undefined|NaN|null/);
  const head = csvRows(await download("method-csv"))[0];
  assert.ok(head.includes("quickwit_oss_lake_trials_cold_ms") && head.includes("datadog_byoc_published_cold_ms"), head.join());
});

test("a query our run answered wrong is named, has no figure, and leaves the run without a mean over them all", async () => {
  const wrong = { failed: "wrong_answer", compared: 3, compared_equal: 1 };
  const figures = { cold_ms: 71, hot_ms: 36, cold_cpu_seconds: 1, cold_gets: 50, cold_bytes: 5e6, hot_cpu_seconds: 1, hot_gets: 5, hot_bytes: 5e5 };
  const queries = Object.fromEntries(questionsOf(6, "Q").map((q) => [q.id, { cold_ms: 70, hot_ms: 35, cold_gets: 10, cold_bytes: 1e6, hot_gets: 1, hot_bytes: 1e5 }]));
  const third = Object.keys(queries)[2];
  const { download } = await besideTheField(true, {
    ...Object.fromEntries(Object.keys(figures).map((key) => [key, null])), search_cost: null, hot_cost: null, part: { questions: 5, ...figures },
    failed: [{ id: third, name: "the third", ...wrong }], queries: { ...queries, [third]: wrong },
    checked: { queries: 6, right: 5, answers: 18, equal: 16, reference: "a third program" }, marks: [settingsMark],
  });
  const board = lanes("race-ranks").join(" | ");
  assert.doesNotMatch(board, /Quickwit/);
  assert.match(words(byId("race-marks")), /\* Quickwit: two settings differ/);
  const page = words(byId("ledger-head")) + " " + words(byId("ledger-body") ?? byId("ledger-head"));
  assert.match(page, /Quickwit\* our run failed 1 of 6/);
  const method = words(byId("method-list-full"));
  assert.match(method, /16 of 18 answers compared are the reference's/);
  assert.match(method, /1 of its 3 compared answers/);
  assert.match(words(byId("cost-note")), /Quickwit\* is not drawn: a search is priced on the mean over every question, and it failed some\./);
  assert.match(words(byId("cost-results")), /failed 1, so no mean over every query/);
  const [head, ...rows] = csvRows(await download("method-csv"));
  const cell = (id, column) => rows.find((row) => row.includes(id))[head.indexOf("quickwit_oss_lake_trials_" + column)];
  assert.equal(cell(third, "cold_ms"), "");
  assert.notEqual(cell(Object.keys(queries)[0], "cold_ms"), "");
  assert.doesNotMatch(method + page + words(byId("ingest-note")), /undefined|NaN|null/);
});

test("folds are said to have been due only of a release whose server then made some", () => {
  const said = (after) => {
    const file = fileOf([run("Alpha", 200, answers(sixteen, 40))]);
    Object.assign(file.siglake.load.after, after);
    renderIngest(view(buildTrial({ meta: {}, data: file, field: null, set: null })));
    return words(byId("ingest-note")).match(/were at work on 9,000 rows, and (.*?) more rows were due\..* on 7 merges of older files(.*?) and 5 other merges\./).slice(1);
  };
  assert.deepEqual(said({}), ["merges and folds of 13,000", ", 3 folds that put 11,000 late rows into their days,"]);
  assert.deepEqual(said({ folds: 0, fold_rows: 0 }), ["merges of 13,000", ""]);
});

test("the release's table at rest says whether anything was left to merge after the rows just written", async () => {
  const said = [];
  for (const merged of [80, 100.0003]) {
    await besideTheField(false, {}, (own) => Object.assign(own, { load: { seconds: 100, rows_per_s: 1e7, mib_per_s: 10, until: "its table was at rest, after its last merge", merges_due: { seconds: merged, rows_per_s: 1e9 / merged }, acknowledged_rows_per_s: 1.1e7, acknowledged_mib_per_s: 11, engine_cpu_seconds: 9 } }));
    said.push(words(byId("ingest-note")).split(" While sending")[0]);
  }
  assert.match(said[0], /, 1m 40s in\. Every row was committed and no merge was under way at 1m 20s; the rest is its server's own wait for the table to go quiet and the merging of what was left\.$/);
  // The requests were made before the load, and the note says that its time does not hold it.
  for (const note of said) assert.match(note, /in requests made from the test's Parquet files before the load, and making them is not in the time\. Timed from the first request until its table was at rest/);
  // The two times are one moment, of which the first is rounded to a thousandth of a second.
  assert.match(said[1], /, 1m 40s in\. Its last merge was one of rows just written, and nothing was left to merge after it\.$/);
});

test("what is said beside a figure of the release stands under the leaderboard in a few words and whole in its section", () => {
  const note = (what) => ({ line: "its " + what + " is a made-up one", text: "Its " + what + " is a made-up one, and this is why." });
  const file = fileOf([run("Alpha", 200, answers(sixteen, 40))], { second: { alpha: answers(forty, 40) } });
  file.siglake.notes = { load: note("load"), warm: note("warm mean") };
  file.sets[1].siglake.notes = { cold: note("other cold mean") };
  const draw = (set, changes) => {
    const built = buildTrial({ meta: {}, data: file, field: null, set });
    for (const section of [renderBoard, renderQueries, renderIngest]) section(view(built, changes));
    return [byId("race-marks").hidden, drawnMarks("race-marks").join(" "), ["group-note", "ingest-note"].map((id) => words(byId(id)).match(/Its [\w ]+ is a made-up one, and this is why\./g) ?? []).flat().join(" ")];
  };
  const load = "Its load is a made-up one, and this is why.";
  assert.deepEqual(draw(null, { attempt: "cold" }), [true, "", load]);
  assert.deepEqual(draw(null, { attempt: "warm" }), [false, "Siglake 1.0: its warm mean is a made-up one. More in this page's notes on operations.", "Its warm mean is a made-up one, and this is why. " + load]);
  assert.deepEqual(draw(null, { tab: "ingest" }), [false, "Siglake 1.0: its load is a made-up one. More in this page's notes on ingestion.", load]);
  assert.deepEqual(draw(null, { tab: "storage" }), [true, "", load]);
  // The other set has the same load and means of its own.
  assert.deepEqual(draw("shaped", { attempt: "cold" }), [false, "Siglake 1.0: its other cold mean is a made-up one. More in this page's notes on queries.", "Its other cold mean is a made-up one, and this is why. " + load]);
  assert.deepEqual(draw("shaped", { attempt: "warm" }), [true, "", load]);
  // Where the release is not among the engines shown, nothing is said of it.
  const built = buildTrial({ meta: {}, data: file, field: null, set: null });
  renderBoard(view(built, { attempt: "warm", entrants: built.entrants.slice(1) }));
  assert.equal(byId("race-marks").hidden, true);
});

test("without one the published field stands as it did", async () => {
  await besideTheField(false);
  assert.equal(words(byId("overview-note")), "Hippodrome 1B · Siglake 1.0 1.0 · published Datadog BYOC and ClickHouse");
  assert.doesNotMatch(words(byId("method-list-full")), /Lake Trials run/);
});
