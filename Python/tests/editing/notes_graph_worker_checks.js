/* Run the shipped query and layout code with the browser worker's message API. */
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const root = path.resolve(__dirname, "../../features/notes_library/graph_view");
const received = [];
const runtime = vm.createContext({postMessage: m => received.push(m), setInterval, clearInterval});
for (const file of ["query.js", "worker.js"])
  vm.runInContext(fs.readFileSync(path.join(root, file), "utf8"), runtime);
const compile = vm.runInContext("compileSearch", runtime);
const a = {
  id: "A.md",
  kind: "note",
  path: "Folder/A.md",
  body: "case RED\nfox blue\n\n# Next\n- [ ] call red\n- [x] blue",
  scopes: {
    block: [[0, 2], [3, 4], [4, 5], [5, 6]],
    section: [[0, 3], [3, 6]],
    task: [[4, 5, false], [5, 6, true]]
  },
  tags: ["work/graph"],
  properties: {status: "Open", duration: 3, blank: null},
  links: ["B.md"],
  missing: ["Absent"]
};
for (const [query, expected] of [
         ["RED blue", true], ["\"red fox\"", false], ["(file:A OR file:B) -tag:home", true],
         ["path:/folder\\/a/i", false], ["path:/folder\\/a/", true], ["tag:#work", true],
         ["tag:graph", false], ["match-case:Red", false], ["ignore-case:red", true],
         ["line:(red fox)", false], ["block:(RED fox)", true], ["section:(Next call)", true],
         ["task-todo:call", true], ["task-done:call", false], ["block:(call blue)", false],
         ["section:(Next fox)", false], ["[status:Open OR Closed]", true], ["[duration:<5]", true],
         ["[blank:null]", true], ["[/^sta/:Open]", true], ["[(status OR other):Open]", true],
         ["-(tag:work path:folder)", false]]) {
  assert.equal(compile(query).test(a), expected, query);
}
assert.throws(() => compile("\"bad"));
assert.throws(() => compile("file:("));
assert.throws(() => compile("mystery:A"));
assert.equal(compile("tag:work file:A").needsText, false);
assert.equal(compile("block:line").needsText, true);
function send(message) {
  runtime.onmessage({data: message});
}
function data(event, value) {
  const text = JSON.stringify(value), mid = Math.floor(text.length / 2);
  send({kind: "data", event, text: text.slice(0, mid), last: false});
  send({kind: "data", event, text: text.slice(mid), last: true});
}
const base = {
  query: "",
  exclude: "",
  tags: true,
  attachments: false,
  existing: false,
  orphans: true,
  center: 1,
  repel: 1,
  attract: 1,
  distance: 65,
  local: false,
  depth: 1,
  active: "A.md",
  groups: [],
  reduced: false
};
function settings(changes) {
  send({kind: "settings", settings: {...base, ...changes}});
}
function latest(kind) {
  return received.findLast(m => m.kind === kind);
}
const b = {
  ...a,
  id: "B.md",
  path: "B.md",
  links: ["C.md"],
  tags: [],
  missing: []
};
const c = {
  ...b,
  id: "C.md",
  path: "C.md",
  links: []
};
const orphan = {
  ...c,
  id: "Orphan.md",
  path: "Orphan.md"
};
const image = {
  ...c,
  id: "img.jpg",
  path: "img.jpg",
  kind: "attachment"
};
settings({});
data("reset", []);
data("rows", [a, b, c, orphan, image]);
data("complete", {bodies: false});
assert.equal(latest("scene").count, 6);
assert.equal(latest("scene").edgeCount, 4);
settings({local: true, existing: true, tags: false});
assert.equal(latest("scene").count, 2);
settings({local: true, depth: 2, tags: false, existing: true});
assert.equal(latest("scene").count, 3);
settings({attachments: true, orphans: false, existing: true, tags: false});
assert.equal(latest("scene").count, 3);
settings({exclude: "Folder/*", existing: true, tags: false});
assert.equal(latest("scene").count, 3);
settings({query: "content:red"});
assert.ok(latest("contents"));
data("bodies", [["A.md", a.body], ["B.md", "else"], ["C.md", ""], ["Orphan.md", ""]]);
data("complete", {bodies: true});
assert.equal(latest("scene").count, 3);
settings({tags: false, existing: true, groups: [{query: "file:A", color: "#ff0000"}]});
assert.deepEqual(Array.from(latest("scene").attributes.slice(0, 3)), [1, 0, 0]);
send({kind: "tick", generation: latest("scene").generation});
assert.ok(latest("frame").xy.every(Number.isFinite));
data("remove", ["A.md"]);
const beforePublication = latest("scene");
settings({query: "file:B"});
assert.equal(latest("scene"), beforePublication);
settings({tags:false,existing:true});
data("complete", {bodies: true});
assert.equal(latest("scene").count, 3);
data("error", "Access changed");
send({kind: "list", term: "", offset: 0});
assert.equal(latest("list").total, 0);
send({kind: "choose", id: "B.md"});
assert.equal(latest("selected").node, null);

// Two hubs with dense neighborhoods exercise collision, and distinguish degree
// sizing from the layout's seeded spacing of unconnected files.
const cluster = Array.from({length: 100}, (_, i) => ({
  ...c, id: "Node-" + i, path: "Node-" + i,
  links: i === 0 ? ["Node-50"] : i === 50 ? [] : [i < 50 ? "Node-0" : "Node-50"]
}));
settings({tags: false, existing: true});
data("reset", []);
data("rows", cluster);
data("complete", {bodies: true});
const scene = latest("scene");
assert.ok(scene.attributes[3] > scene.attributes[7] * 2);
for (let i = 0; i < 180; i++)
  send({kind: "tick", generation: scene.generation});
const final = latest("frame");
assert.equal(final.moving, false);
assert.ok(final.xy.every(Number.isFinite));
for (let i = 0; i < cluster.length; i++) {
  for (let j = i + 1; j < cluster.length; j++) {
    const distance = Math.hypot(final.xy[i * 2] - final.xy[j * 2],
                                final.xy[i * 2 + 1] - final.xy[j * 2 + 1]);
    assert.ok(distance > 4, `overlapping nodes ${i}, ${j} at ${distance}`);
  }
}
