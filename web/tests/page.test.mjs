// What the benchmarks site draws of a record with a mark: the page's own script, run over made-up data files.
//   node --test web/tests/page.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { all, byId, hasClass, words } from "../../lake-trials/tests/document.mjs";

const latency = (cold, asked = 2) => ({ asked, of: 2, cold_ms: cold, warm_ms: cold / 2 });
const right = (cold) => ({ status: "right", requests: 18, answers_equal: 18, cold_ms: cold, warm_ms: cold / 2 });
const late = { status: "no answer", requests: 3, answers_equal: 0, reason: "no answer within 60 s" };
const setOf = (cold, second = right(cold)) => ({ rounds: 3, rule: "The rule.", latency: latency(cold, second === late ? 1 : 2), checked: { right: second === late ? 1 : 2, of: 2, requests: 36, equal: 36 }, reads: null, families: {}, questions: { H01: right(cold), H02: second }, place: { cold: null, warm: null } });
const engine = (id, name, asked, more = {}) => ({
  engine: id, name, version: "1.0", full_name: name + " 1.0", date: "2026-01-02", origin: { kind: "trial" }, machine: { instance: "test.large", region: "nowhere-1" }, setup: {}, sets: { operations: asked }, notes: [],
  load: { per_s: 1000, mib_per_s: 10, seconds: 100, ...more.load }, stored: { bytes: 1e9, per_unit: 10 },
  cost: { load: { usd_per_billion: 5, usd_per_hour: 2, price: "a price", why_not: null }, stored: { usd_per_month_per_billion: null, why_not: "none" } }, ...(more.marked ? { marked: more.marked, marks: more.marks } : {}),
});
const markOf = (kind, line, load_ranked, more) => ({ kind, line, load_ranked, differs: ["What " + kind + " is of."], why: "Why it was.", reading: "How to read it.", text: line, ...more });
const machine = markOf("load_machine_changed", "its table was made on a larger machine", false, { earlier_attempt: { path: "trials/records/attempt-1b-delta-first.json", date: "2026-01-01", units: 1e9, machine: "one test.large", ended: "Attempt 1: ended by its own error." } });
const settings = markOf("settings_changed", "two settings differ from its first configuration", true, { means: "What they do." });

function files(records) {
  const listed = { id: "made-up", key: "1", name: "A made-up test", signal: "logs", file: "data/made-up.json", measured: true, sizes: [{ id: "1b", short: "1B" }], sets: [] };
  return {
    "data/index.json": {
      site: { title: "Benchmarks", maker: { name: "Maker", href: "https://example.org/maker", line: "which makes one of the engines", about: ["Maker makes one of the engines."] }, about: "About.", repository: "https://example.org/repository", docs: "https://example.org/" },
      terms: { cold: "What cold is.", mark: "What a mark is.", mean: "What a mean is.", cost: "What a cost is." }, origins: { trial: { short: "Run with this harness", label: "Run with this harness" } },
      prices: { read: "2026-01-02", gb: "A GB.", left_out: "The rest." }, tests: [listed],
    },
    "data/made-up.json": {
      id: "made-up", name: "A made-up test", summary: "Made up.", about: [], method: [], corpus: {}, unit: { one: "row", many: "rows" }, published: null,
      sizes: [{ id: "1b", key: "1", label: "1 billion rows", short: "1B", facts: [], units: 1e9, records, downloads: null, standing: { machine: "test.large", rows: records.map((record, at) => ({ engine: record.engine, record: at, earlier: [], elsewhere: [] })) } }],
      sets: [{ id: "operations", label: "operations", unit: { one: "operation", many: "operations" }, count: 2, families: [], rule: "The rule.", compared: null, forms: [],
        questions: ["H01", "H02"].map((id) => ({ id, name: null, family: null, description: "question " + id, forms: {} })) }],
    },
  };
}
const script = readFileSync(new URL("../site/assets/app.js", import.meta.url), "utf8");
let opened = 0;
async function open(records, address = "") {
  const held = files(records);
  const node = Object.getPrototypeOf(document.createElement("div"));
  node.close = node.showModal = node.scrollIntoView = () => {};
  const create = document.createElement;
  Object.assign(document, { documentElement: create("html"), activeElement: null, querySelector: () => null, createElement: (tag) => Object.assign(create(tag), { style: { setProperty() {} } }) });
  Object.assign(globalThis, {
    window: { addEventListener() {} }, location: new URL("https://page.test/" + address), history: { replaceState() {} },
    fetch: async (path) => ({ ok: path in held, json: async () => structuredClone(held[path]) }),
  });
  byId("view").replaceChildren();
  // The script imports nothing, so it is run from its text: under its own name it would be run for the first page only.
  opened += 1;
  await import("data:text/javascript," + encodeURIComponent(script + "\n// page " + opened));
  for (let wait = 0; wait < 200 && !byId("view").nodes.length; wait++) await new Promise((done) => setTimeout(done, 5));
  document.createElement = create;
  const part = (id) => byId("view").nodes.find((section) => section.getAttribute("id") === id);
  return { standings: part("standings"), questions: part("questions"), method: part("method") };
}
const delta = () => engine("delta", "Delta", setOf(1, late), { load: { ranked: false, machine: { instance: "big.large", memory_gib: 256 } }, marked: [machine], marks: { load: "Not ranked: made on big.large" } });
const lambda = () => engine("lambda", "Lambda", setOf(30), { marked: [settings] });
const alpha = () => engine("alpha", "Alpha", setOf(40));
const underTable = ["* Delta: its table was made on a larger machine; see How it was measured .", "* Lambda: two settings differ from its first configuration; see How it was measured ."];
const lines = (section) => all(section, hasClass("marked")).map(words);

