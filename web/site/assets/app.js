// Siglake benchmarks: one page over the files in data/. No figure is written here.

const view = document.getElementById("view");
const rail = document.getElementById("rail");
const foot = document.getElementById("foot");
const help = document.getElementById("help");

let index = null;
const loaded = new Map();
const state = { test: null, size: null, set: null, by: "cold", engine: null, q: null, open: false, family: null, filter: "", form: null };

// ------------------------------------------------------------ small things

function el(tag, props, ...kids) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key === "style") for (const [name, set] of Object.entries(value)) node.style.setProperty(name, set);
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const kid of kids.flat(3)) if (kid !== null && kid !== undefined && kid !== false) node.append(kid);
  return node;
}

const isNumber = (value) => typeof value === "number" && Number.isFinite(value);
const grouped = (value, digits = 0) => value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
const three = (value) => (value >= 100 ? grouped(Math.round(value)) : value >= 10 ? grouped(value, 1) : grouped(value, 2));
const ms = (value) => (isNumber(value) ? (value < 100 ? grouped(value, 1) : grouped(value)) : null);
const rate = (value) => (!isNumber(value) ? null : value >= 1e6 ? three(value / 1e6) + " M" : value >= 1e3 ? three(value / 1e3) + " k" : three(value));
const perUnit = (value) => (isNumber(value) ? (value < 100 ? grouped(value, 1) : grouped(value)) : null);
const gib = (bytes) => (isNumber(bytes) ? three(bytes / 2 ** 30) + " GiB" : null);
const megabytes = (bytes) => (!isNumber(bytes) ? null : bytes >= 1e9 ? three(bytes / 1e9) + " GB" : bytes === 0 ? "0 MB" : three(bytes / 1e6) + " MB");
const count = (value) => (isNumber(value) ? grouped(value) : null);
const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const day = (iso) => {
  const parts = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || "");
  return parts ? Number(parts[3]) + " " + months[Number(parts[2]) - 1] + " " + parts[1] : null;
};
function duration(seconds) {
  if (!isNumber(seconds)) return null;
  if (seconds < 120) return three(seconds) + " s";
  const minutes = Math.round(seconds / 60);
  return minutes < 120 ? minutes + " min" : Math.floor(minutes / 60) + " h " + (minutes % 60) + " min";
}
// A cost by arithmetic, to three figures: the data file and the CSV hold every digit.
const usd = (value) => (!isNumber(value) ? null : "$" + (value >= 1000 ? grouped(Math.round(value)) : String(Number(value.toPrecision(3)))));
const capital = (text) => (text ? text[0].toUpperCase() + text.slice(1) : text);
const dash = () => el("span", { class: "none-yet", text: "–" });
const kbd = (key) => el("kbd", { text: key });
// An engine's name as it stands beside a figure: with an asterisk where its record has a mark.
const nameOf = (record) => record.name + (record.marked ? "*" : "");
const inRepository = (path) => index.site.repository + "/blob/main/" + path;
// Under each table with a figure of a marked record, one line a mark: whose record, what differed, and where the rest is said.
function markLines(records) {
  return records.flatMap((record) => (record.marked || []).map((mark) => el("p", { class: "ahead marked" }, "* " + record.name + ": " + mark.line + "; see ",
    el("a", { href: "#method", onclick: (event) => { event.preventDefault(); jump("method"); }, text: "How it was measured" }), ".")));
}

// One logarithmic scale of milliseconds, from the decade under the least figure to the decade over the greatest.
function scaleOf(values) {
  const real = values.filter((value) => isNumber(value) && value > 0);
  if (!real.length) return null;
  const low = Math.floor(Math.log10(Math.min(...real)) + 1e-9);
  let high = Math.ceil(Math.log10(Math.max(...real)) - 1e-9);
  if (high <= low) high = low + 1;
  const ticks = [];
  for (let power = low; power <= high; power += 1) ticks.push(10 ** power);
  return { ticks, at: (value) => ((Math.log10(value) - low) / (high - low)) * 100 };
}
const tickLabel = (value) => (value >= 1000 ? grouped(value / 1000) + " s" : (value < 1 ? String(value) : grouped(value)) + " ms");

function track(scale, figures, { small = false, by = null } = {}) {
  const node = el("div", { class: "track" + (small ? " small" : ""), "aria-hidden": "true" });
  if (!scale) return node;
  if (!small) for (const tick of scale.ticks) node.append(el("i", { class: "tick", style: { left: scale.at(tick) + "%" } }));
  const cold = isNumber(figures.cold_ms) ? scale.at(figures.cold_ms) : null;
  const warm = isNumber(figures.warm_ms) ? scale.at(figures.warm_ms) : null;
  if (cold !== null && warm !== null) node.append(el("i", { class: "span", style: { left: Math.min(cold, warm) + "%", width: Math.abs(cold - warm) + "%" } }));
  if (warm !== null) node.append(el("i", { class: "mark warm" + (by === "cold" ? " faint" : ""), title: small ? null : "Warm " + ms(figures.warm_ms) + " ms", style: { left: warm + "%" } }));
  if (cold !== null) node.append(el("i", { class: "mark cold" + (by === "warm" ? " faint" : ""), title: small ? null : "Cold " + ms(figures.cold_ms) + " ms", style: { left: cold + "%" } }));
  return node;
}

function pairs(entries) {
  const list = el("dl", { class: "pairs" });
  for (const [term, value, words] of entries) {
    if (value === null || value === undefined || value === "") continue;
    if (words) list.append(el("dt", { text: term }), el("dd", { class: "words" }, value));
    else list.append(el("dt", { text: term }), el("dd", null, value));
  }
  return list;
}

function segment(label, key, options, chosen, choose, name) {
  return el("div", { class: "switch" },
    el("span", { class: "label", id: "switch-" + name }, label), key ? kbd(key) : null,
    el("div", { class: "seg", role: "group", "aria-labelledby": "switch-" + name },
      options.map((option) => el("button", { type: "button", "aria-pressed": String(option.id === chosen), "data-id": name + ":" + option.id, onclick: () => choose(option.id) }, option.label))));
}

// ------------------------------------------------------------ what is on screen

// A record listed under its engine is named by its machine and, where it is another arrangement of the engine, by that too.
const rowId = (record) => record.engine + (record.arrangement && !record.arrangement.stands ? "~" + (record.arrangement.id || "plain") : "") + "@" + (record.machine.instance || "");

// Whether a record's questions were asked once each and cold, and not by the test's rounds.
const once = (asked) => Boolean(asked && asked.asked && asked.asked.once);
// A record whose warm requests read little of what the cold ones did keeps what it has read: another measure when ranked by warm.
const kept = (asked) => Boolean(asked && asked.warm_kept);
// The data file gives no place by this mean to a record it ranks otherwise: its warm time is another measure than the others'.
const apartByWarm = (asked) => state.by === "warm" && kept(asked) && Boolean(asked.place) && asked.place.warm === null && asked.place.cold !== null;
// What a record is of, in the words the index has for it: a build that is not a release has its own.
const originOf = (record) => index.origins[record.origin.as || record.origin.kind];
// Whose words a mark or a statement is: an engine's, or those of one build of it.
const whose = (record) => (record.arrangement && record.arrangement.build ? rowId(record) : record.engine);

