// A small stand-in for a browser's document: enough for the page's own code to draw into, and to read back what it drew.
class Node {
  constructor(tag, text = "") {
    this.tagName = tag.toUpperCase();
    this.nodes = [];
    this.text = text;
    this.attributes = new Map();
    this.dataset = {};
    this.style = {};
    this.className = "";
    this.hidden = false;
    this.listeners = {};
  }
  append(...nodes) {
    for (const node of nodes) this.nodes.push(node instanceof Node ? node : new Node("#text", String(node)));
  }
  replaceChildren(...nodes) {
    this.nodes = [];
    this.append(...nodes);
  }
  get childNodes() {
    return this.nodes;
  }
  get textContent() {
    return this.text + this.nodes.map((node) => node.textContent).join("");
  }
  set textContent(text) {
    this.nodes = [];
    this.text = String(text);
  }
  setAttribute(name, value) {
    this.attributes.set(name, String(value));
  }
  getAttribute(name) {
    return this.attributes.get(name) ?? null;
  }
  removeAttribute(name) {
    this.attributes.delete(name);
  }
  addEventListener(name, listener) {
    this.listeners[name] = listener;
  }
  closest() {
    return this;
  }
  querySelector() {
    return new Node("span");
  }
  querySelectorAll() {
    return [];
  }
  getBoundingClientRect() {
    return { width: 0, height: 0, left: 0, right: 0, top: 0, bottom: 0 };
  }
  focus() {}
  scrollIntoView() {
    scrolledTo.push(this);
  }
}

/** Every element the page has scrolled to. */
export const scrolledTo = [];
const held = new Map();
globalThis.document = {
  createElement: (tag) => new Node(tag),
  createDocumentFragment: () => new Node("fragment"),
  getElementById: (id) => {
    if (!held.has(id)) held.set(id, new Node("div"));
    return held.get(id);
  },
};

/**
 * The page itself: its script run from its start over a list of tests and their files, by path, with what each
 * download link then leads to. Its controls are as the page's own HTML has them at first.
 */
export async function openPage(files, address = "") {
  held.clear();
  for (const [id, value] of Object.entries({ "ledger-group": "all", metric: "ms", phase: "cold", order: "id", family: "all", search: "" })) byId(id).value = value;
  const nothing = { addEventListener() {}, scrollTo() {}, observe() {} };
  Object.assign(document, { querySelector: () => new Node("div"), querySelectorAll: () => [], documentElement: new Node("html"), body: new Node("body"), activeElement: null });
  Object.assign(globalThis, {
    window: nothing,
    location: new URL("https://page.test/" + address),
    history: { replaceState() {}, pushState() {} },
    getComputedStyle: () => ({ getPropertyValue: () => "" }),
    ResizeObserver: class { observe() {} },
    HTMLElement: Node,
    fetch: async (path) => ({ ok: path in files, json: async () => structuredClone(files[path]) }),
  });
  const made = new Map();
  URL.createObjectURL = (blob) => (made.set("made:" + made.size, blob), "made:" + (made.size - 1));
  URL.revokeObjectURL = () => {};
  opened += 1;
  await import("../site/assets/site.js?opened=" + opened);
  for (let wait = 0; wait < 200 && byId("overview-view").hidden !== false; wait++) await new Promise((done) => setTimeout(done, 5));
  return { download: (id) => made.get(byId(id).href).text() };
}
let opened = 0;

/** Every element under this one, in the order of the page. */
export function all(node, wanted = () => true) {
  return node.nodes.flatMap((child) => [...(child.tagName !== "#TEXT" && wanted(child) ? [child] : []), ...all(child, wanted)]);
}
/** What a reader sees of an element, a space between one piece and the next. */
export function words(node) {
  if (node.hidden) return "";
  return [node.text, ...node.nodes.map(words)].filter((text) => text.trim()).join(" ").replace(/\s+/g, " ").trim();
}
/** What a reader sees before opening anything: of a closed list or account, its own line and no more. */
export function shown(node) {
  if (node.hidden) return "";
  const seen = node.tagName === "DETAILS" && !node.open ? node.nodes.slice(0, 1) : node.nodes;
  return [node.text, ...seen.map(shown)].filter((text) => text.trim()).join(" ").replace(/\s+/g, " ").trim();
}
/** How many words that is: a sign that stands alone is none. */
export const count = (...nodes) => nodes.map(shown).join(" ").split(" ").filter((word) => /[\p{L}\p{N}]/u.test(word)).length;
export const byId = (id) => document.getElementById(id);
export const hasClass = (name) => (node) => node.className.split(" ").includes(name);