test("a marked record has an asterisk wherever its engine stands beside a figure, and a line under each table", async () => {
  const { standings, questions } = await open([delta(), lambda(), alpha()], "?q=H01");
  assert.deepEqual(all(standings, hasClass("name")).map(words), ["Lambda*", "Alpha", "Delta*"]);
  assert.deepEqual(lines(standings).sort(), underTable);
  assert.deepEqual(all(questions, hasClass("engine")).map((head) => words(head).split(" ")[0]), ["Lambda*", "Alpha", "Delta*"]);
  // Under the table of questions, and under the figures of the one that is open.
  assert.deepEqual(lines(questions).sort(), [...underTable, ...underTable].sort());
  const [inner] = all(questions, hasClass("inner"));
  assert.deepEqual(all(inner, (node) => node.tagName === "TBODY")[0].nodes.map((row) => words(row.nodes[0])), ["Lambda*", "Alpha", "Delta*"]);
});

test("the figures of a load on another machine say beside them that they are not ranked, and what it ran on", async () => {
  const { standings } = await open([delta(), alpha()], "?engine=delta");
  const text = words(standings);
  // Beside its rate and nowhere beside what it stored, which is ranked.
  assert.match(text, /1\.00 k 10\.0 MiB\/s Not ranked: made on big\.large 10\.0 (?!Not ranked)/);
  assert.match(text, /Ran on big\.large, 256 GiB of memory Ranked No: the table was not made on the machine its questions were asked on/);
  assert.match(text, /the load's time × \$2 an hour \(big\.large, nowhere-1, a price\)/);
  assert.match(text, /Over 1 of 2 operations, not ranked/);
});

test("how it was measured has a part for the marked records of the size", async () => {
  const { method } = await open([delta(), lambda(), alpha()]);
  const text = words(method);
  assert.match(text, /Records with a mark What a mark is\. \* Delta, A made-up test at 1 billion rows What differed: What load_machine_changed is of\. Why: Why it was\. Reading its figures: How to read it\. The earlier attempt: a load of 1,000,000,000 rows on one test\.large, 1 Jan 2026, which did not complete\. Attempt 1: ended by its own error\. Its record: trials\/records\/attempt-1b-delta-first\.json \./);
  assert.match(text, /\* Lambda, A made-up test at 1 billion rows What differed: What settings_changed is of\. Why: Why it was\. What it means: What they do\. Reading its figures: How to read it\./);
  assert.match(text, /Mark What a mark is\./);
  assert.deepEqual(all(method, (node) => node.tagName === "A").map((link) => link.getAttribute("href")), ["https://example.org/repository/issues", "https://example.org/repository/blob/main/trials/records/attempt-1b-delta-first.json"]);
});

test("how it was measured begins with who measured it, before any rule or figure", async () => {
  const { method } = await open([alpha()]);
  assert.match(words(method), /^How it was measured M Who measured this Maker makes one of the engines\. A correction to an engine's setup is welcome as an issue in the repository \./);
});

test("a size without a marked record says nothing of marks", async () => {
  const { standings, questions, method } = await open([alpha()], "?q=H01");
  assert.doesNotMatch([standings, questions, method].map(words).join(" "), /\*|mark/i);
});