function parts() {
  const test = loaded.get(state.test);
  const size = test.sizes.find((entry) => entry.id === state.size) || test.sizes[0];
  const set = test.sets.find((entry) => entry.id === state.set) || test.sets[0];
  // The data file says which records are ranked together: those of one machine type, the newest of each engine.
  // An engine's record on another machine is listed under it as also run, with its figures, and has no place.
  // So is a record of another arrangement of the engine than the one the test's definition says stands.
  const standing = size.standing || { machine: null, rows: [] };
  const rowOf = (record, entry, also, arranged = false) => {
    const asked = record.sets[set.id] || null;
    const figure = asked ? asked.latency[state.by + "_ms"] : null;
    return { id: also ? rowId(record) : record.engine, record, also, arranged, asked, figure, whole: !also && Boolean(asked) && asked.latency.asked === asked.latency.of && isNumber(figure) && !once(asked) && !apartByWarm(asked),
      earlier: also ? [] : entry.earlier.map((at) => size.records[at]), others: [] };
  };
  const ranked = [];
  const unplaced = [];
  for (const entry of standing.rows) {
    const others = [...(entry.arranged || []).map((at) => rowOf(size.records[at], entry, true, true)), ...entry.elsewhere.map((at) => rowOf(size.records[at], entry, true))];
    if (entry.record === null) { unplaced.push(...others); continue; }
    const row = rowOf(size.records[entry.record], entry, false);
    row.others = others;
    ranked.push(row);
  }
  // After the ranked records come those with a mean over fewer questions, then a record of one asking, then those not asked the set.
  const order = (row) => (row.whole ? 0 : !row.asked ? 3 : once(row.asked) ? 2 : 1);
  ranked.sort((a, b) => order(a) - order(b) || (isNumber(a.figure) ? a.figure : Infinity) - (isNumber(b.figure) ? b.figure : Infinity));
  let place = 0;
  for (const row of ranked) row.place = row.whole ? (place += 1) : null;
  // The data file holds the same places, and the CSV has them from it.
  for (const row of ranked) if (row.asked && row.asked.place) row.place = row.asked.place[state.by];
  const rows = [...ranked.flatMap((row) => [row, ...row.others]), ...unplaced];
  const wanted = state.filter.trim().toLowerCase();
  const families = new Map(set.families.map((family) => [family.id, family]));
  // A size whose records say what was asked of it in its own words (its own names and instants) is described by them.
  const described = size.asks ? set.questions.map((question) => (size.asks[question.id] ? { ...question, description: size.asks[question.id] } : question)) : set.questions;
  const questions = described.filter((question) =>
    (!state.family || question.family === state.family) &&
    (!wanted || [question.id, question.name, question.description, (families.get(question.family) || {}).label].some((text) => text && text.toLowerCase().includes(wanted))));
  return { test, size, set, rows, questions, families, standing };
}

function settle() {
  const test = loaded.get(state.test);
  if (!test.sizes.some((entry) => entry.id === state.size)) state.size = test.sizes[0].id;
  if (!test.sets.some((entry) => entry.id === state.set)) state.set = test.sets[0].id;
  if (state.by !== "warm") state.by = "cold";
  const size = test.sizes.find((entry) => entry.id === state.size);
  const set = test.sets.find((entry) => entry.id === state.set);
  const standing = size.standing || { rows: [] };
  if (!standing.rows.some((entry) => (entry.record !== null && entry.engine === state.engine) || [...entry.elsewhere, ...(entry.arranged || [])].some((at) => rowId(size.records[at]) === state.engine))) state.engine = null;
  if (!set.families.some((family) => family.id === state.family)) state.family = null;
  if (!set.questions.some((question) => question.id === state.q)) { state.q = null; state.open = false; }
}

function fromUrl() {
  const query = new URLSearchParams(location.search);
  state.test = query.get("test");
  state.size = query.get("size");
  state.set = query.get("set");
  state.by = query.get("by") === "warm" ? "warm" : "cold";
  state.engine = query.get("engine");
  state.q = query.get("q");
  state.open = Boolean(state.q);
  state.family = query.get("family");
  state.form = query.get("form");
}

function toUrl() {
  const query = new URLSearchParams();
  query.set("test", state.test);
  query.set("size", state.size);
  query.set("set", state.set);
  if (state.by === "warm") query.set("by", "warm");
  if (state.family) query.set("family", state.family);
  if (state.engine) query.set("engine", state.engine);
  if (state.q && state.open) query.set("q", state.q);
  if (state.q && state.open && state.form) query.set("form", state.form);
  history.replaceState(null, "", "?" + query.toString());
}

async function show(change, { scroll = null } = {}) {
  Object.assign(state, change || {});
  if (!index.tests.some((test) => test.id === state.test)) state.test = index.tests[0].id;
  const listed = index.tests.find((test) => test.id === state.test);
  if (!loaded.has(state.test)) {
    try {
      const response = await fetch(listed.file);
      if (!response.ok) throw new Error(listed.file + " answered " + response.status);
      loaded.set(state.test, await response.json());
    } catch (error) {
      view.replaceChildren(el("p", { class: "failed" }, "The figures of this test could not be read (" + error.message + "). Reload the page to try again."));
      return;
    }
  }
  settle();
  toUrl();
  const focused = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.id : null;
  const typing = document.activeElement && document.activeElement.id === "filter";
  draw();
  if (typing) { const input = document.getElementById("filter"); input.focus(); input.setSelectionRange(input.value.length, input.value.length); }
  else if (focused) { const again = document.querySelector('[data-id="' + CSS.escape(focused) + '"]'); if (again) again.focus({ preventScroll: true }); }
  if (scroll) { const target = document.querySelector(scroll); if (target) target.scrollIntoView({ block: scroll.startsWith("#") ? "start" : "nearest" }); }
}

// ------------------------------------------------------------ drawing

function draw() {
  const now = parts();
  document.title = now.test.name + " | " + index.site.title;
  drawRail();
  view.replaceChildren(drawHead(now), now.size.records.length ? drawStandings(now) : drawPending(now), drawQuestions(now), drawCorpus(now), drawMethod(now));
  drawFoot(now);
}

function drawRail() {
  const signals = [];
  for (const test of index.tests) if (!signals.includes(test.signal)) signals.push(test.signal);
  const nodes = [];
  for (const signal of signals) {
    nodes.push(el("h2", { text: capital(signal) }));
    for (const test of index.tests.filter((entry) => entry.signal === signal)) {
      const sizes = test.sizes.map((size) => size.short).join(", ");
      nodes.push(el("button", { class: "rail-test", type: "button", "aria-current": String(test.id === state.test), "data-id": "test:" + test.id, onclick: () => show({ test: test.id, size: null, set: null, engine: null, q: null, open: false, family: null, filter: "", form: null }) },
        kbd(test.key), el("span", { class: "name", text: test.name }),
        el("span", { class: "sizes" + (test.measured ? "" : " none") }, test.measured ? sizes : sizes + ", no result yet")));
    }
  }
  rail.replaceChildren(...nodes);
}

function drawHead({ test, size, set }) {
  const facts = [];
  const add = (term, value, about) => facts.push(el("div", null, el("dt", { text: term }), el("dd", null, value, about ? el("span", { class: "about" }, " " + about) : null)));
  if (isNumber(size.units)) add(capital(test.unit.many), count(size.units));
  if (isNumber(size.units) && isNumber(size.otlp_bytes_per_unit)) add("As OTLP", gib(size.units * size.otlp_bytes_per_unit), "(" + perUnit(size.otlp_bytes_per_unit) + " bytes a " + test.unit.one + ")");
  for (const fact of size.facts) add(fact.label, fact.value, size.estimated ? "(an estimate until the size is made)" : null);
  const switches = [];
  if (test.sizes.length > 1) switches.push(segment("Size", "S", test.sizes.map((entry) => ({ id: entry.id, label: entry.short })), size.id, (id) => show({ size: id, engine: null }), "size"));
  if (test.sets.length > 1) switches.push(segment("Questions", "A", test.sets.map((entry) => ({ id: entry.id, label: entry.label })), set.id, (id) => show({ set: id, q: null, open: false, family: null, form: null }), "set"));
  if (size.records.length) switches.push(segment("Rank by", "W", [{ id: "cold", label: "Cold" }, { id: "warm", label: "Warm" }], state.by, (id) => show({ by: id }), "by"));
  return el("div", { class: "head" },
    el("h1", { text: test.name }),
    el("p", { class: "summary", text: test.summary }),
    switches.length ? el("div", { class: "switches" }, switches) : null,
    el("dl", { class: "facts" }, !isNumber(size.units) ? el("div", null, el("dt", { text: "Size" }), el("dd", { text: size.label })) : null, facts));
}

