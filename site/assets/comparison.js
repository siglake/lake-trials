import {
  answeredOf,
  decimal,
  familyNames,
  overSame,
  queryStandings,
  rankBy,
  reading,
  readOverSame,
  rowsWord,
  times,
  unrankedOrder,
} from "./model.js";

const byId = (id) => document.getElementById(id);
const finite = (value) => typeof value === "number" && Number.isFinite(value);
const openGroups = new Set();
const openQuestions = new Set();
const openLists = new Set();

export function element(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = String(text);
  if (cls) node.className = cls;
  return node;
}

/** An engine is always named beside its color. A column head takes the short form of what the run is, and a flag where its figures are not over every question. */
export function engineLabel(entrant, compact, flagged) {
  const label = element("span", undefined, "engine");
  label.dataset.engine = entrant.id;
  label.append(element("span", undefined, "swatch"), element("span", entrant.name, "engine-name"));
  const subtitle = compact ? (entrant.short ?? entrant.subtitle) : entrant.subtitle;
  if (subtitle) label.append(element("small", subtitle, "engine-sub"));
  if (flagged) label.append(flagged);
  if (compact && entrant.subtitle) label.title = entrant.name + " · " + entrant.subtitle;
  return label;
}

function heading(text, numeric) {
  const th = element("th", text);
  th.scope = "col";
  if (numeric) th.dataset.numeric = "true";
  return th;
}

function fill(tag) {
  const cell = element(tag, undefined, "fill");
  cell.setAttribute("aria-hidden", "true");
  return cell;
}

export function sentenceList(names) {
  if (names.length < 3) return names.join(" and ");
  return names.slice(0, -1).join(", ") + " and " + names.at(-1);
}

/** A test of one engine says so, once. */
function loneNote(trial) {
  return trial.lone ? ["No other engine has a run at " + rowsWord(trial.rows) + " rows on this page."] : [];
}

/** The engines that were asked the set of questions on screen. Of the others, those yet to be asked it keep their load and their table. */
const asked = (entrants) => entrants.filter((entrant) => !entrant.pending && !entrant.unloaded);
/** The same and those whose load did not complete: they have a column too, which says so in every figure's place. */
const columned = (entrants) => entrants.filter((entrant) => !entrant.pending);

/** One question of the set, with its article. */
const one = (trial) => (trial.unit === "operation" ? "an operation" : "a query");
const sentence = (text) => text[0].toUpperCase() + text.slice(1);

/** The questions on screen, counted. */
const countOf = (trial) => trial.questions.length + " " + trial.units;

/** How a question an engine was asked and failed ended: for a cell, and in a sentence. */
const endings = {
  timeout: ["deadline", "a request was not answered within a deadline, the rule's 60 s or a shorter one of the engine's own"],
  wrong_answer: ["wrong answer", "an answer was not the reference answer"],
  refused: ["refused", "the engine refused a request"],
  error: ["error", "a request ended in an error"],
  ended_engine: ["ended the engine", "a request of it ended the engine's own process"],
};
const ending = (failure) => endings[failure.failed] ?? endings.error;
export const failedHow = (failure) => ending(failure)[0];
export function failedWhy(failure) {
  // Where a request ended the engine, the record says how, also of a question that is named by its deadline.
  return ending(failure)[1] + (finite(failure.compared) ? ", and " + failure.compared_equal + " of its " + failure.compared + " compared answers are the reference's" : "") + (finite(failure.requests) ? ", and " + failure.answers_equal + " of its " + failure.requests + " requests gave the reference answer" : "") +
    (failure.ended_engine || failure.refused_itself ? ". " + sentence(failure.reason).replace(/\.$/, "") : "");
}

/** An engine whose load did not complete has no table to ask: said in the place of each figure. */
export const unaskedWord = (entrant) => (entrant.unloaded ? "no table" : "not asked");
const attemptsWord = (entrant) => (entrant.unloaded.load.attempts.length === 1 ? "one attempt" : entrant.unloaded.load.attempts.length + " attempts");

/** One attempt at a load that did not complete: how far it came, by what the record holds of that, and how it ended in the record's words. */
export function attemptText(attempt) {
  const limit = attempt.memory_limit ? ", with a memory limit of " + attempt.memory_limit + (attempt.memory_limit_is ? ", " + attempt.memory_limit_is : "") : "";
  const held = [
    finite(attempt.corpus_share_read) ? "about " + decimal(100 * attempt.corpus_share_read, 0) + "% of the corpus read" : "",
    finite(attempt.temporary_file_bytes) ? reading(attempt.temporary_file_bytes, "bytes") + " in temporary files" : "",
  ].filter(Boolean);
  return "Attempt " + attempt.attempt + limit + ": ended" + (finite(attempt.seconds) ? " " + decimal(attempt.seconds, 0) + " s into the " + attempt.into + "," : "") +
    (held.length ? " with " + sentenceList(held) + "," : "") + " by " + attempt.ended_by + ": “" + attempt.ended_in_its_own_words + "”.";
}
/** Where its temporary files were, if its record says so: on a disk added for the load, say. */
const temporaryFiles = ({ unloaded: { load } }) => (load.temporary_directory ? " Its temporary files were on " + load.temporary_directory + "." : "");
function attemptList(entrant) {
  const list = element("ul", undefined, "unanswered");
  list.append(...entrant.unloaded.load.attempts.map((attempt) => element("li", attemptText(attempt))));
  return list;
}
/** Where such an engine stands in every comparison, in one sentence: said with the order wherever one is listed. */
const unloadedRule = (entrants) => (entrants.some((entrant) => entrant.unloaded) ? "An engine whose load did not complete has no table, was asked nothing and comes last, without a rank." : "");

/** An engine without a figure for every question is flagged in words wherever it is listed. One it failed, one it was not asked and a load that did not complete are three things. */
export function flagText(trial, entrant) {
  if (entrant.unloaded) return "load did not complete";
  const of = " of " + trial.questions.length;
  return entrant.failures.length ? "failed " + entrant.failures.length + of : entrant.unasked.length ? "not asked " + entrant.unasked.length + of : null;
}
export function flag(trial, entrant) {
  if (!entrant.part && !entrant.unloaded) return null;
  const node = element("strong", flagText(trial, entrant), "flag");
  node.dataset.state = entrant.failures.length || entrant.unloaded ? "failed" : "unasked";
  return node;
}

/** What became of a set's questions for such an engine: "failed 11 of the 16 operations, was not asked 1 and answered 4". */
function account(trial, entrant) {
  const failed = entrant.failures.length,
    left = entrant.unasked.length,
    of = " of the " + countOf(trial);
  return sentenceList([
    ...(failed ? ["failed " + failed + of] : []),
    ...(left ? ["was not asked " + left + (failed ? "" : of)] : []),
    "answered " + (entrant.part.questions || "none"),
  ]);
}

/** What an engine did not answer: the questions it failed by how, then those it was not asked by the record's reason. */
function unanswered(entrant) {
  const groups = new Map();
  const add = (key, what, reason, question) => {
    if (!groups.has(key)) groups.set(key, { what, reason, questions: [] });
    groups.get(key).questions.push(question);
  };
  for (const failure of entrant.failures) add(failedHow(failure), "Failed, " + failedHow(failure), null, failure);
  for (const left of entrant.unasked) add("not asked: " + left.reason, "Not asked", left.reason, left);
  return [...groups.values()];
}
/** A question that failed part of the way: how many of its requests were answered right. */
const partway = (question) => (question.compared_equal > 0 ? " (" + question.compared_equal + " of its " + question.compared + " compared answers right)" : question.answers_equal > 0 ? " (" + question.answers_equal + " of its " + question.requests + " requests answered right)" : "");

/** The same as text, a line for each way, for the method's list. A long list is of ids: the names are a step away, in the leaderboard and the table's notes. */
function unansweredText(entrant) {
  return unanswered(entrant).map(({ what, reason, questions }) => what + ": " + questions.map((q) => q.id + (questions.length > 8 ? "" : " " + q.name) + partway(q)).join("; ") + (reason ? ". Why: " + reason : "") + ".");
}

/** Questions by id and name, each a link to its detail. */
const questionLinks = (questions, more = () => "") =>
  questions.flatMap((question, index) => {
    const link = element("a", question.id);
    link.href = "#query-" + question.id;
    return [index ? " · " : "", link, " " + (question.name ?? question.title ?? question.description) + more(question)];
  });

/** The questions an engine did not answer, by id and name, each a link to its detail. A long list is one step away, behind its count. */
function unansweredList(trial, entrant, where) {
  const list = element("ul", undefined, "unanswered");
  for (const { what, questions } of unanswered(entrant)) {
    const line = element("li");
    line.append(element("strong", what + (questions.length > 1 ? " (" + questions.length + ")" : "") + ": "));
    line.append(...questionLinks(questions, partway));
    list.append(line);
  }
  const failed = entrant.failures.length,
    left = entrant.unasked.length,
    counts = [failed ? failed + " failed" : "", left ? left + " not asked" : ""].filter(Boolean).join(", ");
  // Beside the figures of the leaderboard a short list is shown. Above the table of questions each is behind its engine's name.
  if (where === "table") return folded(trial, entrant, where, entrant.name + ": " + counts, list);
  return failed + left <= 4 ? list : folded(trial, entrant, where, "Show which: " + counts, list);
}

/** Something one step away, behind a line of its own. What a reader opened stays open when the page is drawn again. */
function stepAway(id, summary, nodes, cls) {
  const box = element("details", undefined, cls),
    head = element("summary");
  head.append(...[summary].flat());
  box.append(head, ...nodes);
  box.open = openLists.has(id);
  box.addEventListener("toggle", () => (box.open ? openLists.add(id) : openLists.delete(id)));
  return box;
}
const folded = (trial, entrant, where, summary, list) => stepAway([trial.id, trial.set, entrant.id, where].join(":"), summary, [list], "unanswered-box");

