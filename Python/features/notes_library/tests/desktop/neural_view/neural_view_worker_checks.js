/* Run the shipped query and layout code with the browser worker's message API. */
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const root = path.resolve(__dirname, "../../../../../features/notes_library/neural_view/assets");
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
send({kind: "choose", id: vm.runInContext('tagId("work/graph")', runtime)});
assert.equal(latest("selected").node.path, "#work/graph");
assert.deepEqual(Array.from(latest("selected").nearby, note => note.id), ["A.md"]);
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
// Model a large gap from an earlier layout, such as after a filter change.
vm.runInContext(`(() => {
  const right = neighborhoodsById.get(nodes[50].group);
  for (const i of right.members)
    positions[i * 2] += 500;
  right.anchor[0] += 500;
  sendFrame();
})()`, runtime);
const seeded = latest("frame").xy;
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
function pocket(start, end, xy = final.xy) {
  const points = Array.from({length: end - start}, (_, i) =>
    [xy[2 * (start + i)], xy[2 * (start + i) + 1]]);
  const x = points.reduce((sum, p) => sum + p[0], 0) / points.length;
  const y = points.reduce((sum, p) => sum + p[1], 0) / points.length;
  const radius = points.reduce((sum, p) => sum + Math.hypot(p[0] - x, p[1] - y), 0) / points.length;
  return {x, y, radius};
}
const leftPocket = pocket(0, 50), rightPocket = pocket(50, 100);
const startedA = pocket(0, 50, seeded), startedB = pocket(50, 100, seeded);
const separation = Math.hypot(leftPocket.x - rightPocket.x, leftPocket.y - rightPocket.y);
const pocketRadii = leftPocket.radius + rightPocket.radius;
assert.ok(separation > pocketRadii * 1.12, "the bridged hubs remain separate");
assert.ok(separation < pocketRadii * 1.38, "the bridged pockets settle close together");
assert.ok(separation < .88 * Math.hypot(startedA.x - startedB.x, startedA.y - startedB.y),
          "the pockets move closer as the layout settles");

// Unlinked notes should share the outskirts of the real pockets without
// acquiring fabricated edges or filling a distant cloud.
const loose = Array.from({length: 40}, (_, i) => ({
  ...c, id: "Loose-" + i, path: "Loose-" + i, links: []
}));
settings({tags: false, existing: true, orphans: true});
data("reset", []);
data("rows", [...cluster, ...loose]);
data("complete", {});
const looseScene = latest("scene");
assert.equal(looseScene.edgeCount, scene.edgeCount);
assert.equal(looseScene.count, cluster.length + loose.length);
for (let i = 0; i < 180; i++)
  send({kind: "tick", generation: looseScene.generation});
const outskirts = vm.runInContext(`(() => {
  const sites = new Set(orphans.map(n => n.orphanSite));
  const gaps = nodes.flatMap((n, i) => n.orphanSite ? [
    Math.min(...[...sites].map(site => Math.hypot(
      positions[2 * i] - site.x, positions[2 * i + 1] - site.y) - site.envelope))
  ] : []);
  return {sites: sites.size, near: gaps.filter(g => g < 45).length};
})()`, runtime);
assert.equal(outskirts.sites, 2);
assert.ok(outskirts.near >= 38, "the loose notes stay near the connected pockets");
settings({tags: false, existing: true, orphans: false});
assert.equal(latest("scene").count, cluster.length);
settings({tags: false, existing: true, orphans: true});
data("reset", []);
data("rows", loose.map(n => ({...n, id: "Unlinked-" + n.id})));
data("complete", {});
assert.ok(Math.max(...latest("frame").xy.map(Math.abs)) < 40, "an unlinked vault starts compact");

// A crowded hub eventually exhausts the nearby search. The fallback must
// pack new pockets elsewhere in two dimensions instead of making a long row.
const spread = vm.runInContext(`(() => {
  const previous = nodes;
  nodes = Array.from({length: 360}, (_, i) => ({seed: initial("Site-" + i)}));
  const sites = new Map(nodes.map((_, id) => [id, {id, radius: id ? 45 : 250,
    connections: new Map(id ? [[0, 1]] : [])}]));
  packNeighborhoods(sites);
  const x = [...sites.values()].map(site => site.x);
  const y = [...sites.values()].map(site => site.y);
  nodes = previous;
  return [(Math.max(...x) - Math.min(...x)), (Math.max(...y) - Math.min(...y))];
})()`, runtime);
assert.ok(Math.max(...spread) < Math.min(...spread) * 2.5, String(spread));

// Dragging a note pulls its linked notes along, like a physical graph.
settings({tags: false, existing: true});
data("reset", []);
data("rows", cluster);
data("complete", {bodies: true});
const dragScene = latest("scene");
for (let i = 0; i < 200; i++)
  send({kind: "tick", generation: dragScene.generation});
assert.equal(latest("frame").moving, false, "the layout settles before the drag");
const hub = vm.runInContext(`nodes.findIndex(n => n.id === "Node-0")`, runtime);
const before = latest("frame").xy;
const hubX = before[2 * hub], hubY = before[2 * hub + 1];
const neighbourMean = xy => {
  let sum = 0, count = 0;
  vm.runInContext("links", runtime).forEach(([a, b]) => {
    const peer = a === hub ? b : b === hub ? a : -1;
    if (peer >= 0) { sum += xy[2 * peer]; count++; }
  });
  return sum / count;
};
const startMean = neighbourMean(before);
send({kind: "grab", x: hubX + 1, y: hubY, radius: 8});
assert.equal(latest("grabbed").i, hub);
assert.equal(latest("frame").moving, true, "grabbing restarts the frame loop");
for (let i = 1; i <= 60; i++) {
  send({kind: "hold", x: hubX + i * 6, y: hubY});
  send({kind: "tick", generation: dragScene.generation});
}
const heldFrame = latest("frame");
assert.ok(Math.abs(heldFrame.xy[2 * hub] - (hubX + 360)) < .01, "the held note stays under the pointer");
assert.equal(heldFrame.moving, true, "the layout stays warm while a note is held");
const followed = (neighbourMean(heldFrame.xy) - startMean) / 360;
if (globalThis.reportFollow) globalThis.reportFollow("follow share " + followed.toFixed(2));
assert.ok(followed > .75, "linked notes follow the dragged note closely: " + followed.toFixed(2));
send({kind: "release"});
for (let i = 0; i < 200; i++)
  send({kind: "tick", generation: dragScene.generation});
assert.equal(latest("frame").moving, false, "the layout settles again after release");
send({kind: "grab", x: 1e6, y: 1e6, radius: 8});
assert.equal(latest("grabbed").i, -1, "empty space holds nothing");
send({kind: "release"});