function drawPending({ test, size }) {
  return el("section", { id: "standings" },
    el("h2", null, "Standings", kbd("R")),
    el("p", { class: "pending" }, el("strong", { text: "No result yet" }), (size.pending || test.pending || "").replace(/^No result yet\.\s*/, "")));
}

// A table's figures as a file: a plain link with the file's name and its size.
const fileSize = (bytes) => (bytes < 1000 ? bytes + " bytes" : three(bytes / 1000) + " kB");
function csvLinks(entries) {
  const found = entries.filter(([, entry]) => entry);
  if (!found.length) return null;
  return el("p", { class: "csv" }, "As CSV: ", found.flatMap(([what, entry], at) => [at ? "; " : null, what + " ", el("a", { href: entry.file, download: true, text: entry.file.split("/").pop() }), " (" + fileSize(entry.bytes) + ")"]), ".");
}
const csvOf = (size, set) => { const files = size.downloads || {}; return { records: files.records, ...((files.sets || {})[set.id] || {}) }; };

const stateClass = (status) => "state " + status.replace(/\s+/g, "-");

// Right answers are counted in questions for every engine; what kept a question from being right is named under the count.
function checkedCell(row) {
  const checked = row.asked && row.asked.checked;
  if (!row.asked) return dash();
  if (!checked) return el("span", { class: "none-yet", title: "The publisher's result files hold no count of checked answers.", text: "not stated" });
  const others = new Map();
  for (const answer of Object.values(row.asked.questions)) if (answer.status !== "right") others.set(answer.status, (others.get(answer.status) || 0) + 1);
  return [count(checked.right) + " of " + count(checked.of), [...others].map(([status, many]) => el("span", { class: "under" }, el("span", { class: stateClass(status) }, many + " " + status)))];
}

function drawStandings(now) {
  const { test, size, set, rows, standing } = now;
  // A record whose table is not in object storage is listed with its figures and is not drawn on the axis of those that are.
  const drawn = (row) => Boolean(row.asked) && row.record.stored.in_object_store !== false;
  const scale = scaleOf(rows.flatMap((row) => (drawn(row) ? [row.asked.latency.cold_ms, row.asked.latency.warm_ms] : [])));
  const cached = rows.some((row) => row.asked && isNumber(row.asked.latency.cached_ms));
  const columns = 8 + (cached ? 1 : 0);
  const head = el("tr", null,
    el("th", { class: "place", scope: "col" }, el("span", { class: "sr", text: "Place" })),
    el("th", { scope: "col", text: "Engine" }),
    el("th", { scope: "col" }, "Load", el("span", { class: "under", text: test.unit.many + "/s, MiB/s" })),
    el("th", { scope: "col" }, "Stored", el("span", { class: "under", text: "bytes a " + test.unit.one })),
    el("th", { class: "draw", scope: "col" },
      legend(),
      scale ? el("div", { class: "axis", "aria-hidden": "true" }, scale.ticks.map((tick) => el("span", { style: { left: scale.at(tick) + "%" }, text: tickLabel(tick) }))) : null),
    el("th", { scope: "col", "aria-sort": state.by === "cold" ? "ascending" : null }, "Cold", el("span", { class: "under", text: "ms" })),
    el("th", { scope: "col", "aria-sort": state.by === "warm" ? "ascending" : null }, "Warm", el("span", { class: "under", text: "ms" })),
    cached ? el("th", { scope: "col" }, "Cached", el("span", { class: "under", text: "ms" })) : null,
    el("th", { scope: "col" }, "Right", el("span", { class: "under", text: "answers" })));
  const body = el("tbody");
  const apart = [];
  const said = new Set();
  const statements = [];
  function legend(above) {
    return el("div", { class: "legend" + (above ? " above" : ""), "aria-hidden": above ? "true" : null }, el("span", { class: "cold" }, el("i"), "Cold"), el("span", { class: "warm" }, el("i"), "Warm"),
      el("span", { class: "quiet", text: "mean over the " + set.unit.many + ", log scale" + (above && scale ? " from " + tickLabel(scale.ticks[0]) + " to " + tickLabel(scale.ticks[scale.ticks.length - 1]) : "") }));
  }
  for (const row of rows) {
    const { record, asked } = row;
    const open = state.engine === row.id;
    const origin = originOf(record);
    const flags = [];
    // What a record's own fields say of it stands beside the figure it is about: the data file makes the words.
    // A mark an engine's row above has already made in the same words is not made again under it.
    const marks = {};
    for (const [about, text] of Object.entries(record.marks || {})) {
      if (about !== "who" && said.has(whose(record) + " " + text)) continue;
      said.add(whose(record) + " " + text);
      marks[about] = text;
    }
    if (marks.who) flags.push(marks.who);
    if (row.arranged) said.add(record.arrangement.build ? "build" : "arranged");
    else if (row.also) flags.push("Also run, on " + (record.machine.instance || "a machine the record does not name") + ": not ranked beside the records taken on " + standing.machine);
    else if (apartByWarm(asked)) flags.push("Not ranked by the warm mean");
    else if (asked && !row.whole) { flags.push("Over " + asked.latency.asked + " of " + asked.latency.of + " " + set.unit.many + ", not ranked"); apart.push(nameOf(record)); }
    if (kept(asked)) flags.push("Warm is another measure: its reader keeps what it has read. On " + asked.warm_kept.questions + " of " + asked.warm_kept.of + " " + set.unit.many + " a warm request read under a tenth of the cold one's bytes from the store");
    if (asked && asked.warm_from_local_disk) flags.push("Warm requests read its cache on the machine's disk and ask nothing of the store: another measure");
    if (row.earlier.length) flags.push("and " + row.earlier.length + " earlier " + (row.earlier.length === 1 ? "record" : "records"));
    const latency = asked ? asked.latency : {};
    body.append(el("tr", { class: (record.origin.kind === "own" ? "ours " : "") + (open ? "open " : "") + (row.also ? "also " : "") + (row.arranged ? "arranged " : "") + (row.whole ? "" : "apart") },
      el("td", { class: "place" }, row.place ? String(row.place) : ""),
      el("td", { class: "who" },
        el("button", { type: "button", "aria-expanded": String(open), "data-id": "engine:" + row.id, onclick: () => show({ engine: open ? null : row.id }) },
          el("span", { class: "name", text: nameOf(record) }), el("span", { class: "version", text: (record.version || "").split(" (")[0] })),
        el("span", { class: "under" }, [origin.short, day(record.date), record.machine.instance].filter(Boolean).join(", ")),
        flags.map((flag) => el("span", { class: "flag", text: flag }))),
      el("td", { "data-label": "Load, " + test.unit.many + "/s" }, isNumber(record.load.per_s) ? [el("span", { class: "big", text: rate(record.load.per_s) }), el("span", { class: "under", text: three(record.load.mib_per_s) + " MiB/s" })] : dash(),
        marks.load ? el("span", { class: "flag", text: marks.load }) : null),
      el("td", { "data-label": "Bytes a " + test.unit.one }, isNumber(record.stored.per_unit) ? el("span", { class: "big", text: perUnit(record.stored.per_unit) }) : dash(),
        marks.stored ? el("span", { class: "flag", text: marks.stored }) : null),
      drawn(row) ? el("td", { class: "draw" }, track(scale, latency)) : el("td", { class: "draw none-yet", text: asked ? "Not drawn: its table is not in object storage" : "Not asked this set of " + set.unit.many }),
      el("td", { class: "figure", "data-label": "Cold ms" }, asked && isNumber(latency.cold_ms) ? el("span", { class: "big", text: ms(latency.cold_ms) }) : dash()),
      el("td", { class: "figure", "data-label": "Warm ms" }, asked && isNumber(latency.warm_ms) ? el("span", { class: "big", text: ms(latency.warm_ms) }) : dash()),
      cached ? el("td", { class: "figure", "data-label": "Cached ms" }, asked && isNumber(latency.cached_ms) ? el("span", { class: "big", text: ms(latency.cached_ms) }) : dash()) : null,
      el("td", { "data-label": "Right answers" }, checkedCell(row), marks.right ? el("span", { class: "flag", text: marks.right }) : null)));
    // Each kind of statement is made once an engine, by the first of its rows that has it.
    for (const entry of record.said || []) {
      if (said.has(whose(record) + " " + entry.kind)) continue;
      said.add(whose(record) + " " + entry.kind);
      statements.push(entry.text);
    }
    if (open) body.append(el("tr", { class: "detail" }, el("td", { colspan: String(columns) }, el("div", { class: "stick" }, engineDetail(now, row)))));
  }
  const notes = [];
  if (rows.some((row) => row.also && !row.arranged)) notes.push("Ranked together are the records taken on " + standing.machine + ", the newest of each engine. A record taken on another machine is listed with its figures and has no place.");
  if (said.has("arranged")) notes.push("Where a store was set up in more than one way, the arrangement the test's definition names stands and the others are listed under it with their figures and no place.");
  if (said.has("build")) notes.push("A record of a build that is not a release is listed under the release's record with its figures and no place.");
  if (apart.length) notes.push(index.terms.mean);
  if (cached) notes.push(index.terms.cached);
  return el("section", { id: "standings" },
    el("h2", null, "Standings", kbd("R"),
      el("span", { class: "sub", text: [test.sizes.length > 1 ? size.label : null, set.label, "ranked by the " + state.by + " mean", standing.machine ? "on " + standing.machine : null].filter(Boolean).join(", ") })),
    legend(true),
    el("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": "Standings" },
      el("table", { class: "standings" }, el("thead", null, head), body,
        notes.length ? el("tfoot", null, el("tr", null, el("td", { colspan: String(columns) }, notes.join(" ")))) : null)),
    markLines(rows.map((row) => row.record)),
    statements.length ? el("div", { class: "said" }, el("h3", { text: "Before reading these figures" }), el("ul", null, statements.map((text) => el("li", { text })))) : null,
    csvLinks([["this table,", csvOf(size, set).standings], ["the load and storage figures of every record,", csvOf(size, set).records]]));
}