/** A long account from a file, in paragraphs of a few sentences. Not a word of it is changed. */
function paragraphs(text, most = 60) {
  const held = [];
  for (const said of text.split(/(?<=[.”']) (?=[A-Z“])/)) {
    const longer = held.length ? held.at(-1) + " " + said : "";
    if (longer && longer.split(" ").length <= most) held[held.length - 1] = longer;
    else held.push(said);
  }
  return held.map((part) => element("p", part));
}

/** What is said of one engine, or of one kind of engine: its name, and a line for each thing. */
function block(title, lines) {
  const box = element("div", undefined, "say");
  box.append(element("strong", title), ...lines.filter(Boolean).map((line) => (typeof line === "string" ? element("p", line) : line)));
  return box;
}

/** A small table of words: its heads, and a line for each thing, whose first cell names it. */
function wordTable(heads, lines) {
  const scroll = element("div", undefined, "table-scroll"),
    table = element("table", undefined, "data-table word-table"),
    thead = element("thead"),
    tbody = element("tbody"),
    head = element("tr");
  head.append(...heads.map((text) => heading(text)));
  thead.append(head);
  for (const [name, ...cells] of lines) {
    const row = element("tr"),
      first = element("th", name);
    first.scope = "row";
    row.append(first, ...cells.map((text) => element("td", text)));
    tbody.append(row);
  }
  table.append(thead, tbody);
  scroll.append(table);
  return scroll;
}

/** A link into the methodology, to the part that says the rest. */
function methodLink(text, part) {
  const link = element("a", text);
  link.href = "#method-" + part;
  return link;
}

// Where the records of the trials tree are read: the page's links to them.
const recordsUrl = "https://github.com/siglake/lake-trials/blob/main/trials/records/";

/** What an asterisk says, once under a table that has one. What each record's mark is of stands in the methodology. */
export function markLegend(entrants, cls) {
  if (!entrants.some((entrant) => entrant.marks.length)) return [];
  const line = element("p", "* Something in how this record was made or counted is off the test's rule or machine, its adapter's settings or its own earlier ones; see ", cls);
  line.append(methodLink("Methodology", "marks"), ".");
  return [line];
}
/** What is said beside a figure of the release that is not to be read alone: of its load, or of a mean cold or warm. */
const ownNote = (next, kind) => next?.own.notes?.[kind] ?? null;
/** The legend of the marks under a table whose columns or lines are these engines', and other lines after it. */
export function renderMarks(id, entrants, others = []) {
  const lines = [...markLegend(entrants), ...others];
  byId(id).replaceChildren(...lines);
  byId(id).hidden = !lines.length;
}
/** An engine whose load the test does not rank, with that load's figures in their own places, to draw and not to compare. */
const withApart = (entrant) => ({ ...entrant, whole: { ...entrant.whole, ...entrant.apart } });
const loadMachine = (entrant) => entrant.marks.find((mark) => mark.load_machine).load_machine;
/** What a ratio of loads is to: the fastest of the ranked engines, where one stands under them whose table was made elsewhere. */
const rankedFastest = (word, entrants) => word + (entrants.some((entrant) => entrant.apart) ? " ranked" : "");
const apartRule = (entrants) => (entrants.some((entrant) => entrant.apart) ? "An engine whose table was made on other hardware than the test's has its load shown without a rank, and nothing is compared with it." : "");

/** The order of a comparison over a set's questions, in one sentence. It is shown wherever an engine without a rank is. */
function orderRule(trial, measure) {
  return (
    "Engines that answered all " + countOf(trial) + " are ranked by their " + measure + " over the " + trial.questions.length +
    "; below them, without a rank, come those that did not, most answered first and then fewest failed."
  );
}

/** A set of questions nobody has been asked at these rows, or that some engines have not: said plainly, once. */
function notYetRun(trial, entrants, table) {
  if (trial.unrun) return ["Not yet run: at " + rowsWord(trial.rows) + " rows no engine has been asked these " + countOf(trial) + ", so this page holds no figure for them."];
  const waiting = entrants.filter((entrant) => entrant.pending).map((entrant) => (entrant.run ? entrant.name : entrant.full));
  return waiting.length
    ? [sentenceList(waiting) + (waiting.length === 1 ? " has" : " have") + " not yet been asked these " + countOf(trial) + (table ? ", so " + (waiting.length === 1 ? "it has" : "they have") + " no column here." : ".")]
    : [];
}

function longDate(day) {
  return new Date(day + "T00:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
}

/** The runs that say the same thing of themselves are named together. */
function together(entrants, read) {
  const groups = new Map();
  for (const entrant of entrants) {
    const text = read(entrant.run);
    groups.set(text, [...(groups.get(text) ?? []), entrant]);
  }
  return [...groups].map(([text, group]) => ({ text, run: group[0].run, many: group.length > 1, names: sentenceList(group.map((entrant) => entrant.name)) }));
}

const setUp = (run) => "by its " + run.adapter.of + " adapter with the settings of " + run.adapter.settings_of + ", so not tuned for this corpus, which Siglake was developed against";
const roundsWord = (rounds) => ({ 1: "one round", 2: "two rounds", 3: "three rounds" })[rounds] ?? rounds + " rounds";

/** The engines beside the published field that Lake Trials ran itself. */
const oursOf = (entrants) => entrants.filter((entrant) => entrant.ours);

/** An open-source release that Lake Trials ran itself from the project's public image: Quickwit and Loki on a hard test. */
const openSource = { "quickwit-oss": "Quickwit", loki: "Grafana Loki" };
function openSourceNote(runs) {
  return runs
    .filter((entrant) => openSource[entrant.id])
    .map(({ id, run }) => {
      const licence = run.setup?.licence ? " (" + run.setup.licence + ")" : "";
      const image = /^([\w./-]+)@sha256:[0-9a-f]{64}$/.exec(run.setup?.image_pulled ?? "");
      return (
        run.engine + " is the open-source release of " + openSource[id] + licence + (image ? ", its public image " + image[1] : "") + ", run by Lake Trials on " + run.machine +
        (run.region ? " in " + run.region : "") + " on " + longDate(run.collected) + ", by the same rule as every Lake Trials run on this corpus."
      );
    });
}

/** A second set of questions is asked of the table an engine loaded for the first, where its record says so. */
function sameTable(trial, runs) {
  const first = trial.sets.find((set) => set.first);
  const same = runs.filter((entrant) => entrant.run.same_table).map((entrant) => entrant.name);
  if (!trial.second || !first || !same.length) return [];
  return [sentenceList(same) + (same.length === 1 ? " was" : " were") + " asked these " + trial.units + " of the table " + (same.length === 1 ? "it" : "each") + " loaded for the " + first.count + " " + first.units + "."];
}

/** What the test's file says of an engine's warm requests, where it changes how a warm figure is read. */
function warmCaveats(trial, columns) {
  const read = "'s warm requests read its file cache on the machine's own disk and not S3";
  return columns.map((entrant) => {
    const { run, warmIs } = entrant;
    if (readsOwnDisk(trial, entrant)) {
      if (run) return entrant.name + read + ", so its warm column is not the same measure as the others'.";
      // On Hippodrome that is the publisher's account of its own run, and so is what follows from it: the end of the sentence the file quotes, whose colon gives the first half as its reason.
      const [, follows] = /: ([^:]+)\.$/.exec(warmIs?.quotation ?? "") ?? [];
      return "By its publisher's account " + entrant.name + read + (follows ? ", so “" + follows + "”." : ".");
    }
    return run?.warm_gets_none ? entrant.name + "'s warm requests made no GET, so its warm column is not a measure of reads from S3." : "";
  }).filter(Boolean);
}
/** Whether an engine's warm requests were answered from a cache on its machine's disk. */
const readsOwnDisk = (trial, entrant) => Boolean(entrant.run?.warm_from_local_disk || (trial.field && entrant.id === "opensearch"));

/** The rule of a warm request in a sentence, with the engines of the test that kept data between requests: on disk, or chunks in memory as their mark states. */
function warmRule(trial, entrants) {
  const chunks = (entrant) => entrant.marks.flatMap((mark) => mark.stated?.differences ?? []).map((line) => /^Cache of chunks: here .*?(\d[\d.,]* [KMGT]?B) in memory/.exec(line)?.[1]).find(Boolean);
  const kept = [
    ...entrants.filter((entrant) => readsOwnDisk(trial, entrant)).map((entrant) => entrant.label + "'s file cache on local disk"),
    ...entrants.filter(chunks).map((entrant) => entrant.label + "'s " + chunks(entrant) + " of chunks in memory"),
  ];
  return "Warm is the request repeated with data caches off" + (kept.length ? ", but for " + sentenceList(kept) : "") + ".";
}

function setNotes(id, notes) {
  byId(id).replaceChildren(...notes.filter(Boolean).map((note) => (typeof note === "string" ? element("span", note) : note)));
}

/** Lines above a table that change how a figure of it is read: a text, or a text with the link or the lists that follow it. */
function setCallouts(id, lines) {
  byId(id).replaceChildren(
    ...lines.filter(Boolean).map((line) => {
      const item = element("li");
      item.append(...[line].flat());
      return item;
    }),
  );
  byId(id).hidden = !byId(id).childNodes.length;
}
const leading = (text, link, part) => [text + " ", methodLink(link, part), "."];

function unitsText(entrant) {
  if (!entrant.units) return "";
  const { count, kind } = entrant.units;
  return decimal(count, 0) + " " + (count === 1 ? kind.replace(/s$/, "") : kind);
}

// ---------------------------------------------------------------- leaderboard

function board(view) {
  const { trial, entrants, tab, attempt, s3Unit } = view;
  // A test of one engine has nothing to set a figure against, and neither has a set of questions one engine was asked.
  const few = asked(entrants).length < 2;
  const versus = (what, alone = trial.lone) => (alone ? "" : " vs " + what);
  const unasked = "not yet run on these " + trial.units;
  const unrun = "the " + countOf(trial) + " have not yet been run at " + rowsWord(trial.rows) + " rows";
  if (tab === "query") {
    return {
      ranked: queryStandings(trial, entrants, attempt),
      lede:
        trial.scoring === "capped"
          ? "geometric mean of " + attempt + " query latency vs the fastest engine, each query capped at 100× (lower is better)"
          : trial.unrun ? unrun
          : "geometric mean of " + attempt + " latency over the " + countOf(trial) + versus("the fastest engine", trial.lone || few) + " (lower is better)",
      detail: (row) => ({ number: reading(row.value, "ms"), rest: "" }),
      rule: orderRule(trial, trial.scoring === "capped" ? "score" : "mean"),
      // An engine that did not answer every question: its mean over those it did, and the leader's over the same ones.
      part: (entrant, leader) => {
        if (!entrant.part) return null;
        const same = leader && overSame(trial, entrant, leader, attempt);
        return {
          number: reading(entrant.part[attempt + "_ms"], "ms"),
          beside: [
            same ? "Over the same " + same.questions + ", " + leader.name + "'s mean is " + reading(same.value, "ms") + " and " + entrant.name + "'s is " + times(same.ratio) + " that." : "",
            attempt === "warm" && entrant.run?.warm_from_local_disk ? "Its warm requests read the node's disk." : "",
          ].filter(Boolean).join(" "),
        };
      },
      reason: (entrant) => (entrant.pending ? unasked : "no " + attempt + " figures in its file"),
    };
  }
  if (tab === "ingest")
    return {
      ranked: rankBy(entrants, (entrant) => entrant.whole.load_wall),
      lede: "time to load the " + rowsWord(trial.rows) + " rows" + versus(rankedFastest("the fastest", entrants)) + " (lower is better)",
      detail: ({ entrant }) => ({ number: reading(entrant.whole.throughput, "rows/s"), rest: reading(entrant.whole.mib_per_s, "MiB/s") }),
      reason: () => "no load figures in its file",
    };
  if (tab === "storage")
    return {
      ranked: rankBy(entrants, (entrant) => entrant.whole.live_bytes),
      lede: "stored size" + versus("the smallest") + " (lower is better)",
      detail: ({ entrant }) => ({ number: reading(entrant.whole.live_bytes, "bytes"), rest: unitsText(entrant) }),
      reason: () => "no stored size in its file",
    };
  const key = s3Unit === "bytes" ? "cold_bytes" : "cold_gets";
  const traffic = (figures) => {
    const bytes = reading(figures.cold_bytes, "bytes"),
      gets = reading(figures.cold_gets, "GETs");
    return s3Unit === "bytes" ? [bytes, gets] : [gets, bytes];
  };
  const { rows, without } = rankBy(entrants, (entrant) => entrant.whole[key]);
  return {
    ranked: { rows, without: unrankedOrder(without) },
    lede: trial.unrun ? unrun : (s3Unit === "bytes" ? "bytes downloaded from S3" : "GET requests to S3") + " by the cold " + trial.units + versus("the least", trial.lone || few) + " (lower is better)",
    detail: (row) => {
      const [number, rest] = traffic(row.entrant.whole);
      return { number, rest };
    },
    rule: orderRule(trial, "sum"),
    part: (entrant, leader) => {
      if (!finite(entrant.part?.cold_gets)) return null;
      const same = leader && readOverSame(trial, entrant, leader);
      const [number, rest] = traffic(entrant.part);
      return { number, beside: "In " + rest + "." + (same ? " Over the same " + same.questions + ", " + leader.name + " asked for " + traffic(same).join(" in ") + "." : "") };
    },
    reason: (entrant) =>
      entrant.pending ? unasked
      : entrant.part?.questions === 0 ? "none answered, so no reads to count"
      : entrant.run ? "no object-read counts in its record"
      : finite(entrant.whole.warm_gets ?? entrant.part?.warm_gets) ? "no cold request counts in its dataset" : "no object-read counts in its dataset",
  };
}

function lane(entrant, row, share, detail, absent) {
  const item = element("li", undefined, "lane");
  item.dataset.engine = entrant.id;
  if (!row) item.dataset.missing = "true";
  // One figure alone is neither first nor last: it is shown, and not ranked.
  const ranked = row && !row.alone;
  const place = element("span", ranked ? String(row.rank) : "–", "rank");
  if (ranked && row.rank === 1) place.dataset.leader = "true";
  place.setAttribute("aria-label", ranked ? "Rank " + row.rank : row ? "Not ranked: no other engine here " + row.alone : "Not ranked");
  const track = element("span", undefined, "bar-track");
  track.setAttribute("aria-hidden", "true");
  const bar = element("span", undefined, "bar");
  if (ranked && row.rank === 1) bar.dataset.leader = "true";
  bar.style.width = ranked ? Math.max(1.5, 100 * share) + "%" : "0";
  bar.hidden = !ranked;
  track.append(bar);
  const value = element("strong", ranked ? times(row.ratio) : "–", "lane-value");
  if (ranked) value.title = String(row.ratio);
  else if (row) value.title = "No other engine here " + row.alone;
  const about = element("span", undefined, "lane-detail");
  if (row) {
    const number = element("span", detail.number, "lane-number");
    if (finite(row.value)) number.title = String(row.value);
    about.append(number, element("span", detail.rest, "lane-rest"));
  } else {
    const why = element("span", absent, "lane-whole");
    why.title = absent;
    about.append(why);
  }
  item.append(place, engineLabel(entrant), track, value, about);
  return item;
}

/** A flagged engine: what became of it in words, what figure it has, and more under them. It has no rank, and no bar or ratio in the place of the ranked engines'. */
function flaggedLane(entrant, flagged, said, figure, below) {
  const item = element("li", undefined, "lane");
  item.dataset.engine = entrant.id;
  item.dataset.part = "true";
  const place = element("span", "–", "rank");
  place.setAttribute("role", "img");
  place.setAttribute("aria-label", "Not ranked");
  const what = element("span", undefined, "lane-flag");
  what.append(flagged, element("span", said, "lane-account"));
  const about = element("span", undefined, "lane-detail");
  about.append(...figure);
  const more = element("div", undefined, "lane-more");
  more.append(...below);
  item.append(place, engineLabel(entrant), what, about, more);
  return item;
}

/**
 * An engine that did not answer every question of the set: its figure over those it answered with their number,
 * and the questions it did not answer named under it. The ranked engines' figures are over all the questions.
 */
function partLane(trial, entrant, shown, absent) {
  const answered = entrant.part.questions;
  return flaggedLane(
    entrant,
    flag(trial, entrant),
    (answered ? "answered " + answered : "answered none") + (entrant.failures.length && entrant.unasked.length ? ", not asked " + entrant.unasked.length : ""),
    shown && answered
      ? [element("span", shown.number, "lane-number"), element("span", "over " + answered + " of " + trial.questions.length, "lane-over")]
      : [element("span", answered ? absent : "no figure", "lane-whole")],
    [...(shown?.beside && answered ? [element("p", shown.beside)] : []), unansweredList(trial, entrant, "board")],
  );
}

/** An engine whose load did not complete says so in the same words in every comparison, with how each attempt ended one step away. */
function unloadedLane(trial, entrant) {
  return flaggedLane(entrant, flag(trial, entrant), "in " + attemptsWord(entrant) + ": no table, so nothing was asked", [element("span", "no figure", "lane-whole")], [
    folded(trial, entrant, "load", "Show how " + (entrant.unloaded.load.attempts.length === 1 ? "it" : "each attempt") + " ended", attemptList(entrant)),
  ]);
}

/** The load of an engine whose table was made on another machine: its figures as the ranked engines' are, with no rank, no bar and no ratio. */
function apartLane(entrant, shown) {
  return flaggedLane(entrant, element("strong", "not ranked", "flag"), "its table was made on " + loadMachine(entrant), [element("span", shown.number, "lane-number"), element("span", shown.rest, "lane-over")], []);
}

export function renderBoard(view) {
  const { tab, trial, entrants } = view;
  const { ranked, lede, detail, reason, rule, part } = board(view);
  byId("attempt-choice").hidden = tab !== "query";
  byId("s3-choice").hidden = tab !== "s3";
  byId("race-note").textContent = lede;
  const most = Math.max(...ranked.rows.map((row) => row.ratio), 1e-12);
  // Of the measures over a set's questions, an engine that did not answer them all has its figure over those it did.
  const partial = part ? ranked.without.filter((entrant) => entrant.part) : [];
  // A load on another machine has its own figures and no place among the loads. What it stored is ranked with the others'.
  const apart = tab !== "ingest" ? [] : ranked.without.filter((entrant) => entrant.apart);
  // The one engine that answered every question is first of those that were asked them. One figure with no other beside it is not.
  const alone = ranked.rows.length < 2 && !partial.length && (apart.length ? "is ranked by this measure" : "has this measure");
  const leader = ranked.rows[0]?.entrant;
  // One that answered them all, and whose file has no such measure, stands with those that did and above the rule.
  const unmeasured = ranked.without.filter((entrant) => !entrant.pending && !entrant.unloaded && !partial.includes(entrant) && !apart.includes(entrant)),
    rest = ranked.without.filter((entrant) => !unmeasured.includes(entrant));
  const bare = (entrant) => lane(entrant, null, 0, null, reason(entrant));
  byId("race-ranks").replaceChildren(...ranked.rows.map((row) => lane(row.entrant, alone ? { ...row, alone } : row, row.ratio / most, detail(row))), ...unmeasured.map(bare));
  byId("race-rest").replaceChildren(
    ...rest.map((entrant) => (entrant.unloaded ? unloadedLane(trial, entrant) : apart.includes(entrant) ? apartLane(entrant, detail({ entrant: withApart(entrant) })) : partial.includes(entrant) ? partLane(trial, entrant, part(entrant, leader), reason(entrant)) : bare(entrant))),
  );
  const said = [partial.length && !leader ? "No engine shown has a figure over all " + countOf(trial) + "." : "", partial.length ? rule : "", apartRule(apart), unloadedRule(rest)].filter(Boolean).join(" ");
  byId("race-rule").textContent = said;
  for (const [id, empty] of [["race-ranks", !byId("race-ranks").childNodes.length], ["race-rest", !rest.length], ["race-rule", !said]]) byId(id).hidden = empty;
  // In a few words here, and whole in the methodology.
  const next = entrants.find((entrant) => entrant.id === "siglake-next"),
    note = tab === "ingest" ? ownNote(next, "load") : tab === "query" ? ownNote(next, view.attempt) : null;
  const beside = note ? element("p", next.label + ": " + note.line + "; see ") : null;
  beside?.append(methodLink("Methodology", tab === "ingest" ? "ingestion" : "beside"), ".");
  renderMarks("race-marks", entrants, note ? [beside] : []);
}

// -------------------------------------------------------------------- queries

function band(ratio) {
  return ratio < 1.005 ? "0" : ratio <= 2 ? "1" : ratio <= 5 ? "2" : "3";
}

function sqlBlock(title, sql) {
  const block = element("div", undefined, "sql-block");
  block.append(element("strong", title), element("pre", sql));
  return block;
}

/** Everything the files hold about one question, engine by engine. */
export function questionDetail(trial, entrants, question) {
  const box = element("div", undefined, "query-detail");
  box.append(sqlBlock(trial.field ? "Workload SQL" : "Reference SQL", question.sql));
  const next = entrants.find((entrant) => entrant.id === "siglake-next");
  if (next && question.siglake_sql && question.siglake_sql !== question.sql)
    box.append(sqlBlock("As asked of " + next.full, question.siglake_sql));
  box.append(element("small", question.description, "dim"));
  const columns = [
    ["cold_ms", "cold", "ms"],
    ["warm_ms", "warm", "ms"],
    ["cold_cpu_seconds", "cold CPU", "CPU-s"],
    ["warm_cpu_seconds", "warm CPU", "CPU-s"],
    ["cold_gets", "cold GETs", "count"],
    ["warm_gets", "warm GETs", "count"],
    ["cold_bytes", "cold bytes", "bytes"],
    ["warm_bytes", "warm bytes", "bytes"],
  ];
  const table = element("table", undefined, "data-table detail-table"),
    thead = element("thead"),
    head = element("tr"),
    body = element("tbody");
  head.append(heading("engine"), ...columns.map(([, label]) => heading(label, true)), fill("th"));
  thead.append(head);
  // An engine that has not yet been asked this set of questions has no line here.
  entrants = columned(entrants);
  for (const entrant of entrants) {
    const row = element("tr"),
      name = element("th");
    name.scope = "row";
    name.append(engineLabel(entrant));
    row.append(name);
    const values = entrant.query(question);
    const unasked = entrant.notAsked?.(question),
      failure = entrant.failed?.(question);
    if (unasked || failure) {
      // No figure of any kind: said once across the row, and why in a line under the table.
      const cell = element("td", failure ? "failed: " + failedHow(failure) : entrant.unloaded ? "not asked: its load did not complete" : "not asked", "state-cell");
      cell.dataset.state = failure ? "failed" : "unasked";
      cell.colSpan = columns.length;
      row.append(cell);
    } else
      for (const [key, , unit] of columns) {
        const cell = element("td", reading(values?.[key], unit));
        cell.dataset.numeric = "true";
        if (finite(values?.[key])) cell.title = values[key] + " " + unit;
        else cell.setAttribute("aria-label", "Not measured");
        row.append(cell);
      }
    row.append(fill("td"));
    body.append(row);
  }
  table.append(element("caption", question.id + " measurements", "sr"), thead, body);
  const scroll = element("div", undefined, "table-scroll");
  scroll.append(table);
  if (asked(entrants).length) box.append(scroll, ...markLegend(entrants, "detail-note"));
  else box.append(element("p", "Not yet run at " + rowsWord(trial.rows) + " rows: no engine has a figure for this " + trial.unit + ".", "detail-note"));
  const own = next?.query(question);
  if (finite(own?.cached_ms))
    box.append(
      element(
        "p",
        next.full + " fully cached, with every cache its reader keeps by default: " + reading(own.cached_ms, "ms") + ". No other engine here was measured that way." +
          (own.answer === "matches" ? " Its answer matches the reference in every round: the first request's, the later ones being checked for errors only." : own.answer ? " Answer: " + own.answer + "." : ""),
        "detail-note",
      ),
    );
  const runs = entrants.filter((entrant) => entrant.run);
  const compared = runs.filter((entrant) => entrant.query(question));
  if (compared.length)
    box.append(
      element(
        "p",
        "Answers equal to the corpus's reference answer, of the requests made in the Lake Trials runs: " +
          compared.map((entrant) => entrant.name + " " + entrant.query(question).answers_equal + " of " + entrant.query(question).requests).join(", ") + ".",
        "detail-note",
      ),
    );
  for (const entrant of runs) {
    const why = entrant.notAsked(question);
    if (why) box.append(element("p", entrant.name + " was not asked this " + trial.unit + ": " + why + ".", "detail-note"));
    const failure = entrant.failed(question);
    if (failure) box.append(element("p", entrant.name + " failed this " + trial.unit + ": " + failedWhy(failure) + ".", "detail-note"));
  }
  // The SQL shown writes a word's edges as ASCII letters and digits, which is not what every reference answer counts.
  const reference = trial.second?.reference;
  if (reference?.words === "any-script" && reference.other_by_ascii_words.includes(question.id))
    box.append(element("p", "The reference answer takes a word as letters and digits of any script. By this SQL, whose word edges are ASCII letters and digits only, the count is another.", "detail-note"));
  return box;
}

function questionRows(view, question) {
  const { trial, entrants, attempt, redraw } = view;
  const columns = columned(entrants);
  const key = attempt + "_ms";
  const open = openQuestions.has(trial.id + ":" + question.id);
  const row = element("tr", undefined, "query-row");
  row.dataset.open = String(open);
  const cell = element("th", undefined, "query-cell");
  cell.scope = "row";
  const toggle = element("button", undefined, "query-toggle");
  toggle.type = "button";
  toggle.id = "toggle-" + question.id;
  toggle.setAttribute("aria-expanded", String(open));
  toggle.title = open ? "Hide the SQL and every measure" : "Show the SQL and every measure";
  const head = element("span", undefined, "query-head");
  const caret = element("span", open ? "▾" : "▸", "caret");
  caret.setAttribute("aria-hidden", "true");
  head.append(caret, element("span", question.id, "query-id"), element("span", question.title, "dim"));
  const where = question.sql.search(/\bWHERE\b/);
  toggle.append(head, element("code", (where < 0 ? question.sql : question.sql.slice(where)).trim(), "query-text"));
  toggle.addEventListener("click", () => {
    const id = trial.id + ":" + question.id;
    if (openQuestions.has(id)) openQuestions.delete(id);
    else openQuestions.add(id);
    redraw();
    byId("toggle-" + question.id)?.focus({ preventScroll: true });
  });
  cell.append(toggle);
  row.append(cell);
  const values = columns.map((entrant) => entrant.query(question)?.[key]);
  const held = values.filter((value) => value > 0);
  const best = Math.min(...held);
  columns.forEach((entrant, index) => {
    const value = values[index];
    const td = element("td", undefined, "result-cell");
    if (value > 0) {
      td.append(reading(value, "ms"));
      td.title = value + " ms";
      // A ratio needs a second engine. One figure alone is neither best nor worse.
      if (held.length > 1) {
        const ratio = value / best;
        td.dataset.band = band(ratio);
        td.append(element("span", times(ratio), "cell-ratio"));
        td.title += ", " + ratio.toFixed(3) + "× the fastest shown for this " + trial.unit;
      }
    } else {
      const unasked = entrant.notAsked?.(question);
      const failure = entrant.failed?.(question);
      td.dataset.band = failure ? "failed" : "none";
      if (failure) td.append(element("span", "failed", "cell-state"), element("span", failedHow(failure), "cell-under"));
      else td.textContent = unasked ? unaskedWord(entrant) : "–";
      td.title = unasked ? "Not asked: " + unasked : failure ? "Failed: " + failedWhy(failure) : entrant.perQuestion ? "Not measured" : "Its published dataset holds no figure for each " + trial.unit + " of this run";
      td.setAttribute("aria-label", td.title);
    }
    row.append(td);
  });
  const rows = [row];
  if (open) {
    const extra = element("tr", undefined, "query-detail-row"),
      detail = element("td", undefined, "query-detail-cell");
    detail.colSpan = columns.length + 1;
    detail.append(questionDetail(trial, entrants, question));
    extra.append(detail);
    rows.push(extra);
  }
  return rows;
}

function scoreCell(row) {
  const td = element("td", undefined, "result-cell");
  if (!row) {
    td.textContent = "–";
    td.title = "Not ranked: its file does not hold a figure for every one of these";
    td.setAttribute("aria-label", "Not ranked");
    return td;
  }
  td.append(times(row.ratio));
  td.title = String(row.ratio);
  return td;
}

/** An engine that did not answer every question of a row that sums some up: how many it failed or was not asked, and its mean over the rest with their number. */
function partCell(trial, { of, answered, failed, unasked, value }) {
  const td = element("td", undefined, "result-cell part-cell");
  const state = element("span", failed ? "failed " + failed + " of " + of : "not asked " + unasked + " of " + of, "cell-state");
  td.dataset.state = failed ? "failed" : "unasked";
  td.append(state);
  if (failed && unasked) td.append(element("span", "not asked " + unasked, "cell-under"));
  td.append(element("span", answered ? reading(value, "ms") + " over " + answered : "none answered", "cell-under"));
  td.title = "Not ranked: it did not answer all " + of + " " + trial.units + (answered ? ". Its mean over the " + answered + " it answered is " + value + " ms" : "");
  return td;
}

/** The same of an engine whose load did not complete, in the row over the whole set. */
function unloadedCell(trial, entrant) {
  const td = element("td", undefined, "result-cell part-cell");
  td.dataset.state = "failed";
  td.append(element("span", flagText(trial, entrant), "cell-state"), element("span", "nothing asked", "cell-under"));
  td.title = "Not ranked: its load did not complete, in " + attemptsWord(entrant) + ", so it has no table to ask";
  return td;
}

export function renderQueries(view) {
  const { trial, entrants, attempt, redraw } = view;
  const columns = columned(entrants);
  // One column of figures is neither first nor last, whether the test holds one engine or the set was asked of one.
  const lone = trial.lone || asked(entrants).length < 2;
  const head = element("tr");
  head.append(
    heading(trial.unit),
    ...columns.map((entrant) => {
      const th = element("th");
      th.scope = "col";
      th.append(engineLabel(entrant, true));
      return th;
    }),
  );
  byId("group-head").replaceChildren(head);

  const body = document.createDocumentFragment();
  const overall = queryStandings(trial, columns, attempt);
  const standing = new Map(overall.rows.map((row) => [row.entrant.id, row]));
  const summary = element("tr", undefined, "summary-row");
  const all = element("th", "all " + countOf(trial), "query-cell");
  all.scope = "row";
  summary.append(all);
  for (const entrant of columns) {
    const row = standing.get(entrant.id);
    if (entrant.unloaded) {
      summary.append(unloadedCell(trial, entrant));
      continue;
    }
    if (!row && entrant.part) {
      summary.append(partCell(trial, answeredOf(trial, entrant, trial.questions, attempt)));
      continue;
    }
    // In a test of one engine its mean stands alone: no ratio and no place.
    const td = row && lone ? element("td", reading(row.value, "ms"), "result-cell") : scoreCell(row);
    if (row && lone) td.title = row.value + " ms";
    else if (row) td.append(element("span", "#" + row.rank, "cell-ratio"), element("span", reading(row.value, "ms"), "cell-under"));
    summary.append(td);
  }
  if (columns.length) body.append(summary);

  for (const family of trial.families) {
    const questions = trial.questions.filter((q) => q.family === family);
    const id = trial.id + ":" + family;
    const open = openGroups.has(id);
    // By the test's own score: the capped ratios on Hippodrome, the family's geometric mean on the hard corpus.
    const places = new Map(queryStandings(trial, columns, attempt, questions, family).rows.map((place) => [place.entrant.id, place]));
    const row = element("tr", undefined, "group-row");
    const cell = element("th", undefined, "query-cell");
    cell.scope = "row";
    const toggle = element("button", undefined, "group-toggle");
    toggle.type = "button";
    toggle.id = "group-" + family;
    toggle.setAttribute("aria-expanded", String(open));
    const caret = element("span", open ? "▾" : "▸", "caret");
    caret.setAttribute("aria-hidden", "true");
    toggle.append(caret, element("span", familyNames[family].toLowerCase(), "group-name"), element("span", String(questions.length), "group-count"), element("span", "queries", "group-unit"));
    toggle.addEventListener("click", () => {
      if (openGroups.has(id)) openGroups.delete(id);
      else openGroups.add(id);
      redraw();
      byId("group-" + family)?.focus({ preventScroll: true });
    });
    cell.append(toggle);
    row.append(
      cell,
      ...columns.map((entrant) => {
        if (entrant.unloaded) return element("td", unaskedWord(entrant), "result-cell dim");
        const place = places.get(entrant.id);
        const held = place || !entrant.part ? null : answeredOf(trial, entrant, questions, attempt, family);
        if (held?.failed || held?.unasked) return partCell(trial, held);
        if (trial.scoring === "capped" || !place) return scoreCell(place ? { ratio: place.ratio } : null);
        // A geometric mean is a figure of its own: shown under its ratio, or alone where there is one column.
        const td = lone ? element("td", reading(place.value, "ms"), "result-cell") : scoreCell(place);
        if (lone) td.title = place.value + " ms";
        else td.append(element("span", reading(place.value, "ms"), "cell-under"));
        return td;
      }),
    );
    body.append(row);
    if (open) for (const question of questions) body.append(...questionRows(view, question));
  }
  if (!trial.families.length) for (const question of trial.questions) body.append(...questionRows(view, question));
  byId("group-results").replaceChildren(body);

  const count = countOf(trial) + (trial.families.length ? " in " + trial.families.length + " groups" : "");
  const rows = trial.families.length && trial.scoring !== "capped" ? "summary and group rows" : "summary row";
  byId("queries-heading").textContent = trial.unit === "operation" ? "Operations" : "Queries";
  byId("explorer-link").textContent = (trial.unit === "operation" ? "Operation" : "Query") + " explorer →";
  byId("group-lede").textContent = trial.unrun
    ? count + ". Not yet run at " + rowsWord(trial.rows) + " rows."
    : count + ". " + (attempt === "cold" ? "Cold" : "Warm") + (lone ? " latency of each." : " latency relative to the fastest engine.") +
      (trial.scoring === "capped"
        ? " The summary and group rows score each engine query by query."
        : lone ? " The " + rows + (rows.includes("and") ? " are geometric means." : " is their geometric mean.") : " The " + rows + (rows.includes("and") ? " compare" : " compares") + " geometric means.");
  byId("group-results").closest(".table-block").querySelector(".legend").hidden = lone;
  // One not yet asked the set has no figure there to mark, and a set nobody has been asked has none at all.
  renderMarks("group-marks", trial.unrun ? [] : columns);
  if (trial.unrun) return setCallouts("group-note", notYetRun(trial, entrants));
  // Only what changes how a figure of the table is read. The rule, who asked and why a question was not asked are in the methodology.
  const next = columns.find((entrant) => entrant.id === "siglake-next"),
    beside = ownNote(next, attempt),
    partial = unrankedOrder(columns.filter((entrant) => entrant.part));
  const lists = element("div", undefined, "flagged");
  lists.append(...partial.map((entrant) => unansweredList(trial, entrant, "table")));
  setCallouts("group-note", [
    beside && leading(next.full + ": " + beside.line + ".", "The whole note", "beside"),
    partial.length && ["A flagged engine's mean, where it has one, is over the " + trial.units + " it answered. Those it did not:", lists],
    ...(attempt === "warm" ? warmCaveats(trial, columns) : []),
    ...columns.filter((entrant) => !entrant.perQuestion).map((entrant) => entrant.full + ": its published dataset holds the geometric means for this run and no figure for each " + trial.unit + ", so those cells are empty."),
    ...notYetRun(trial, entrants, true),
    ...loneNote(trial),
  ]);
}

// ---------------------------------------------------------- ingestion, storage

function metricTable(headId, bodyId, view, ranked, columns, reason, unranked = []) {
  const head = element("tr");
  const number = heading("#");
  number.className = "rank-head";
  head.append(number, heading("engine"), ...columns.map((column) => heading(column.label, column.numeric)), fill("th"));
  byId(headId).replaceChildren(head);
  // Where one engine has the measure there is no place to give and nothing to be so many times.
  const lone = view.trial.lone || ranked.rows.length < 2;
  columns = columns.filter((column) => !(lone && column.versus));
  const line = (entrant, row) => {
    const tr = element("tr");
    tr.dataset.engine = entrant.id;
    const place = element("td", undefined, "rank-cell");
    const badge = element("span", row && !lone ? String(row.rank) : "–", "rank");
    if (row?.rank === 1 && !lone) badge.dataset.leader = "true";
    place.append(badge);
    const name = element("th", undefined, "query-cell");
    name.scope = "row";
    name.append(engineLabel(entrant));
    tr.append(place, name);
    return tr;
  };
  // An engine whose load the test does not rank stands after the ranked ones, with its figures and nothing worked from them.
  const apart = unranked.map((entrant) => ({ entrant: withApart(entrant), apart: true }));
  const rows = [...ranked.rows, ...apart].map((row) => {
    const tr = line(row.entrant, row.apart ? null : row);
    for (const column of columns) {
      const td = element("td", undefined, "metric-cell");
      if (column.numeric) td.dataset.numeric = "true";
      const [text, exact] = row.apart && column.versus ? ["not ranked", "Its table was made on " + loadMachine(row.entrant)] : column.render(row);
      td.textContent = text;
      if (exact !== undefined && exact !== null) td.title = String(exact);
      else if (text === "–") {
        td.title = "Not in its file";
        td.setAttribute("aria-label", "Not in its file");
      }
      tr.append(td);
    }
    tr.append(fill("td"));
    return tr;
  });
  const absent = ranked.without.filter((entrant) => !unranked.includes(entrant)).map((entrant) => [entrant, typeof reason === "function" ? reason(entrant) : reason]).map(([entrant, why]) => {
    const tr = line(entrant, null);
    tr.dataset.missing = "true";
    const td = element("td", undefined, "metric-cell");
    if (entrant.unloaded) td.append(flag(view.trial, entrant), " " + why);
    else td.textContent = why;
    td.colSpan = columns.length;
    tr.append(td, fill("td"));
    return tr;
  });
  byId(bodyId).replaceChildren(...rows, ...absent);
}

/** The moment each engine's load time ends, as its file has it, and the same in two to five words. A moment without a short form here has none: the table then leaves its cell empty. */
const endsAt = (entrant) => entrant.own?.load.until ?? entrant.run?.load.until ?? entrant.loaded?.until ?? null;
export const endsShort = {
  "its table was at rest, after its last merge": "table at rest",
  "every row was committed and no merge of rows just written was under way": "committed, no new-row merge running",
  "its last merge had ended": "last merge ended",
  "its shards were merged and their snapshot on S3 was mounted and counted": "snapshot mounted",
  "its snapshot on S3 was mounted and answered": "snapshot mounted",
  "its one sorted Parquet file was on S3": "file on S3",
  "its one sorted Parquet file was complete on S3": "file on S3",
  "every row could be searched": "every row searchable",
  "the last of its inserts ended": "last insert ended",
  "its ingester held no chunk, after a flush at the end of the sending": "ingester flushed",
};

export function renderIngest(view) {
  const { trial, entrants } = view;
  const ranked = rankBy(entrants, (entrant) => entrant.whole.load_wall);
  const whole = (key, digits) => (row) => [finite(row.entrant.whole[key]) ? decimal(row.entrant.whole[key], digits) : "–", row.entrant.whole[key]];
  const until = ({ entrant }) => [endsShort[endsAt(entrant)] ?? "–", endsAt(entrant) && "Timed until " + endsAt(entrant)];
  metricTable("ingest-head", "ingest-results", view, ranked, [
    { label: "rows per second", numeric: true, render: whole("throughput", 0) },
    { label: "MiB/s", numeric: true, render: whole("mib_per_s", 0) },
    { label: "load time", numeric: true, render: ({ entrant: { whole } }) => [reading(whole.load_wall, "s"), whole.load_wall + " s"] },
    { label: "timed until", render: until },
    { label: "engine CPU", numeric: true, render: (row) => [reading(row.entrant.whole.engine_cpu, "CPU-h"), finite(row.entrant.whole.engine_cpu) ? row.entrant.whole.engine_cpu + " CPU-s" : null] },
    { label: rankedFastest("vs fastest", entrants), numeric: true, versus: true, render: (row) => [times(row.ratio), row.ratio] },
  ], (entrant) => (entrant.unloaded ? "in " + attemptsWord(entrant) + ": no rate and no load time" : "no load figures in its file"), ranked.without.filter((entrant) => entrant.apart));
  byId("ingest-lede").textContent =
    "Rows per second from the start of each load to the moment under “timed until”; MiB/s is the same rate as uncompressed OTLP protobuf (" + decimal(trial.perRow, 1) + " bytes a row).";
  // Only what changes how a figure of the table is read, a line each. The whole of it is in the methodology.
  const callouts = [];
  const next = entrants.find((entrant) => entrant.id === "siglake-next"),
    given = new Set(entrants.map((entrant) => (entrant.run ?? entrant.unloaded)?.load.input.what).filter(Boolean));
  // The published files do not say what each engine was given, so for their test the line goes by the test's id.
  if (trial.id === "hippodrome-1b" && next && entrants.length > 1)
    callouts.push(leading("The loads are not the same work: Siglake's requests were made before its load began, and the other engines' times include their reading of the Parquet file.", "How each was loaded", "ingestion"));
  if (given.size > 1 || (next && given.size)) callouts.push(leading("The loads are not the same work: the engines were given the rows in different forms.", "What each was given", "ingestion"));
  if (next) {
    const beside = ownNote(next, "load"),
      rest = next.own.load.at_rest;
    const said = [
      beside ? next.full + ": " + beside.line + "." : "",
      rest
        ? (beside ? "Its" : next.full + "'s") + " time is not the end of merging: its table was at rest " + reading(rest.seconds, "s") + " after the first request (" + reading(rest.rows_per_s, "rows/s") + ", " + reading((rest.rows_per_s * trial.perRow) / (1 << 20), "MiB/s") + "), and engine CPU is to then."
        : "",
    ].filter(Boolean).join(" ");
    if (said) callouts.push(leading(said, "How it was timed", "ingestion"));
  }
  const apart = entrants.filter((entrant) => entrant.apart);
  if (apart.length)
    callouts.push(leading((apart.length === 1 ? "The load of " : "The loads of ") + sentenceList(apart.map((entrant) => entrant.name)) + (apart.length === 1 ? " is not ranked: its table was" : " are not ranked: their tables were") + " made on other hardware.", "What differed", "marks"));
  setCallouts("ingest-note", callouts);
  renderMarks("ingest-marks", entrants);
}

/** A count with its word: one merge, two merges. */
const counted = (value, word, many) => decimal(value, 0) + " " + (value === 1 ? word : many);

/** What was timed of the release's load, what its server still had to do then, and what its own note says beside the time. */
function ownLoad(trial, next) {
  const { load } = next.own,
    beside = ownNote(next, "load");
  const lines = [
    "Rows sent as OTLP by a load generator on the same machine, in requests made from the test's Parquet files before the load, and making them is not in the time.",
    "Timed from the first request until " + load.until + ", " + reading(load.seconds, "s") + " in." +
      (!load.merges_due ? "" : load.merges_due.seconds < load.seconds - 0.001
        ? " Every row was committed and no merge was under way at " + reading(load.merges_due.seconds, "s") + "; the rest is its server's own wait for the table to go quiet and the merging of what was left."
        : " Its last merge was one of rows just written, and nothing was left to merge after it."),
    "While sending it acknowledged " + reading(load.acknowledged_rows_per_s, "rows/s") + " (" + reading(load.acknowledged_mib_per_s, "MiB/s") + "), each request synced to its write-ahead log first.",
  ];
  if (load.at_rest) {
    // What the server merges once a table is quiet. Its own waits before that are in the time, and what the run then watched is not.
    // Merges of older files and folds of late rows share their places, and the count of those at work, and of the rows that wait, is of both.
    // A fold that ended after the time shown may only have been waiting then, so of folds it is said that they were not over.
    const { left, after } = load;
    const going = !after.folds ? "Merges of older files were still going on" : (after.old_merges ? "Merges of older files and folds" : "Folds") + " of late rows were not over";
    const due = (more) => (after.folds ? decimal(left.rows_due, 0) + more + " rows waited for one." : "merges of " + decimal(left.rows_due, 0) + more + " rows were due.");
    const did = [
      after.old_merges && counted(after.old_merges, "merge of older files", "merges of older files"),
      after.folds && counted(after.folds, "fold", "folds") + " that put " + decimal(after.fold_rows, 0) + " late rows into their days",
      after.merges && counted(after.merges, "other merge", "other merges"),
    ].filter(Boolean);
    lines.push(
      "The time shown is not the end of all merging. " +
        (left.old_merges_at_work
          ? going + ": " + counted(left.old_merges_at_work, "was", "were") + " at work on " + decimal(left.rows_at_work, 0) + " rows, and " + (left.rows_due ? due(" more") : "no more were due.")
          : "No merge of older files" + (after.folds ? " and no fold of late rows" : "") + " was at work then, and " + (left.rows_due ? due("") : "none was due.")),
      "The server went on for " + reading(load.at_rest.seconds - load.seconds, "s") + " more, its own wait for the table to go quiet included" +
        (did.length ? ", on " + did.slice(0, -1).join(", ") + (did.length > 2 ? "," : "") + (did.length > 1 ? " and " : "") + did.at(-1) : "") + ".",
      "The table was at rest " + reading(load.at_rest.seconds, "s") + " after the first request, which is " + reading(load.at_rest.rows_per_s, "rows/s") + " (" +
        reading((load.at_rest.rows_per_s * trial.perRow) / (1 << 20), "MiB/s") + "). The engine CPU shown is to that moment.",
    );
  }
  if (beside) lines.push(stepAway([trial.id, next.id, "load"].join(":"), sentence(beside.line) + ".", paragraphs(beside.text), "account"));
  return block(next.full, lines);
}

/** One engine's own load, from its record: what it was given, how it was loaded, what was timed and what came after. */
function runLoad(entrant) {
  const { load, stored, setup } = entrant.run;
  const phases = load.phases ?? {};
  // What the records' own account says of the engines it describes. Another engine has what its record alone says.
  const files = decimal(load.input.files, 0) + " Parquet files";
  let how = "";
  if (entrant.id === "clickhouse") how = "Its adapter inserted the corpus's " + files + ", then waited for merges to end and for " + decimal(load.quiet_seconds, 0) + " quiet seconds.";
  else if (entrant.id === "duckdb")
    how = "Its adapter's load is one sorted copy of the corpus's " + files + " into " + (stored.units.count === 1 ? "one Parquet file" : decimal(stored.units.count, 0) + " Parquet files") + " on S3" +
      (setup.settings?.sort_by ? ", sorted by " + setup.settings.sort_by : "") + ", which can be asked when it is complete.";
  else if (entrant.id === "opensearch")
    how =
      "Its adapter's loader sent the rows of the corpus's " + files + " through the bulk API, its " + (finite(setup.shards) ? decimal(setup.shards, 0) + " " : "") + "shards were merged to one segment each, and a snapshot was written to S3 and mounted as a searchable snapshot" +
      (finite(phases.ingest_until) && finite(phases.force_merge_until) ? " (rows all sent after " + reading(phases.ingest_until, "s") + ", merge ended at " + reading(phases.force_merge_until, "s") + ")" : "") + ".";
  else if (entrant.id === "loki") how = "Every request was sent once.";
  return block(entrant.name, [
    "Given " + load.input.what + ".",
    how,
    "Timed until " + load.until + ", " + reading(load.seconds, "s") + " in: " + reading(load.input.mib_per_s, "MiB/s") + " of the Parquet files as stored." +
      (load.settled_seconds > load.seconds ? " Settled, the quiet wait included, at " + reading(load.settled_seconds, "s") + "." : ""),
    entrant.apart ? "The load ran on " + loadMachine(entrant) + ", other hardware than the test's, so it is not ranked." : "",
  ]);
}

/** When each load beside the published field is taken to have ended, and what of its recorded time is not in the time shown. */
function fieldLoads(loaded) {
  return wordTable(
    ["Engine", "Its time ends when", "Time shown", "Settle check taken out", "Recorded with it"],
    loaded.map((entrant) => [
      entrant.name + (entrant.ours ? ", a Lake Trials run" : ""), entrant.loaded.until, decimal(entrant.whole.load_wall, 1) + " s",
      ...(entrant.loaded.settle_check > 0 ? [decimal(entrant.loaded.settle_check, 0) + " s", decimal(entrant.loaded.recorded, 0) + " s"] : ["none recorded", "–"]),
    ]),
  );
}

/** What the page's HTML calls the part of the methodology that renderLoads fills. */
const loadsTitle = "“Ingestion: how each load was timed”";

/** The methodology's part on ingestion: how each load was timed, an engine at a time, the release first. */
export function renderLoads(view) {
  const { trial, entrants } = view;
  const next = entrants.find((entrant) => entrant.id === "siglake-next"),
    runs = entrants.filter((entrant) => entrant.run),
    loaded = entrants.filter((entrant) => entrant.loaded);
  const said = [
    element(
      "p",
      "Rows per second from the start of each engine's load until the moment its block below names, and the engine CPU where its file holds it. The loads are each engine's own and are not the same work. " +
        "MiB/s is the same rate over the same rows as uncompressed OTLP protobuf (" + decimal(trial.perRow, 1) + " bytes a row), so both columns give the same ratios.",
    ),
  ];
  if (next) said.push(ownLoad(trial, next));
  if (loaded.length) {
    const more = element("p", "How the published engines were loaded, and why the settle check is taken out, is under ");
    more.append(methodLink("The Hippodrome field", "hippodrome"), ".");
    said.push(block(loaded.some((entrant) => !entrant.ours) ? "The engines beside it" : "The other engine", [fieldLoads(loaded), more]));
  }
  for (const { name } of oursOf(entrants)) said.push(block(name + ", a Lake Trials run", ["Loaded by SearchBench's Quickwit adapter and its client with the settings of the published Datadog BYOC column but for the two its mark names, and timed until its last merge had ended. The adapter's 180 s of settle check after it is taken out, as for the published columns."]));
  said.push(...runs.map(runLoad));
  for (const entrant of entrants.filter((entrant) => entrant.unloaded)) {
    const { load } = entrant.unloaded;
    said.push(block(entrant.name, [
      "Its load did not complete, in " + attemptsWord(entrant) + ". It was given " + load.input.what + ": " + decimal(load.input.files, 0) + (load.input.files === 1 ? " file, " : " files, ") + reading(load.input.bytes, "bytes") + "." + temporaryFiles(entrant),
      attemptList(entrant),
    ]));
  }
  if (runs.length) said.push(element("p", "The records of the Lake Trials runs hold no engine CPU for the load."));
  byId("method-loads").replaceChildren(...said);
}

export function renderStorage(view) {
  const { trial, entrants } = view;
  const ranked = rankBy(entrants, (entrant) => entrant.whole.live_bytes);
  metricTable("storage-head", "storage-results", view, ranked, [
    { label: "total size", numeric: true, render: ({ entrant: { whole } }) => [reading(whole.live_bytes, "bytes"), whole.live_bytes + " bytes"] },
    { label: "stored as", render: (row) => [unitsText(row.entrant) || "–", unitsText(row.entrant) || null] },
    { label: "bytes per row", numeric: true, render: (row) => [finite(row.entrant.whole.bytes_per_row) ? decimal(row.entrant.whole.bytes_per_row, 1) : "–", row.entrant.whole.bytes_per_row] },
    { label: "vs smallest", numeric: true, versus: true, render: (row) => [times(row.ratio), row.ratio] },
  ], (entrant) => (entrant.unloaded ? "in " + attemptsWord(entrant) + ": no table, so no stored size" : "no stored size in its file"));
  byId("storage-lede").textContent = "Bytes each engine keeps on S3 once loaded, data plus index, in its own units.";
  const notes = [];
  const next = entrants.find((entrant) => entrant.id === "siglake-next");
  if (next)
    notes.push(
      next.full + ": " + decimal(next.own.stored.data_bytes_per_row, 1) + " bytes a row of data and " + decimal(next.own.stored.index_bytes_per_row, 1) +
        " of index. Its dataset states bytes per row, and the total is that figure times the rows.",
    );
  if (trial.field) notes.push("ClickHouse reports parts and OpenSearch reports shards. Their published results omit an S3 object count.");
  const runs = entrants.filter((entrant) => entrant.run);
  if (runs.length) notes.push(sentenceList(runs.map((entrant) => entrant.name)) + ": live bytes by each engine's own count after its load, in its own units.");
  for (const entrant of runs) {
    const kept = entrant.run.stored;
    if (finite(kept.physical_bytes) && finite(kept.after_queries.bytes) && kept.physical_bytes !== kept.after_queries.bytes)
      notes.push(entrant.name + ": its prefix on S3 held " + reading(kept.physical_bytes, "bytes") + " after the load and " + reading(kept.after_queries.bytes, "bytes") + " after the timed run.");
  }
  setNotes("storage-note", notes);
  renderMarks("storage-marks", entrants);
}

// ----------------------------------------------------------------------- cost

function mean(trial, entrant, key) {
  const values = trial.questions.map((q) => entrant.query(q)?.[key]);
  return values.every(finite) ? values.reduce((sum, value) => sum + value, 0) / values.length : null;
}

function costCell(value, detail, why) {
  const td = element("td", undefined, "metric-cell cost-cell");
  if (finite(value)) {
    const price = element("strong", reading(value, "USD"));
    price.title = "$" + value;
    td.append(price);
  } else {
    td.dataset.missing = "true";
    td.append(element("strong", "–"));
    td.title = why;
    td.setAttribute("aria-label", why);
  }
  td.append(element("span", finite(value) ? detail : why, "cell-breakdown"));
  return td;
}

/** Draws the cost table and returns the engines whose every cost component is held. */
export function renderCost(view) {
  const { trial, entrants } = view;
  const model = trial.costModel;
  byId("cost-body").hidden = !model;
  if (!model) {
    byId("cost-lede").textContent =
      "The cost model prices each engine's CPU time for the load, its stored bytes and its searches' latency and object requests. " +
      (trial.lone
        ? "This test holds one engine, so no cost is compared for it."
        : "No record of another engine in this test holds the engine CPU of its load, so no cost is compared for it.");
    return [];
  }
  byId("cost-lede").textContent =
    "A model of the on-demand AWS cost of loading " + rowsWord(trial.rows) + " log rows, keeping them on S3 for a month and running cold searches on them: machine time, storage and GET requests only, priced from the runs above. It is a model of these runs and not an invoice.";
  const head = element("tr");
  head.append(heading(rowsWord(trial.rows) + " rows, on S3"), heading("ingestion"), heading("storage, 1 month"), heading("1,000 cold searches"), fill("th"));
  byId("cost-head").replaceChildren(head);
  byId("cost-results").replaceChildren(
    ...entrants.map((entrant) => {
      const tr = element("tr"),
        name = element("th", undefined, "query-cell");
      name.scope = "row";
      name.append(engineLabel(entrant));
      const whole = entrant.whole;
      const ms = mean(trial, entrant, "cold_ms"),
        gets = mean(trial, entrant, "cold_gets");
      tr.append(
        name,
        costCell(whole.ingest_cost, reading(whole.engine_cpu, "CPU-h"), "no engine CPU in its file"),
        costCell(whole.live_cost, reading(whole.live_bytes, "bytes"), "no stored size in its file"),
        costCell(whole.search_cost, reading(ms, "ms") + " · " + (finite(gets) ? decimal(gets, gets < 100 ? 1 : 0) : "–") + " GETs a search", entrant.part ? "failed " + entrant.failures.length + ", so no mean over every " + trial.unit : "no cold request counts in its dataset"),
        fill("td"),
      );
      return tr;
    }),
  );
  const drawn = entrants.filter((entrant) => ["ingest_cost", "live_cost", "search_cost"].every((key) => finite(entrant.whole[key])));
  // One that failed a question has no mean over them all to price a search on; one whose reads were not counted has no requests to price.
  const [failed, left] = [true, false].map((some) => entrants.filter((entrant) => !drawn.includes(entrant) && Boolean(entrant.failures?.length) === some).map((entrant) => entrant.full));
  byId("cost-note").textContent =
    "Ingestion and a month of S3 Standard storage, plus the searches: each search costs its mean cold latency in machine time and its mean cold GET requests. Both axes are logarithmic, so a line stays flat while the fixed cost dominates and bends up as searches add to it." +
    (left.length ? " " + sentenceList(left) + (left.length === 1 ? " is" : " are") + " not drawn: a search cannot be priced without its object requests." : "") +
    (failed.length ? " " + sentenceList(failed) + (failed.length === 1 ? " is" : " are") + " not drawn: a search is priced on the mean over every question, and " + (failed.length === 1 ? "it failed some." : "they failed some.") : "");
  return drawn;
}

// ------------------------------------------------------------------ run facts

function facts(target, items) {
  target.replaceChildren(
    ...items.map(([term, lines]) => {
      const row = element("div", undefined, "method-item"),
        text = element("dd", undefined, "method-text");
      text.append(...lines.filter(Boolean).map((line) => (typeof line === "string" ? element("span", line) : line)));
      row.append(element("dt", term, "method-term"), text);
      return row;
    }),
  );
}

/** How many of the questions both answered it was faster on, and which ones it was not. */
function ahead(trial, next, peer, attempt) {
  const key = attempt + "_ms";
  const pairs = trial.questions.filter((q) => next.query(q)?.[key] > 0 && peer.query(q)?.[key] > 0);
  const behind = pairs.filter((q) => next.query(q)[key] >= peer.query(q)[key]);
  return { attempt, of: pairs.length, faster: pairs.length - behind.length, behind };
}

/** One line against another engine, and the questions it was not faster on one step away. What the other did not answer is in the table. */
function against(trial, next, peer) {
  const both = ["cold", "warm"].map((attempt) => ahead(trial, next, peer, attempt)).filter(({ of }) => of);
  if (!both.length) return peer.part ? ["No " + trial.unit + " that both answered."] : [];
  const said = both.map(({ attempt, of, faster }, index) =>
    attempt + (index ? " " : " faster on ") + faster + " of " + of + (of < trial.questions.length && of !== both[index - 1]?.of ? " both answered" : ""));
  const lines = [sentence(said.join(", ")) + "." + (!readsOwnDisk(trial, peer) ? "" : (peer.run ? " " : " By its publisher's account ") + peer.label + "'s warm requests read the node's disk.")];
  const slower = both.filter(({ behind }) => behind.length);
  if (!slower.length) return lines;
  const list = element("ul", undefined, "unanswered");
  list.append(...slower.map(({ attempt, behind }) => {
    const line = element("li");
    line.append(element("strong", sentence(attempt) + ": "), ...questionLinks(behind));
    return line;
  }));
  return [...lines, folded(trial, peer, "ahead", "Not faster: " + slower.map(({ attempt, behind }) => behind.length + " " + attempt).join(", "), list)];
}

/** What only the new Siglake was measured for. Shown apart, never ranked. */
export function renderOwnFacts(view) {
  const { trial, entrants } = view;
  const next = entrants.find((entrant) => entrant.id === "siglake-next");
  byId("own-block").hidden = !next;
  if (!next) return;
  const own = next.own,
    count = countOf(trial);
  if (next.pending) {
    // A set of questions it has not been asked at these rows: said, and nothing shown in a figure's place.
    const first = trial.sets.find((set) => set.first);
    byId("own-label").textContent = next.full + " in this test · " + count;
    return facts(byId("own-facts"), [["Not yet run", [
      next.full + " has not yet been asked these " + count + " at " + rowsWord(trial.rows) + " rows. Its ingestion and storage figures on this page are of the table its " + first.count + " " + first.units + " were asked of.",
    ]]]);
  }
  byId("own-label").textContent = next.full + " in this test · " + own.measured;
  const items = [
    ["Fully cached", [reading((next.part ?? own.latency).cached_ms, "ms") + " geometric mean" + (next.part ? " over the " + next.part.questions + " of the " + count + " it answered," : "") + " with every cache its reader keeps by default; no other engine was measured so."]],
    ["Answers", [own.checked.matching + " of " + own.checked.questions + " first answers match the reference in each of " + own.turns + " rounds."]],
  ];
  for (const peer of columned(entrants).filter((entrant) => entrant !== next)) {
    if (peer.unloaded) {
      items.push(["Against " + peer.name, ["Its load did not complete, so nothing was asked of it."]]);
      continue;
    }
    const said = against(trial, next, peer);
    if (said.length) items.push(["Against " + peer.name, said]);
  }
  const reads = own.object_reads;
  if (reads && finite(reads.cold_gets))
    items.push(["Asked of the store", [
      "Cold " + reading(reads.cold_gets, "GETs") + " and " + reading(reads.cold_bytes, "bytes") + " over the " + count + ", warm " + reading(reads.warm_gets, "GETs") + " and " + reading(reads.warm_bytes, "bytes") + ".",
    ]]);
  else if (reads && finite(reads.warm_gets))
    items.push(["Asked of the store", [
      "Warm " + reading(reads.warm_gets, "GETs") + " and " + reading(reads.warm_bytes, "bytes") + " over the " + count + ". Its dataset holds no cold request counts for this run.",
    ]]);
  facts(byId("own-facts"), items);
}

// ---------------------------------------------------------------- methodology

function runLine(entrant, text) {
  const line = element("span", undefined, "run-line");
  line.dataset.engine = entrant.id;
  line.append(element("span", undefined, "swatch"), element("span", entrant.name, "run-name"), element("span", text, "dim"));
  return line;
}

/** What differed in how a record was made: a table where the file has it setting by setting, a list where it has steps, and else the record's words. */
function differed({ differs, stated = {} }) {
  const said = (lines) => lines.map((line) => element("p", line));
  const settings = Object.entries(stated.settings ?? {});
  if (settings.length) {
    const [then, now] = "there" in settings[0][1] ? ["there", "here"] : ["earlier", "now"];
    return [wordTable(["Setting", sentence(then), sentence(now)], settings.map(([name, values]) => [name, values[then], values[now]])), ...said(differs.slice(settings.length))];
  }
  const apart = (stated.differences ?? []).map((text) => /^(.+?): here (.+), in the adapter (.+)$/.exec(text)?.slice(1));
  if (apart.length && apart.every(Boolean)) return [...said(differs.slice(0, 1)), wordTable(["Setting", "Here", "In the adapter"], apart), ...said(differs.slice(2))];
  const steps = stated.steps_by_hand ?? [];
  return differs.flatMap((line) => {
    const listed = steps.join("; ") + ".";
    if (!steps.length || !line.endsWith(": " + listed)) return paragraphs(line);
    const list = element("ol", undefined, "steps");
    list.append(...steps.map((step) => element("li", step)));
    return [element("p", line.slice(0, -listed.length - 1)), list];
  });
}

/** A marked record, closed: each mark in its few words, and behind them as the record states it, with what differed, why, how to read its figures and where the earlier attempt's evidence is. */
function markedRecord(trial, entrant) {
  const { marks } = entrant;
  const body = marks.map((mark) => {
    const { why, means, reading: read, earlier_attempt: earlier } = mark;
    const box = element("div", undefined, "mark-record");
    if (marks.length > 1) box.append(element("strong", sentence(mark.line) + "."));
    const list = element("dl", undefined, "method");
    const items = [["What differed", differed(mark)], ["Why", paragraphs(why)], ...(means ? [["What it means", paragraphs(means)]] : []), ["Reading its figures", paragraphs(read)]];
    if (earlier) {
      const link = element("a", earlier.file),
        record = element("p", "Its record: ");
      link.href = recordsUrl + earlier.file;
      record.append(link, ".");
      items.push(["The earlier attempt", [
        element("p", "A load of " + rowsWord(earlier.rows) + " rows on " + earlier.machine + ", " + longDate(earlier.collected) + ", which did not complete." + (earlier.temporary_directory ? " Its temporary files were on " + earlier.temporary_directory + "." : "")),
        ...earlier.attempts.map((attempt) => element("p", attemptText(attempt))),
        record,
      ]]);
    }
    facts(list, items);
    box.append(list);
    return box;
  });
  return stepAway([trial.id, entrant.id, "mark"].join(":"), [element("strong", entrant.name), ...marks.map((mark) => element("span", mark.line, "mark-line"))], body, "account");
}

/** The methodology's part on the marked records, which a test without one does not have. */
export function renderMarked(view) {
  const { trial, entrants } = view;
  const marked = entrants.filter((entrant) => entrant.marks.length);
  byId("method-marked").replaceChildren(...marked.map((entrant) => markedRecord(trial, entrant)));
  for (const id of ["method-marks", "marks-link"]) byId(id).hidden = !marked.length;
}

/** What is said of the release's own means beside the records these replaced: each note of the set on the page, closed behind its line. */
export function renderBeside(view) {
  const next = view.entrants.find((entrant) => entrant.id === "siglake-next");
  byId("method-notes").replaceChildren(
    ...["cold", "warm"].flatMap((attempt) => {
      const note = ownNote(next, attempt);
      return note ? [stepAway([view.trial.id, view.trial.set, "note", attempt].join(":"), "This test: " + note.line, paragraphs(note.text), "account")] : [];
    }),
  );
}

/** Whose figures the published ones are, and what this page takes out of them. */
function publishedAre(entrants) {
  const published = entrants.filter((entrant) => entrant.loaded && !entrant.ours),
    checks = published.map((entrant) => entrant.loaded.settle_check).filter((seconds) => seconds > 0);
  if (!published.length) return "";
  const check = new Set(checks).size === 1 ? "a " + decimal(checks[0], 0) + "-second settle check" : "a settle check";
  return "The published engines' figures are their publisher's own" + (checks.length ? ", less " + check + " in " + (["one", "two", "three", "four"][checks.length - 1] ?? checks.length) + (checks.length === 1 ? " load time" : " load times") : "") + ".";
}

/** What the tables of the loads that are not ranked were made on, as their marks have it. */
function loadedApart(apart, machine) {
  const marked = (kind) => (entrant) => entrant.marks.some((mark) => mark.kind === kind),
    names = (list) => sentenceList(list.map((entrant) => entrant.name)) + (list.length === 1 ? " was" : " were") + " loaded";
  const disk = apart.filter(marked("load_disk_added")),
    other = apart.filter((entrant) => !disk.includes(entrant));
  const larger = other.every((entrant) => entrant.marks.some((mark) => /a larger machine/.test(mark.line))) ? "a larger one" : "another one";
  const said = [
    disk.length ? names(disk) + " with a disk added to " + machine : "",
    other.length ? (disk.length ? sentenceList(other.map((entrant) => entrant.name)) : names(other)) + " on " + larger : "",
  ].filter(Boolean);
  return said.length ? " " + said.join(", and ") + "." : "";
}

/** How a test was run, at a glance: the main view has this and no more of the method, and the methodology begins with it. */
export function renderGlance(view, target) {
  const { trial, entrants } = view;
  const count = countOf(trial),
    some = (list) => sentenceList(list.map((entrant) => entrant.name));
  const machines = new Map();
  for (const entrant of entrants) {
    const machine = entrant.machine.split(" · ")[0];
    machines.set(machine, [...(machines.get(machine) ?? []), entrant]);
  }
  const apart = entrants.filter((entrant) => entrant.apart);
  const facing = [
    trial.field ? "Limnion makes Siglake, and developed it against this workload's public rows and queries." : "Limnion makes Siglake, wrote this corpus, and developed Siglake against it.",
    publishedAre(entrants),
    entrants.some((entrant) => entrant.marks.length) ? "An asterisk marks a record made or counted with something other than the test's rule or machine, its adapter's settings or its own earlier ones." : "",
    entrants.some((entrant) => entrant.part || entrant.unloaded) ? "An engine that did not answer every question is flagged beside its latency, and its mean has no rank." : "",
  ].filter(Boolean);
  const list = element("ul", undefined, "facing");
  list.append(...facing.map((line) => element("li", line)));
  facts(target, [
    ["Dataset", [(trial.field ? trial.field.cohort.dataset : "The hard 90-day corpus") + ", " + decimal(trial.rows, 0) + " log rows, " + count + "."]],
    ["Hardware", [
      (machines.size === 1 ? "One " + [...machines.keys()][0] + " an engine" : sentence([...machines].map(([machine, those]) => "one " + machine + " for " + some(those)).join("; "))) + ", tables in S3." +
        loadedApart(apart, machines.size === 1 ? "that machine" : "the test's machine"),
    ]],
    ["Timing", ["Cold is the first request to a process just started, with the page cache dropped. " + warmRule(trial, entrants)]],
    ["Score", [
      trial.scoring === "capped"
        ? "Each query's time over the fastest shown, capped at 100×, as a geometric mean, relative to the best engine's."
        : "The geometric mean latency over the " + count + (trial.unrun || asked(entrants).length < 2 ? "." : ", relative to the fastest engine that answered them all."),
    ]],
    ["Runs", entrants.map((entrant) => {
      const kind = entrant.id === "siglake-next" ? "run by Limnion, its maker" : entrant.loaded && !entrant.ours ? "published result" : "Lake Trials run";
      const [version, day] = entrant.id === "siglake-next" ? [entrant.own.release, longDate(entrant.own.measured_on)] : [entrant.version.replace(/ \(.*\)$/, ""), longDate(entrant.measured)];
      return runLine(entrant, [version, day, kind].join(" · "));
    })],
    ["Read with this in mind", [list]],
  ]);
}

export function renderMethod(view, target) {
  const { trial, entrants } = view;
  const field = trial.field;
  const next = entrants.find((entrant) => entrant.id === "siglake-next");
  // Every Lake Trials run of the test has a load on this page. Those asked the questions on screen have figures for them.
  const runs = entrants.filter((entrant) => entrant.run);
  const timed = asked(runs);
  const unloaded = entrants.filter((entrant) => entrant.unloaded);
  const mine = next && !next.pending ? next : null;
  const count = countOf(trial);
  const first = trial.sets.find((set) => set.first),
    other = trial.sets.find((set) => !set.first);
  const items = [];
  items.push(["Dataset", [
    field
      ? field.cohort.dataset + " · " + decimal(trial.rows, 0) + " log rows · " + reading(field.cohort.uncompressed_bytes, "bytes") + " uncompressed by the publisher's count · " + decimal(trial.perRow, 1) + " bytes a row as OTLP protobuf"
      : "The hard 90-day corpus · " + decimal(trial.rows, 0) + " log rows · " + decimal(trial.perRow, 1) + " bytes a row as OTLP protobuf",
    count + (trial.families.length ? " in " + trial.families.length + " groups." : "."),
    trial.second
      ? "These are the corpus's second set of questions: counts, group-bys and row fetches in the shape of Hippodrome's queries, over the corpus's own words, fields and times. Its " +
        first.count + " " + first.units + " are the other set."
      : other ? "The corpus is also asked a second set of questions, " + other.count + " " + other.units + " in the shape of Hippodrome's, chosen under the test selector." : "",
    ...(trial.unrun ? notYetRun(trial, entrants) : []),
  ]]);
  const machines = [];
  if (next) {
    const m = next.own.machine;
    machines.push(next.full + ": one " + m.instance + " (" + m.description + "), " + m.architecture + ", in " + m.region + ", its tables in S3 in the same region.");
  }
  if (field) machines.push("Published engines: one " + field.cohort.hardware + " each, in " + field.cohort.region + ", " + field.cohort.storage + ".");
  for (const { name, ours } of oursOf(entrants)) machines.push(name + ", a Lake Trials run: one " + ours.machine + " in " + ours.region + ", its index in S3 in the same region.");
  machines.push(
    ...together(runs, (run) => run.machine + "\n" + run.region).map(
      ({ run, many, names }) => names + ": " + run.machine + (many ? " each" : "") + (run.region ? " in " + run.region + ", its table in S3 in the same region." : ", its table in S3."),
    ),
    ...runs.filter((entrant) => entrant.apart).map((entrant) => entrant.name + ": its table was made on " + loadMachine(entrant) + ", and its questions were asked on the machine named above."),
    ...unloaded.map(({ name, unloaded: { machine, region } }) => name + ": " + machine + (region ? " in " + region : "") + ". Its load did not complete, so it has no table."),
  );
  items.push(["Hardware", machines]);
  const timing = [
    field
      ? "Cold is the median of the first requests across rounds, warm the lower of the medians of the second and third."
      : "Cold is the median of the first requests, warm the median of every later one.",
  ];
  const asks = { 3: "three", 6: "six" }[mine?.own.asks ?? 3] ?? String(mine?.own.asks);
  if (mine)
    timing.push(block(mine.full, [
      "Each " + trial.unit + " asked " + asks + " times of a reader just started with the page cache dropped, for cold, warm and fully cached, in " + mine.own.turns + " rounds. " +
        (field ? "Its cold and warm figures are the published statistic taken over those " + mine.own.turns + " rounds." : "Its figures are those medians over its rounds."),
      mine.own.apart ? "These " + trial.units + " were asked of the same table in rounds of their own, after the rounds of the test's first set." : "",
    ]));
  const published = entrants.filter((entrant) => entrant.loaded && !entrant.ours);
  if (published.length) {
    const rounds = new Map();
    for (const entrant of published) rounds.set(entrant.rounds, [...(rounds.get(entrant.rounds) ?? []), entrant.name]);
    timing.push(block("The published engines", [
      "Each published query ran three times in a round: " + [...rounds].sort(([a], [b]) => b - a).map(([many, names], index) => (index ? "and " + roundsWord(many).split(" ")[0] : roundsWord(many)) + " for " + sentenceList(names)).join(", ") +
        ". The engine was restarted and the machine's page cache dropped before the first request, which is the cold one. Two warm requests follow. The published latency reduction takes the median cold time across rounds and the lower median of the two warm attempts.",
    ]));
  }
  for (const { id, name, ours } of oursOf(entrants))
    timing.push(block(name + ", a Lake Trials run and not a figure of the publisher's", [
      ours.engine + " from its public image, asked on " + longDate(ours.measurement_date) + ": " + ours.rule + ". " + sentence(roundsWord(ours.rounds)) + ", reduced by the published statistic.",
      stepAway([trial.id, id, "notes"].join(":"), "The notes of its record: what was kept of the published run's settings, its load and its answers", ours.notes.flatMap((note) => paragraphs(note)), "account"),
    ]));
  timing.push(
    ...together(timed, (run) => run.protocol).map(
      ({ text, many, names }) => block(names + ", Lake Trials run" + (many ? "s" : ""), [text, "Timed by the asker on the same node. The seconds an engine takes from start to ready are outside every figure."]),
    ),
  );
  // Which release each open-source engine is, whose table a second set was asked of, and who has yet to be asked it.
  timing.push(...[...openSourceNote(timed), ...sameTable(trial, timed), ...(trial.unrun ? [] : notYetRun(trial, entrants))].map((line) => element("p", line)));
  items.push(["Timing", timing]);
  const few = asked(entrants).length < 2;
  const partial = unrankedOrder(asked(entrants).filter((entrant) => entrant.part));
  items.push(["Score", [
    trial.scoring === "capped"
      ? "Per query, each engine's time over the fastest time among the engines shown, capped at 100×. A score is the geometric mean of those ratios over the " + count + ", relative to the best engine. Hiding an engine recalculates the field."
      : trial.unrun
        ? "The geometric mean latency over the " + count + ". No engine has a figure for them at these rows, so nothing is scored."
        : trial.lone
          ? "The geometric mean latency over the " + count + ". The test holds one engine, so nothing in it is ranked."
          : few
            ? "The geometric mean latency over the " + count + ". One engine has figures for them here, so nothing is ranked."
            : "The geometric mean latency over the " + count + ", relative to the fastest engine that answered them all. A cell compares one " + trial.unit + "'s latency with the fastest shown for it: the engine palette hides an engine and compares the rest among themselves." +
              (trial.families.length ? " A group row compares the geometric means over that group's " + trial.units + "." : ""),
  ]]);
  if (partial.length)
    items.push(["Failed and not asked", [
      ...partial.map((entrant) => {
        const { questions, cold_ms, warm_ms } = entrant.part;
        return block(entrant.name, [
          sentence(account(trial, entrant)) + "." + (questions ? " Over the " + questions + " it answered, its means are " + reading(cold_ms, "ms") + " cold and " + reading(warm_ms, "ms") + " warm." : ""),
          ...unansweredText(entrant),
        ]);
      }),
  ]]);
  if (unloaded.length)
    items.push(["Load did not complete", [
      "The engine was started on the load of the test's rows and no attempt at it finished, so there is no table and no figure of any kind. It failed no " + trial.unit + ": it was asked none.",
      ...unloaded.map((entrant) => {
        const { adapter } = entrant.unloaded;
        return entrant.name + ", in " + attemptsWord(entrant) + (adapter ? ", set up " + setUp(entrant.unloaded) : "") + ". Under " + loadsTitle + " is how each ended.";
      }),
    ]]);
  items.push(["Storage", ["Live bytes on S3, data and index."]]);
  const traffic = ["GET requests and bytes downloaded by the cold requests, summed over the " + trial.units + ", from each engine's own counters."];
  const reads = mine?.own.object_reads;
  if (mine && reads && finite(reads.cold_gets))
    traffic.push(
      mine.full + ": the requests and megabytes its reader counted for each " + trial.unit + ", from megabytes " + (trial.second ? "rounded to 0.1 as its dataset rounds them" : "its dataset rounds to 0.1") + ". Counts are " + reads.counted + ".",
    );
  else if (mine && reads && finite(reads.warm_gets))
    traffic.push(mine.full + ": its dataset holds the warm requests of this run and no cold ones, so its cold traffic is shown as not measured. Counts are " + reads.counted + ".");
  else if (mine) traffic.push(mine.full + "'s published dataset holds no object counters, so it is shown as not measured.");
  const counting = timed.filter((entrant) => entrant.run.object_reads);
  if (counting.length)
    traffic.push(
      "Lake Trials runs: each engine's own count for the cold request, the median over the rounds: " +
        counting.map((entrant) => entrant.name + ", " + (entrant.run.object_reads.counted ?? "its own counters")).join("; ") + ".",
    );
  for (const entrant of timed)
    if (entrant.part?.questions === 0) traffic.push(entrant.name + " answered none of these " + trial.units + ", so it has no reads to sum.");
    else if (!entrant.run.object_reads) traffic.push(entrant.name + ": its record holds no count of its requests for every one of these " + trial.units + ", so its S3 traffic is not summed.");
    else if (entrant.run.warm_from_local_disk) traffic.push(entrant.name + "'s warm requests made no GET: they read what its cold requests left in its file cache on the node's disk.");
    else if (entrant.run.warm_gets_none) traffic.push(entrant.name + "'s warm requests made no GET.");
  for (const { name, ours } of oursOf(entrants)) traffic.push(name + ", a Lake Trials run: its server's own counters of GET requests and bytes around each request, the median of its " + roundsWord(ours.rounds) + ".");
  items.push(["S3 traffic", traffic]);
  const checks = [];
  if (mine) checks.push(mine.full + ": " + mine.own.checked.matching + " of " + mine.own.checked.questions + " answers match the reference in every round (DuckDB over the same rows, or the workload's own expected result). Compared is the first request's answer in each round. The later requests are checked for errors only. DuckDB counted " + mine.name + "'s table at " + decimal(mine.own.checked.counted_rows, 0) + " rows.");
  if (field)
    checks.push(
      "Published engines: this site did not check their answers." +
        (entrants.some((entrant) => entrant.id === "opensearch")
          ? " By the account of the published runs, 56 of OpenSearch's 57 answers are ClickHouse's in every round, and Q67's \u201ctwo-key group-by reports only the outer buckets\u201d."
          : ""),
    );
  for (const { name, ours } of oursOf(entrants)) checks.push(name + ", a Lake Trials run: " + ours.checked.equal + " of " + ours.checked.answers + " answers compared are the reference's, one try of each query a round. The reference: " + ours.checked.reference + ".");
  const answering = timed.filter((entrant) => entrant.run.checked.requests > 0);
  if (answering.length)
    checks.push(
      "Lake Trials runs: every answer of every request was compared with the corpus's reference answers. Equal: " +
        answering.map((entrant) => decimal(entrant.run.checked.equal, 0) + " of " + decimal(entrant.run.checked.requests, 0) + " for " + entrant.name + (entrant.part ? ", over the " + entrant.part.questions + " " + trial.units + " it answered" : "")).join("; ") + ".",
    );
  if (unloaded.length) checks.push("The reference answers were counted from the corpus's files before any engine was asked, so they need no engine's table in this test.");
  // What the set's reference answers take a word to be, where its file says, and whose answers were compared with which.
  const reference = trial.second?.reference;
  if (mine && reference?.words === "any-script")
    checks.push(
      "These reference answers take a word as letters and digits of any script." +
        (reference.other_by_ascii_words.length
          ? " " + sentenceList(reference.other_by_ascii_words) + (reference.other_by_ascii_words.length === 1 ? " has another count" : " have other counts") + " when a word's edges are ASCII letters and digits only, which is how the SQL shown writes them."
          : ""),
    );
  const same = timed.filter((entrant) => entrant.run.reference?.same_as_siglake === true);
  if (mine && same.length) checks.push(sentenceList(same.map((entrant) => entrant.name)) + ": compared with the same reference answers as " + mine.full + ", answer for answer.");
  for (const entrant of timed)
    if (entrant.run.reference && !same.includes(entrant)) checks.push(entrant.name + "'s reference answers take a word as " + entrant.run.reference.words + ".");
  items.push(["Correctness", checks]);
  if (trial.costModel) {
    const model = trial.costModel;
    items.push(["Cost inputs", [
      "On-demand list prices: $" + model.node_hour + " a node-hour for " + model.vcpus + " vCPUs, $" + model.decimal_gb_month + " per GB-month of S3 Standard and $" + model.thousand_gets + " per 1,000 GET requests.",
      "Ingestion is priced on engine CPU time at one vCPU's share of the node. A search is priced on its mean cold latency in machine time plus its mean cold GET requests. The model holds machine time, stored bytes and GET requests, for every engine alike. Not in it: the PUT and other requests of a load, any engine's licence or support price, staff time, data transfer and idle capacity.",
    ]]);
  }
  const otherDay = runs.some((entrant) => entrant.run.collected !== next?.own.measured_on);
  items.push(["Limits", [
    "One machine and one query client at a time. Concurrent queries and relevance ranking are separate workloads.",
    mine ? mine.full + ": one set of " + mine.own.turns + " rounds. Sets asked at other hours have differed." : "",
    next && field
      ? "The engines did not all run in the same region or on the same day: see Hardware and Runs."
      : next && runs.length ? "Each engine had a machine of its own" + (otherDay ? ", and the runs are not all of one day" : "") + ": see Runs." : "",
    ...loneNote(trial),
    trial.costModel ? "Cost is a model built on these runs, not a measurement." : "",
  ]]);
  const unasked = "not yet run on these " + trial.units;
  const lines = entrants.map((entrant) => {
    if (entrant.id === "siglake-next")
      return runLine(entrant, [entrant.subtitle, longDate(entrant.own.measured_on), entrant.machine, entrant.pending ? unasked : "median of " + entrant.own.turns + " rounds"].join(" · "));
    if (entrant.run) {
      const run = entrant.run;
      const text = [run.engine, "Lake Trials run", "collected " + run.collected, entrant.machine, roundsWord(run.rounds), run.adapter ? run.adapter.of + " adapter at " + run.adapter.commit : "", entrant.pending ? unasked : flagText(trial, entrant)];
      return runLine(entrant, text.filter(Boolean).join(" · "));
    }
    if (entrant.unloaded) {
      const { engine, collected, adapter } = entrant.unloaded;
      return runLine(entrant, [engine, "Lake Trials run", "collected " + collected, entrant.machine, adapter ? adapter.of + " adapter at " + adapter.commit : "", flagText(trial, entrant) + " in " + attemptsWord(entrant)].filter(Boolean).join(" · "));
    }
    const text = [entrant.ours ? entrant.source : entrant.source.toLowerCase(), entrant.version, entrant.rounds === 1 ? "single run" : entrant.rounds ? "median of " + entrant.rounds + " rounds" : "", entrant.measured];
    return runLine(entrant, text.filter(Boolean).join(" · "));
  });
  items.push(["Runs", lines]);
  facts(target, items.filter(([, held]) => held.some(Boolean)));
}