/** When the table was at rest: the last thing its engine did to it, with the quiet wait that showed it where the record counts one. */
function settled(load, per) {
  if (!load.settled) return null;
  const { seconds, quiet_seconds: quiet, per_s } = load.settled;
  if (!quiet && seconds === load.seconds) return "With the end of the load: nothing was left to do";
  return duration(seconds) + (seconds >= 120 ? " (" + count(Math.round(seconds)) + " s)" : "") + " from the first request, " + (quiet ? "a quiet wait of " + three(quiet) + " s included" : "after its last merge" + (isNumber(per_s) ? ": " + rate(per_s) + " " + per + " to that moment" : ""));
}

function engineDetail({ test, size, set }, { record, asked, earlier }) {
  const origin = originOf(record);
  const load = record.load;
  const stored = record.stored;
  const cost = record.cost;
  const per = test.unit.many + "/s";
  const run = pairs([
    ["Source", origin.label, true],
    ["Publisher", record.origin.publisher ? el("a", { href: record.origin.url, rel: "noopener" }, record.origin.publisher) : null],
    ["Engine", record.full_name || [record.name, record.version].filter(Boolean).join(" "), true],
    ["Build", record.build, true],
    ["Date", day(record.date)],
    ["Machine", [record.machine.instance, record.machine.region].filter(Boolean).join(", ")],
    ["", record.machine.description, true],
    ["Adapter", record.setup && record.setup.adapter],
    ["Settings of", record.setup && record.setup.settings_of],
    ["Licence", record.setup && record.setup.licence, true],
    ["Rounds", asked && isNumber(asked.rounds) ? count(asked.rounds) : null],
    ["Asked", once(asked) ? "Once each and cold: one asking, not the test's rounds" : null, true],
    [asked && asked.compared ? "Answers compared" : "Requests checked", asked && asked.checked && isNumber(asked.checked.requests) ? count(asked.checked.equal) + " of " + count(asked.checked.requests) + " equal" + (asked.compared ? ", " + asked.compared : "") : null],
  ]);
  const loading = pairs([
    ["Rate", isNumber(load.per_s) ? rate(load.per_s) + " " + per : null],
    ["As OTLP", isNumber(load.mib_per_s) ? three(load.mib_per_s) + " MiB/s" : null],
    ["Acknowledged", isNumber(load.ack_per_s) ? rate(load.ack_per_s) + " " + per + (isNumber(load.ack_mib_per_s) ? ", " + three(load.ack_mib_per_s) + " MiB/s" : "") : null],
    ["Acknowledged when", load.ack_is, true],
    ["Time", isNumber(load.seconds) ? duration(load.seconds) + (load.settled && load.seconds >= 120 ? " (" + count(Math.round(load.seconds)) + " s)" : "") : null],
    ["Ran on", load.machine ? load.machine.instance + ", " + load.machine.memory_gib + " GiB of memory" : load.added_disk ? record.machine.instance + " with " + load.added_disk : null, true],
    ["Ranked", load.ranked === false ? (load.added_disk ? "No: the table was made with a disk added to the test's machine" : "No: the table was not made on the machine its questions were asked on") : null, true],
    ["Merges ended", isNumber(load.merges_ended_seconds) && load.merges_ended_seconds !== load.seconds ? duration(load.merges_ended_seconds) + " from the first request" : null],
    ["Settled", settled(load, per), true],
    ["Sent again", load.collector && load.collector.sent_again ? count(load.collector.sent_again) + " requests" : null],
    ["First load", load.twice ? rate(load.twice.first_per_s) + " " + per + ", " + three(load.twice.first_mib_per_s) + " MiB/s" + (isNumber(load.twice.first_seconds) ? ", " + duration(load.twice.first_seconds) : "") : null],
    ["Apart", load.twice ? load.twice.apart_percent + "%" : null],
    ["Writes throttled", load.twice && isNumber(load.twice.write_requests_slowed) ? count(load.twice.write_requests_slowed) + " of " + count(load.twice.write_requests) + ", this load" : null],
    ["Held", load.not_held ? count(load.not_held.counted) + " " + test.unit.many + " where " + count(load.not_held.sent) + " were sent" : null, true],
    ["In place of a load", load.given_instead ? [isNumber(load.given_instead.seconds) ? duration(load.given_instead.seconds) + ". " : null, load.given_instead.is] : null, true],
    ["Machine time", cost && isNumber(cost.load.usd_per_billion) ? [usd(cost.load.usd_per_billion) + " a billion " + test.unit.many, el("span", { class: "under", text: "arithmetic, see below" })] : null],
    ["Engine CPU", isNumber(load.engine_cpu_seconds) ? duration(load.engine_cpu_seconds) : null],
    ["Peak memory", gib(load.peak_memory_bytes)],
    ["Ended when", load.until, true],
    ["Given", load.input, true],
  ]);
  const kept = pairs([
    ["Stored", gib(stored.bytes)],
    ["A month stored", cost && isNumber(cost.stored.usd_per_month_per_billion) ? [usd(cost.stored.usd_per_month_per_billion) + " a billion " + test.unit.many, el("span", { class: "under", text: "arithmetic, see below" })] : null],
    ["A " + test.unit.one, isNumber(stored.per_unit) ? perUnit(stored.per_unit) + " bytes" : null],
    ["Data", isNumber(stored.data_per_unit) ? perUnit(stored.data_per_unit) + " bytes a " + test.unit.one : null],
    ["Index", isNumber(stored.index_per_unit) ? perUnit(stored.index_per_unit) + " bytes a " + test.unit.one : null],
    [stored.objects && stored.objects.kind ? capital(stored.objects.kind) : "Objects", stored.objects && isNumber(stored.objects.count) ? count(stored.objects.count) : null],
    [capital(test.unit.many) + " counted", isNumber(record.counted) ? count(record.counted) : null],
    ["Where", stored.in_object_store === false ? "On the machine's own disk: not in object storage" : null, true],
  ]);
  const cards = [el("div", null, el("h3", { text: "The run" }), run), el("div", null, el("h3", { text: "Load" }), loading), el("div", null, el("h3", { text: "Stored" }), kept)];
  if (asked) {
    const reads = asked.reads || {};
    // The sums are over the questions the record has a figure for. Where those are not the whole set, the heading and a line say how many, as the data counts them.
    const part = isNumber(reads.questions) && reads.questions < asked.latency.of;
    const covered = part ? "the " + count(reads.questions) + (asked.checked ? " answered right" : " with a figure") + " of " + set.label : set.label;
    cards.push(el("div", null, el("h3", { text: "Read from the store, " + covered }), pairs([
      ["Cold requests", isNumber(reads.cold_gets) ? count(reads.cold_gets) : null],
      ["Cold bytes", megabytes(reads.cold_bytes)],
      ["Warm requests", isNumber(reads.warm_gets) ? count(reads.warm_gets) : null],
      ["Warm bytes", megabytes(reads.warm_bytes)],
      ["", !asked.reads ? "This record holds no sum of what was read." : null, true],
      ["", isNumber(reads.warm_uncounted) ? "No sum of warm reads: the record has no count of them for " + count(reads.warm_uncounted) + " of these." : null, true],
      ["", part ? "These sums leave out the " + count(asked.latency.of - reads.questions) + " without a figure." : null, true],
    ])));
  }
  const blocks = [el("div", { class: "cards" }, cards), csvLinks([["the load and storage figures of every record,", csvOf(size, set).records]])];
  if (cost && index.prices) {
    // Named as what it is: arithmetic on list prices, with the prices, the day they were read and what is left out.
    const made = [];
    if (isNumber(cost.load.usd_per_billion)) made.push("the load's time \u00d7 $" + cost.load.usd_per_hour + " an hour (" + (load.machine || record.machine).instance + ", " + record.machine.region + ", " + cost.load.price + ")");
    if (isNumber(cost.stored.usd_per_month_per_billion)) made.push("the stored bytes \u00d7 $" + cost.stored.usd_per_gb_month + " a GB-month (" + cost.stored.store + ", " + record.machine.region + ", " + cost.stored.price + ")");
    const not = [cost.load.why_not ? "No machine time is given: " + cost.load.why_not + "." : null,
      cost.stored.why_not && cost.stored.why_not !== cost.load.why_not ? "No month stored is given: " + cost.stored.why_not + "." : cost.stored.why_not ? "No month stored is given, for the same reason." : null].filter(Boolean);
    blocks.push(el("p", { class: "notes cost" }, el("strong", { text: "Cost, as arithmetic. " }),
      made.length ? "Not a bill: " + made.join(", and ") + ", each for a billion " + test.unit.many + ". List prices as read on " + day(index.prices.read) + ". " + index.prices.gb + " " + index.prices.left_out + " " : null,
      not.join(" ")));
  }
  if (asked && asked.families && set.families.length) {
    const hasCached = Object.values(asked.families).some((family) => isNumber(family.cached_ms));
    blocks.push(el("div", { class: "inner-scroll" }, el("table", { class: "inner" },
      el("thead", null, el("tr", null, el("th", { scope: "col", text: "Family" }), el("th", { scope: "col", text: "Answered" }), el("th", { scope: "col", text: "Cold ms" }), el("th", { scope: "col", text: "Warm ms" }), hasCached ? el("th", { scope: "col", text: "Cached ms" }) : null)),
      el("tbody", null, set.families.map((family) => {
        const mine = asked.families[family.id] || {};
        return el("tr", null, el("td", { text: family.label }), el("td", { text: isNumber(mine.asked) ? mine.asked + " of " + mine.of : "" }),
          el("td", null, ms(mine.cold_ms) || dash()), el("td", null, ms(mine.warm_ms) || dash()), hasCached ? el("td", null, ms(mine.cached_ms) || dash()) : null);
      })))));
  }
  if (asked && asked.families && set.families.length) blocks.push(csvLinks([["the families' means of every record,", csvOf(size, set).families]]));
  if (asked && asked.rule) blocks.push(el("ul", { class: "notes" }, el("li", { text: asked.rule })));
  if (load.twice) {
    // The record's own words on a load that was sent twice, and on what else was writing to its bucket each time.
    const sharing = load.twice.sharing || {};
    blocks.push(el("ul", { class: "notes" }, [...(load.twice.is || []),
      sharing.first ? "What else was writing to the bucket during the first load: " + sharing.first : null,
      sharing.second ? "What else was writing to it during the second: " + sharing.second : null].filter(Boolean).map((text) => el("li", { text }))));
  }
  if ((record.unlike_ours || []).length) {
    // The record's own list of what is not as Siglake's record has it.
    blocks.push(el("ul", { class: "notes" }, el("li", { class: "lead", text: "Not as Siglake's record, in this record's words:" }), record.unlike_ours.map((text) => el("li", { text }))));
  }
  const notes = [...(record.notes || []), ...((asked && asked.notes) || [])];
  if (notes.length) blocks.push(el("ul", { class: "notes" }, notes.map((note) => el("li", { text: note }))));
  if (record.origin.files && record.origin.files.length) {
    blocks.push(el("p", { class: "sources" }, "The publisher's files these figures were read from: ",
      record.origin.files.flatMap((file, at) => [at ? ", " : null, el("a", { href: file.url, rel: "noopener", title: "SHA-256 " + file.sha256, text: file.label.toLowerCase() })]), "."));
  }
  if (earlier.length) {
    blocks.push(el("div", { class: "inner-scroll" }, el("table", { class: "inner" },
      el("thead", null, el("tr", null, el("th", { scope: "col", text: "Earlier records" }), el("th", { scope: "col", text: "Version" }), el("th", { scope: "col", text: "Machine" }), el("th", { scope: "col", text: test.unit.many + "/s" }), el("th", { scope: "col", text: "Bytes a " + test.unit.one }), el("th", { scope: "col", text: "Cold ms" }), el("th", { scope: "col", text: "Warm ms" }))),
      el("tbody", null, earlier.map((old) => {
        const then = (old.sets[set.id] || {}).latency || {};
        return el("tr", null, el("td", { text: day(old.date) }), el("td", { text: old.version || "" }), el("td", { text: old.machine.instance || "" }),
          el("td", null, rate(old.load.per_s) || dash()), el("td", null, perUnit(old.stored.per_unit) || dash()), el("td", null, ms(then.cold_ms) || dash()), el("td", null, ms(then.warm_ms) || dash()));
      })))));
  }
  return blocks;
}

function answerCell(answer, scale, best) {
  if (!answer) return el("td", { class: "empty" });
  if (answer.status !== "right" && answer.status !== "published") {
    const counted = isNumber(answer.answered) && isNumber(answer.requests);
    return el("td", { class: "empty" }, el("span", { class: stateClass(answer.status), title: answer.reason || null, text: answer.status }),
      answer.to_the_second ? el("span", { class: "under", text: "the truth's to the second" }) : null,
      answer.note ? el("span", { class: "under", title: answer.note, text: "said with a difference" }) : null,
      isNumber(answer.ended_with_error) ? el("span", { class: "under", text: "its own error in " + answer.ended_with_error + " of " + answer.requests + " requests" }) : null,
      counted ? el("span", { class: "under", text: answer.answered + " of " + answer.requests + (answer.requests === 1 ? " request" : " requests") + " answered" }) : null);
  }
  const figure = answer[state.by + "_ms"];
  // A right answer to a question that was put with a difference says so under its time; the question's detail names the difference.
  return el("td", { class: best ? "best" : null }, isNumber(figure) ? el("span", { class: "ms", text: ms(figure) }) : dash(), track(scale, answer, { small: true, by: state.by }),
    answer.note ? el("span", { class: "under", title: answer.note, text: "said with a difference" }) : null);
}

// A list of question ids in words, or their number where they are too many to read.
const named = (ids, unit) => (ids.length > 12 ? ids.length + " " + unit.many : ids.length === 1 ? ids[0] : ids.slice(0, -1).join(", ") + " and " + ids[ids.length - 1]);

function aheadAndBehind(name, first, compared, behind, set, others) {
  const parts = [name + " has the least " + state.by + " time on " + first + " of the " + compared + " " + (compared === 1 ? set.unit.one : set.unit.many) + " listed with a time."];
  if (behind.every.length) parts.push((others === 1 ? "The other engine here is faster on " : "Every other engine here is faster on ") + named(behind.every, set.unit) + ".");
  if (behind.some.length) parts.push((behind.every.length ? "Another is faster on " : "Another engine is faster on ") + named(behind.some, set.unit) + ".");
  if (behind.none.length) parts.push("It gave no right answer to " + named(behind.none, set.unit) + ".");
  return parts.join(" ");
}

function drawQuestions(now) {
  const { test, set, rows, questions, families } = now;
  const shown = rows.filter((row) => row.asked && !row.also);
  const scale = scaleOf(shown.flatMap((row) => Object.values(row.asked.questions).flatMap((answer) => [answer.cold_ms, answer.warm_ms])));
  const columns = 2 + shown.length;
  const head = el("tr", null,
    el("th", { class: "id", scope: "col" }, el("span", { class: "sr", text: "Id" })),
    el("th", { scope: "col", text: capital(set.unit.one) }),
    shown.map((row) => el("th", { class: "engine" + (row.record.origin.kind === "own" ? " ours" : ""), scope: "col" }, nameOf(row.record), el("span", { class: "under", text: state.by + " ms" }))));
  const body = el("tbody");
  // How many of the listed questions each record has the least time on: the count of the marks in its column.
  // Counted only where every record shown is a run of this repository's harness or Siglake's own, not beside a publisher's figures.
  // Nor where one of them is of one asking and another of the test's rounds: no least time is marked there either.
  const askedAlike = new Set(shown.map((row) => once(row.asked))).size <= 1;
  // Nor by warm where one of them keeps what it has read and another reads from the store again.
  const warmAlike = state.by !== "warm" || new Set(shown.map((row) => kept(row.asked))).size <= 1;
  const alike = shown.length > 1 && askedAlike && warmAlike && shown.every((row) => row.record.origin.kind !== "published");
  const firsts = shown.map(() => 0);
  let compared = 0;
  // Where the record of Siglake's own is not the one with the least time, by question: said under the table as plainly as where it is.
  const ours = shown.findIndex((row) => row.record.origin.kind === "own");
  const behind = { some: [], every: [], none: [] };
  let family = null;
  for (const question of questions) {
    if (question.family !== family && question.family) {
      family = question.family;
      const entry = families.get(family) || { label: family, count: 0 };
      body.append(el("tr", { class: "family" },
        el("th", { colspan: "2", scope: "rowgroup" }, entry.label, el("span", { class: "count", text: String(entry.count) }), entry.note ? el("span", { class: "about", text: entry.note }) : null),
        shown.map((row) => {
          const mine = (row.asked.families || {})[family] || {};
          const figure = mine[state.by + "_ms"];
          // A mean over fewer questions than the family has says over how many.
          const part = isNumber(mine.asked) && mine.asked < mine.of ? mine.asked + " of " + mine.of : null;
          return el("td", { title: "Mean over this family" }, isNumber(figure) ? [ms(figure), part ? el("span", { class: "under", text: "over " + part }) : null] : part || "");
        })));
    }
    const answers = shown.map((row) => row.asked.questions[question.id] || null);
    const figures = answers.map((answer) => (answer && (answer.status === "right" || answer.status === "published") ? answer[state.by + "_ms"] : null));
    const least = Math.min(...figures.filter(isNumber));
    if (alike && Number.isFinite(least)) {
      compared += 1;
      figures.forEach((figure, position) => { if (figure === least) firsts[position] += 1; });
    }
    if (alike && ours >= 0 && answers[ours]) {
      const others = figures.filter((figure, position) => position !== ours);
      if (!isNumber(figures[ours])) behind.none.push(question.id + " (" + answers[ours].status + ")");
      else if (others.length && others.every((figure) => isNumber(figure) && figure < figures[ours])) behind.every.push(question.id);
      else if (others.some((figure) => isNumber(figure) && figure < figures[ours])) behind.some.push(question.id);
    }
    const at = state.q === question.id;
    const open = at && state.open;
    body.append(el("tr", { class: "q" + (at ? " at" : ""), "data-q": question.id, onclick: (event) => { if (!event.target.closest("button")) show({ q: question.id, open: !open }); } },
      el("td", { class: "id", text: question.name === null && test.sets.length === 1 && !/^[A-Za-z]\d+$/.test(question.id) ? "" : question.id }),
      el("td", { class: "what" },
        el("button", { type: "button", "aria-expanded": String(open), "data-id": "q:" + question.id, onclick: () => show({ q: question.id, open: !open }) },
          question.description || question.name || question.id,
          question.name || !/^[A-Za-z]\d+$/.test(question.id) ? el("span", { class: "name under", text: question.name || question.id }) : null)),
      answers.map((answer, position) => answerCell(answer, scale, shown.length > 1 && askedAlike && warmAlike && isNumber(figures[position]) && figures[position] === least))));
    if (open) body.append(el("tr", { class: "detail" }, el("td", { colspan: String(columns) }, el("div", { class: "stick" }, questionDetail(now, question, shown)))));
  }
  if (!questions.length) body.append(el("tr", null, el("td", { colspan: String(columns), class: "none-yet", text: "No " + set.unit.one + " matches. Press Esc to clear the filter." })));
  const chips = set.families.length > 1 && set.families.length <= 6 ? segment("Family", "F", [{ id: "", label: "All" }, ...set.families.map((entry) => ({ id: entry.id, label: entry.label }))], state.family || "", (id) => show({ family: id || null }), "family") : null;
  return el("section", { id: "questions" },
    el("h2", null, capital(set.unit.many), kbd("Q"),
      el("span", { class: "sub", text: questions.length === set.count ? set.count + " in all" : questions.length + " of " + set.count })),
    el("div", { class: "tools" },
      el("label", { class: "filter" }, kbd("/"), el("span", { class: "sr", text: "Filter the " + set.unit.many }),
        el("input", { id: "filter", type: "search", placeholder: "Filter the " + set.unit.many, value: state.filter, autocomplete: "off", spellcheck: "false", oninput: (event) => show({ filter: event.target.value }) })),
      chips,
      el("span", { class: "quiet hint" }, kbd("J"), " ", kbd("K"), " move, ", kbd("Enter"), " opens")),
    el("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": capital(set.unit.many) },
      el("table", { class: "questions" }, el("thead", null, head), body,
        compared ? el("tfoot", null, el("tr", null, el("td", { class: "id" }),
          el("th", { scope: "row", text: "Least " + state.by + " time of these, among the " + compared + " " + (compared === 1 ? set.unit.one : set.unit.many) + " listed with a time" }),
          firsts.map((many) => el("td", { text: String(many) })))) : null)),
    markLines(shown.map((row) => row.record)),
    compared && ours >= 0 ? el("p", { class: "ahead" }, aheadAndBehind(nameOf(shown[ours].record), firsts[ours], compared, behind, set, shown.length - 1)) : null,
    !askedAlike ? el("p", { class: "ahead" }, "No least time is marked or counted here: " + shown.filter((row) => once(row.asked)).map((row) => nameOf(row.record)).join(" and ") + " was asked once and cold, and the others by rounds.") : null,
    askedAlike && !warmAlike ? el("p", { class: "ahead" }, "No least warm time is marked or counted here: " + shown.filter((row) => kept(row.asked)).map((row) => nameOf(row.record)).join(" and ") + " keeps what it has read between requests, and the others read from the store again.") : null,
    csvLinks([["every " + set.unit.one + "'s times and answer for every record,", csvOf(now.size, set).questions]]));
}

function questionDetail({ set }, question, shown) {
  const blocks = [];
  if (question.description) blocks.push(el("p", { class: "asked", text: question.description + (question.name ? " (" + question.name + ")" : "") }));
  if (shown.length) {
    const hasCached = shown.some((row) => isNumber((row.asked.questions[question.id] || {}).cached_ms));
    const hasReads = shown.some((row) => isNumber((row.asked.questions[question.id] || {}).cold_gets));
    blocks.push(el("div", { class: "inner-scroll" }, el("table", { class: "inner" },
      el("thead", null, el("tr", null, el("th", { scope: "col", text: "Engine" }), el("th", { scope: "col", text: "Cold ms" }), el("th", { scope: "col", text: "Warm ms" }), hasCached ? el("th", { scope: "col", text: "Cached ms" }) : null,
        hasReads ? [el("th", { scope: "col", text: "Cold requests" }), el("th", { scope: "col", text: "Cold bytes" }), el("th", { scope: "col", text: "Warm requests" }), el("th", { scope: "col", text: "Warm bytes" })] : null,
        el("th", { scope: "col", text: "Answer" }))),
      el("tbody", null, shown.map((row) => {
        const answer = row.asked.questions[question.id];
        if (!answer) return el("tr", null, el("td", { text: nameOf(row.record) }), el("td", { colspan: String(3 + (hasCached ? 1 : 0) + (hasReads ? 4 : 0)), class: "none-yet", text: "no record of it" }));
        const status = answer.status === "published" ? el("span", { class: "none-yet", text: "as published" })
          : el("span", { class: stateClass(answer.status), title: answer.reason || null }, answer.status + (isNumber(answer.requests) ? ", " + answer.answers_equal + " of " + answer.requests + (row.asked.compared ? " compared answers" : " requests") : ""));
        return el("tr", null, el("td", { text: nameOf(row.record) }), el("td", null, ms(answer.cold_ms) || dash()), el("td", null, ms(answer.warm_ms) || dash()), hasCached ? el("td", null, ms(answer.cached_ms) || dash()) : null,
          hasReads ? [el("td", null, count(answer.cold_gets) || dash()), el("td", null, megabytes(answer.cold_bytes) || dash()), el("td", null, count(answer.warm_gets) || dash()), el("td", null, megabytes(answer.warm_bytes) || dash())] : null,
          el("td", null, status));
      })))), markLines(shown.map((row) => row.record)));
    const reasons = shown.map((row) => [nameOf(row.record), (row.asked.questions[question.id] || {}).reason]).filter(([, reason]) => reason);
    // What a record says of how the question was put to its engine, where that differs from the question's own words.
    const differences = shown.map((row) => [nameOf(row.record), (row.asked.questions[question.id] || {}).note]).filter(([, note]) => note);
    const lines = differences.map(([name, note]) => name + ", said with a difference: " + note).concat(reasons.map(([name, reason]) => name + ": " + reason));
    if (lines.length) blocks.push(el("ul", { class: "notes" }, lines.map((text) => el("li", { text }))));
  }
  const forms = set.forms.filter((form) => question.forms[form.id]);
  if (forms.length) {
    const chosen = forms.find((form) => form.id === state.form) || forms.find((form) => form.id === "siglake") || forms[0];
    const written = question.forms[chosen.id];
    blocks.push(el("div", { class: "forms" },
      segment("As asked of", "L", forms, chosen.id, (id) => show({ form: id }), "form"),
      written.text ? el("pre", { class: "sql", tabindex: "0" }, el("code", { text: written.text })) : el("p", { class: "notes", text: written.cannot_be_said || "Not asked: " + written.not_asked }),
      written.note ? el("p", { class: "notes", text: written.note }) : null,
      set.forms_note ? el("p", { class: "notes", text: set.forms_note }) : null));
  }
  return blocks;
}

function drawCorpus({ test }) {
  const corpus = test.corpus || {};
  const side = [];
  if ((corpus.facts || []).length) side.push(el("dl", { class: "pairs" }, corpus.facts.map((fact) => [el("dt", { text: fact.label }), el("dd", null, fact.value, fact.note ? el("span", { class: "note" }, " (" + fact.note + ")") : null)])));
  if (test.sizes.length > 1 || test.sizes.some((size) => size.facts.length)) {
    side.push(el("h3", { text: test.sizes.length > 1 ? "Sizes" : "Size" }), el("dl", { class: "pairs" }, test.sizes.map((size) => [el("dt", { text: size.label }),
      el("dd", null, [isNumber(size.units) ? count(size.units) + " " + test.unit.many : null, ...size.facts.map((fact) => fact.label + ": " + fact.value)].filter(Boolean).join("; "), size.estimated ? el("span", { class: "note" }, " (estimates until the size is made)") : null)])));
  }
  if ((corpus.recipe || []).length) {
    side.push(el("h3", { text: "How to make it" }), el("ul", { class: "links" }, corpus.recipe.map((entry) =>
      // An entry is a link where it has an address, or a path that the importer found in the repository; else it is its words.
      el("li", null, entry.href || entry.path ? el("a", { href: entry.href || inRepository(entry.path), rel: "noopener" }, entry.label) : entry.label,
        entry.path ? el("span", { class: "note" }, " " + entry.path) : entry.note ? el("span", { class: "note" }, ": " + entry.note) : null))));
  }
  return el("section", { id: "corpus" },
    el("h2", null, "The corpus", kbd("C")),
    el("div", { class: "prose" }, el("div", null, test.about.map((text) => el("p", { text }))), el("div", null, side)));
}

// Each marked record of the size on screen, as it states its mark: what differed, why, how to read its figures and where the earlier attempt's evidence is.
function markedRecords({ test, size }) {
  const marked = size.records.filter((record) => record.marked);
  if (!marked.length) return null;
  const line = (term, ...words) => el("li", null, el("strong", { text: term + ": " }), words);
  return [el("h3", { text: "Records with a mark" }), el("p", { text: index.terms.mark }), marked.map((record) => el("div", { class: "marked-record" },
    el("p", null, el("strong", { text: "* " + record.name + ", " + test.name + " at " + size.label })),
    record.marked.map((mark) => {
      const earlier = mark.earlier_attempt;
      return el("ul", { class: "notes" }, line("What differed", mark.differs.join(" ")), line("Why", mark.why), mark.means ? line("What it means", mark.means) : null, line("Reading its figures", mark.reading),
        earlier ? line("The earlier attempt", "a load of " + count(earlier.units) + " " + test.unit.many + " on " + earlier.machine + ", " + day(earlier.date) + ", which did not complete. " + earlier.ended + " Its record: ",
          el("a", { href: inRepository(earlier.path), rel: "noopener" }, earlier.path), ".") : null);
    })))];
}

function drawMethod(now) {
  const { test, size } = now;
  const maker = index.site.maker;
  const left = [el("h3", { text: "Who measured this" }), maker.about.map((text) => el("p", { text })),
    el("p", null, "A correction to an engine's setup is welcome as an ", el("a", { href: index.site.repository + "/issues", rel: "noopener" }, "issue in the repository"), ".")];
  for (const entry of test.sets) {
    if (!entry.rule && !entry.compared) continue;
    left.push(el("h3", { text: test.sets.length > 1 ? "The " + entry.label : "The rule" }), entry.rule ? el("p", { text: entry.rule }) : null, entry.compared ? el("p", { text: entry.compared }) : null);
  }
  if ((test.method || []).length) left.push(el("h3", { text: "The runs" }), test.method.map((text) => el("p", { text })));
  left.push(markedRecords(now));
  if (test.published) {
    const published = test.published;
    left.push(el("h3", { text: "What the published figures are" }),
      el("p", null, "The published figures are those of ", el("a", { href: published.benchmark_url, rel: "noopener" }, published.publisher), ", read at revision " + String(published.data_revision || "").slice(0, 7) + " of its data. How this site worked them out, in this site's words:"),
      Object.values(published.definitions).map((text) => el("p", { text })));
  }
  const priced = index.prices ? " List prices as read on " + day(index.prices.read) + ". " + index.prices.left_out : "";
  const terms = el("dl", { class: "terms" }, Object.entries(index.terms).filter(([term]) => term !== "mark" || size.records.some((record) => record.marked)).map(([term, meaning]) => [el("dt", { text: capital(term) }), el("dd", { text: meaning + (term === "cost" ? priced : "") })]));
  return el("section", { id: "method" },
    el("h2", null, "How it was measured", kbd("M")),
    el("div", { class: "prose" }, el("div", null, left), el("div", null, el("h3", { text: "Words used here" }), terms)));
}

function drawFoot({ test }) {
  const listed = index.tests.find((entry) => entry.id === test.id);
  const maker = index.site.maker;
  foot.replaceChildren(
    el("p", null, "Measured by ", el("a", { href: maker.href, rel: "noopener" }, maker.name), ", " + maker.line + "."),
    el("p", { text: index.site.about }),
    el("p", null, "Every figure on this page is read from ", el("a", { href: "data/index.json" }, "data/index.json"), " and ", el("a", { href: listed.file, id: "data-file" }, listed.file),
      ", which name the SHA-256 of each file they were made from. The importer and the tests' definitions are in the ", el("a", { href: index.site.repository, rel: "noopener" }, "repository"), "."));
}

// ------------------------------------------------------------ keys

function step(list, current, by) {
  if (!list.length) return null;
  const at = list.indexOf(current);
  return list[at < 0 ? (by > 0 ? 0 : list.length - 1) : (at + by + list.length) % list.length];
}

const jump = (id) => { const target = document.getElementById(id); if (target) target.scrollIntoView({ block: "start" }); };

const keys = [
  { keys: ["1", "2", "3", "4"], shown: "1 to 4", does: "Choose a test" },
  { keys: ["s"], shown: "S", does: "Next size of the test", run: () => { const { test, size } = parts(); if (test.sizes.length > 1) show({ size: step(test.sizes.map((entry) => entry.id), size.id, 1), engine: null }); } },
  { keys: ["a"], shown: "A", does: "Next set of questions", run: () => { const { test, set } = parts(); if (test.sets.length > 1) show({ set: step(test.sets.map((entry) => entry.id), set.id, 1), q: null, open: false, family: null, form: null }); } },
  { keys: ["w"], shown: "W", does: "Rank and show by cold or by warm", run: () => show({ by: state.by === "cold" ? "warm" : "cold" }) },
  { keys: ["e"], shown: "E", does: "Open the next engine's record (Shift for the one before)", run: (event) => { const { rows } = parts(); const next = step(rows.map((row) => row.id), state.engine, event.shiftKey ? -1 : 1); if (next) show({ engine: next }, { scroll: '[data-id="engine:' + next + '"]' }); } },
  { keys: ["j", "k"], shown: "J K", does: "Next and previous question", run: (event, key) => { const { questions } = parts(); const next = step(questions.map((question) => question.id), state.q, key === "j" ? 1 : -1); if (next) show({ q: next }, { scroll: 'tr[data-q="' + next + '"]' }); } },
  { keys: ["Enter", "o"], shown: "Enter", does: "Open or close the question", run: () => { if (state.q) show({ open: !state.open }, { scroll: 'tr[data-q="' + state.q + '"]' }); } },
  { keys: ["l"], shown: "L", does: "Next engine's form of the open question (Shift for the one before)", run: (event) => { if (!state.q || !state.open) return; const { set } = parts(); const question = set.questions.find((entry) => entry.id === state.q); const forms = set.forms.filter((form) => question.forms[form.id]).map((form) => form.id); const now = forms.includes(state.form) ? state.form : forms.includes("siglake") ? "siglake" : forms[0]; show({ form: step(forms, now, event.shiftKey ? -1 : 1) }); } },
  { keys: ["f"], shown: "F", does: "Next family of questions, then all (Shift for the one before)", run: (event) => { const { set } = parts(); if (set.families.length > 1 && set.families.length <= 6) show({ family: step([null, ...set.families.map((family) => family.id)], state.family, event.shiftKey ? -1 : 1) }); } },
  { keys: ["/"], shown: "/", does: "Filter the questions", run: () => { const input = document.getElementById("filter"); if (input) { input.focus(); input.select(); } } },
  { keys: ["Escape"], shown: "Esc", does: "Close what is open, then clear the filter", run: () => { if (state.open) show({ open: false }); else if (state.engine) show({ engine: null }); else if (state.filter || state.family) show({ filter: "", family: null }); else if (state.q) show({ q: null }); } },
  { keys: ["r"], shown: "R", does: "Go to the standings", run: () => jump("standings") },
  { keys: ["q"], shown: "Q", does: "Go to the questions", run: () => jump("questions") },
  { keys: ["c"], shown: "C", does: "Go to the corpus", run: () => jump("corpus") },
  { keys: ["m"], shown: "M", does: "Go to how it was measured", run: () => jump("method") },
  { keys: ["d"], shown: "D", does: "Open the test's data file", run: () => { const link = document.getElementById("data-file"); if (link) location.assign(link.href); } },
  { keys: ["t"], shown: "T", does: "Light or dark", run: () => turnTheme() },
  { keys: ["?"], shown: "?", does: "Show these keys", run: () => (help.open ? help.close() : help.showModal()) },
];

// The sun and moon show the theme by the stylesheet alone; what a press will do is said here, for a pointer
// that rests on the button and for a reader that speaks it.
const themeButton = document.getElementById("theme");
function sayTheme() {
  const label = document.documentElement.dataset.theme === "light" ? "Switch to dark theme" : "Switch to light theme";
  themeButton.setAttribute("aria-label", label);
  themeButton.title = label + " (T)";
}
function turnTheme() {
  const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem("theme", next); } catch (error) { /* the choice lasts for this page */ }
  sayTheme();
}
sayTheme();

window.addEventListener("keydown", (event) => {
  if (!index || event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return;
  const target = event.target;
  if (target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement) {
    if (event.key === "Escape") { if (state.filter) show({ filter: "" }).then(() => document.getElementById("main").focus({ preventScroll: true })); else target.blur(); }
    if (event.key === "Enter") target.blur();
    return;
  }
  if (help.open) { if (event.key === "?") { help.close(); event.preventDefault(); } return; }
  if (event.key === "Enter" && target instanceof Element && target.closest("button, a, summary")) return;
  const key = event.key.length === 1 ? event.key.toLowerCase() : event.key;
  const test = index.tests.find((entry) => entry.key === key);
  if (test) { event.preventDefault(); show({ test: test.id, size: null, set: null, engine: null, q: null, open: false, family: null, filter: "", form: null }); return; }
  const bound = keys.find((entry) => entry.run && entry.keys.includes(key));
  if (!bound) return;
  event.preventDefault();
  bound.run(event, key);
});

themeButton.addEventListener("click", turnTheme);
document.getElementById("show-keys").addEventListener("click", () => help.showModal());
document.getElementById("help-keys").replaceChildren(...keys.flatMap((entry) => [el("dt", null, entry.shown.split(" ").flatMap((word, at) => [at ? " " : null, word === "to" ? "to" : kbd(word)])), el("dd", { text: entry.does })]));
window.addEventListener("popstate", () => { fromUrl(); show(); });

async function start() {
  try {
    const response = await fetch("data/index.json");
    if (!response.ok) throw new Error("data/index.json answered " + response.status);
    index = await response.json();
  } catch (error) {
    view.replaceChildren(el("p", { class: "failed" }, "The list of tests could not be read (" + error.message + "). Reload the page to try again."));
    return;
  }
  for (const [id, href] of [["link-docs", index.site.docs], ["link-repository", index.site.repository]]) {
    const link = document.getElementById(id);
    link.href = href;
    link.hidden = false;
  }
  fromUrl();
  await show();
}

start();
