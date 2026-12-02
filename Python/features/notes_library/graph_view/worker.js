const files = new Map(), chunks = new Map();
let settings = {}, ignores = [], textReady = false, scopesReady = false, asked = "",
    complete = false;
let nodes = [], links = [], positions = new Float32Array(), velocities = new Float32Array();
let frames = 0, chosen = null, generation = 0, stable = new Map();
let chronology = null, historyStep = null;
const layoutSteps = 180;
const tagId = t => "\0tag/" + t, missingId = p => "\0missing/" + p;
function pattern(s) {
  if (s.startsWith("/") && s.endsWith("/") && s.length > 1)
    return new RegExp(s.slice(1, -1), "i");
  const escaped =
      s.replace(/[.+^$\x7b\x7d()|[\]\\]/g, "\\$&").replace(/\*/g, ".*").replace(/\?/g, ".");
  return new RegExp("^(?:" + escaped.replace(/\/$/, "") + ")(?:/|$)", "i");
}
function rgb(s) {
  const n = parseInt(s.slice(1), 16);
  return [(n >> 16 & 255) / 255, (n >> 8 & 255) / 255, (n & 255) / 255];
}
function initial(id) {
  let hash = 2166136261;
  for (let i = 0; i < id.length; i++)
    hash = Math.imul(hash ^ id.charCodeAt(i), 16777619);
  function next() {
    hash ^= hash << 13;
    hash ^= hash >>> 17;
    hash ^= hash << 5;
    return (hash >>> 0) / 4294967296;
  }
  // Independent axes and a soft center avoid the original circular seed.
  return [(next() + next() - 1) * 500, (next() + next() - 1) * 420];
}

function neighborhoods(adjacency, index) {
  const groups = nodes.map((_, i) => i), sizes = new Int32Array(nodes.length).fill(1);
  const neighbors = nodes.map(n => [...adjacency.get(n.id)].map(id => index.get(id))
                                                            .filter(i => i !== undefined));
  const limit = Math.max(16, Math.ceil(2.5 * Math.sqrt(nodes.length)));
  // Let strongly linked neighbors choose a shared anchor, without letting a
  // hub absorb the entire vault. The spring pass still sees every edge.
  for (let pass = 0; pass < 5; pass++) {
    let changed = false;
    for (let offset = 0; offset < nodes.length; offset++) {
      const i = pass % 2 ? nodes.length - 1 - offset : offset;
      const current = groups[i], votes = new Map();
      for (const peer of neighbors[i]) {
        const group = groups[peer];
        if (group === current || sizes[group] < limit)
          votes.set(group, (votes.get(group) || 0) + 1 / Math.sqrt(1 + nodes[peer].degree));
      }
      let best = current, score = 0;
      for (const [group, weight] of votes) {
        const support = weight / (1 + .065 * sizes[group]);
        if (support > score || (support === score && group === current)) {
          best = group;
          score = support;
        }
      }
      if (best !== current) {
        sizes[current]--;
        sizes[best]++;
        groups[i] = best;
        changed = true;
      }
    }
    if (!changed)
      break;
  }
  const extent = Math.max(.65, Math.min(2, Math.sqrt(nodes.length / 1100)));
  nodes.forEach((node, i) => {
    const group = groups[i], seed = nodes[group].seed;
    node.group = group;
    node.anchor = seed.map(value => value * extent);
    node.grouped = sizes[group] > 1;
  });
}

function rebuild() {
  if (!complete)
    return;
  const query = compileSearch(settings.query || "");
  const groups =
      (settings.groups || []).filter(g => g.query).map(g => [compileSearch(g.query), rgb(g.color)]);
  const searches = [query, ...groups.map(group => group[0])];
  const needed = !scopesReady && searches.some(q => q.needsScopes) ? "contexts" :
      !textReady && searches.some(q => q.needsText)                ? "contents" :
                                                                     "";
  if (needed) {
    if (asked !== needed)
      postMessage({kind: needed});
    asked = needed;
    return;
  }
  const excluded = [...ignores, ...(settings.exclude || "").split(/\r?\n/)]
                       .map(s => s.trim())
                       .filter(Boolean)
                       .map(pattern);
  const hides = path => excluded.some(r => r.test(path));
  const candidates = new Map(), adjacency = new Map(), edges = [];
  const add = row => {
    candidates.set(row.id, row);
    adjacency.set(row.id, new Set());
  };
  for (const row of files.values()) {
    if (chronology && !chronology.has(row.id))
      continue;
    if ((row.kind === "attachment" && !settings.attachments) || hides(row.path) || !query.test(row))
      continue;
    add(row);
  }
  function edge(a, b) {
    if (a === b || !candidates.has(b))
      return;
    if (edges.length >= 200000)
      throw Error("More than 200,000 links match. Narrow the graph filter.");
    edges.push([a, b]);
    adjacency.get(a).add(b);
    adjacency.get(b).add(a);
  }
  for (const row of files.values()) {
    if (!candidates.has(row.id))
      continue;
    for (const target of row.links)
      edge(row.id, target);
    if (settings.tags)
      for (const tag of row.tags) {
        const id = tagId(tag.toLocaleLowerCase());
        if (!candidates.has(id))
          add({id, path: "#" + tag, kind: "tag", tags: [tag]});
        edge(row.id, id);
      }
    if (!settings.existing)
      for (const path of new Set(row.missing)) {
        if (hides(path) ||
            (!settings.attachments && /\.[^/.]+$/.test(path) &&
             !/\.(md|markdown|canvas)$/i.test(path)))
          continue;
        const id = missingId(path);
        if (!candidates.has(id))
          add({id, path, kind: "missing"});
        edge(row.id, id);
      }
  }
  let scope = null;
  if (settings.local) {
    scope = new Set();
    if (candidates.has(settings.active))
      scope.add(settings.active);
    let level = [...scope];
    for (let d = 0; d < settings.depth && level.length; d++) {
      const next = [];
      for (const id of level)
        for (const neighbor of adjacency.get(id)) {
          if (!scope.has(neighbor)) {
            scope.add(neighbor);
            next.push(neighbor);
          }
        }
      level = next;
    }
  }
  for (let i = 0; i < nodes.length; i++)
    stable.set(nodes[i].id, [positions[2 * i], positions[2 * i + 1]]);
  const index = new Map();
  const nextNodes = [];
  const colors = [];
  const palette = settings.dark ? {
    note: "#8fb2f1",
    canvas: "#e4ac71",
    attachment: "#9aa8ae",
    tag: "#70c7aa",
    missing: "#a6a1b0"
  } :
                                  {
                                    note: "#426aa1",
                                    canvas: "#9b642f",
                                    attachment: "#677780",
                                    tag: "#287f6c",
                                    missing: "#81788a"
                                  };
  for (const [id, row] of candidates) {
    const neighbors = adjacency.get(id);
    const degree = scope ? [...neighbors].filter(id => scope.has(id)).length : neighbors.size;
    if ((scope && !scope.has(id)) ||
        (!settings.orphans && !degree && !(settings.local && id === settings.active)))
      continue;
    if (nextNodes.length >= 24000)
      throw Error("More than 24,000 nodes match. Narrow the graph filter.");
    index.set(id, nextNodes.length);
    const radius = Math.min(14, 1.7 + Math.pow(degree, .65) * 1.0);
    nextNodes.push({id, path: row.path, kind: row.kind, degree, radius, seed: initial(id)});
    const group = groups.find(([q]) => q.test(row));
    colors.push(
        ...(group ? group[1] : rgb(palette[row.kind])), radius);
  }
  nodes = nextNodes;
  neighborhoods(adjacency, index);
  const pairs = [];
  links = [];
  for (const [a, b] of edges)
    if (index.has(a) && index.has(b)) {
      const i = index.get(a), j = index.get(b);
      pairs.push(i, j);
      links.push([i, j]);
    }
  positions = new Float32Array(2 * nodes.length);
  velocities = new Float32Array(positions.length);
  nodes.forEach((n, i) => positions.set(stable.get(n.id) || n.seed.map(
      (value, axis) => n.anchor[axis] + (n.grouped ? value * .28 : 0)), i * 2));
  for (const id of stable.keys())
    if (!files.has(id) && !candidates.has(id))
      stable.delete(id);
  frames = 0;
  generation++;
  const attributes = new Float32Array(colors), endpoints = new Uint32Array(pairs);
  postMessage(
      {
        kind: "scene",
        generation,
        count: nodes.length,
        edgeCount: links.length,
        attributes,
        endpoints
      },
      [attributes.buffer, endpoints.buffer]);
  sendFrame();
  selection(chosen);
}
function sendFrame() {
  const xy = positions.slice();
  postMessage(
      {kind: "frame", generation, xy, moving: frames < layoutSteps && !settings.reduced}, [xy.buffer]);
}
function forceTree() {
  let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity;
  for (let i = 0; i < nodes.length; i++) {
    const x = positions[2 * i], y = positions[2 * i + 1];
    left = Math.min(left, x); right = Math.max(right, x);
    top = Math.min(top, y); bottom = Math.max(bottom, y);
  }
  function cell(ids, left, top, size, depth) {
    const half = size / 2, midX = left + half, midY = top + half;
    const leaf = ids.length <= 8 || depth >= 16;
    const buckets = leaf ? null : [[], [], [], []];
    let x = 0, y = 0;
    for (const i of ids) {
      const px = positions[2 * i], py = positions[2 * i + 1];
      x += px;
      y += py;
      if (!leaf)
        buckets[+(px >= midX) + 2 * +(py >= midY)].push(i);
    }
    return {left, top, size, x: x / ids.length, y: y / ids.length, count: ids.length,
      ids: leaf ? ids : null, children: leaf ? null : buckets.map((bucket, i) => bucket.length ?
        cell(bucket, i & 1 ? midX : left, i & 2 ? midY : top, half, depth + 1) : null)};
  }
  return cell(Array.from(nodes.keys()), left, top, Math.max(1, right - left, bottom - top) + 1, 0);
}
function step() {
  if (frames >= layoutSteps || settings.reduced || !nodes.length)
    return;
  const tree = forceTree(), cooling = Math.max(.12, 1 - frames / layoutSteps);
  const charge = settings.repel * settings.distance * 2.7;
  for (let i = 0; i < nodes.length; i++) {
    const j = 2 * i, x = positions[j], y = positions[j + 1], n = nodes[i];
    const radiusScale = (settings.size ?? 1) * 1.65, maxGap = 5 + (n.radius + 14) * radiusScale;
    const center = settings.center * (n.grouped ? .007 : .0019);
    let fx = (n.anchor[0] - x) * center;
    let fy = (n.anchor[1] - y) * center;
    function push(dx, dy, count, gap = 0) {
      const d2 = dx * dx + dy * dy, distance = Math.max(.001, Math.sqrt(d2));
      const force = Math.min(3, charge * count / (d2 + 90)) + .24 * Math.max(0, gap - distance);
      fx += dx * force / distance;
      fy += dy * force / distance;
    }
    function visit(cell) {
      const dx = x - cell.x, dy = y - cell.y;
      const contains = x >= cell.left && x <= cell.left + cell.size &&
          y >= cell.top && y <= cell.top + cell.size;
      const far = cell.size * 1.42 + maxGap;
      if (!contains && dx * dx + dy * dy > far * far) {
        push(dx, dy, cell.count);
      } else if (cell.ids) {
        for (const k of cell.ids) {
          if (k === i)
            continue;
          const px = x - positions[2 * k], py = y - positions[2 * k + 1];
          push(px || (py === 0 ? Math.sign(i - k) * .01 : 0), py, 1,
               5 + (n.radius + nodes[k].radius) * radiusScale);
        }
      } else {
        for (const child of cell.children)
          if (child) visit(child);
      }
    }
    visit(tree);
    velocities[j] = .68 * velocities[j] + fx * cooling;
    velocities[j + 1] = .68 * velocities[j + 1] + fy * cooling;
  }
  for (const [a, b] of links) {
    const i = 2 * a, j = 2 * b, dx = positions[j] - positions[i],
          dy = positions[j + 1] - positions[i + 1];
    const distance = Math.max(1, Math.hypot(dx, dy));
    const between = nodes[a].group !== nodes[b].group;
    const length = settings.distance * ((between ? 1.7 : .8) + Math.abs(nodes[a].seed[0] - nodes[b].seed[0]) / 880)
        + nodes[a].radius + nodes[b].radius;
    const pull = (distance - length) / distance * (between ? .026 : .075) * settings.attract * cooling;
    const f = pull / Math.sqrt(Math.max(1, Math.min(nodes[a].degree, nodes[b].degree)));
    velocities[i] += dx * f;
    velocities[i + 1] += dy * f;
    velocities[j] -= dx * f;
    velocities[j + 1] -= dy * f;
  }
  for (let i = 0; i < positions.length; i++)
    positions[i] += Math.max(-12, Math.min(12, velocities[i]));
  frames++;
  sendFrame();
}
function selection(id) {
  const i = nodes.findIndex(n => n.id === id);
  chosen = i < 0 ? null : id;
  const nearby = [];
  if (i >= 0)
    for (const [a, b] of links) {
      const peer = a === i ? b : b === i ? a : -1;
      if (peer >= 0 && nearby.length < 24 && !nearby.some(n => n.id === nodes[peer].id))
        nearby.push(nodes[peer]);
    }
  postMessage({kind: "selected", i, node: nodes[i] || null, nearby});
}
function labels(m) {
  const best = [];
  for (let i = 0; i < nodes.length; i++) {
    const n = nodes[i], x = positions[2 * i], y = positions[2 * i + 1];
    if (x < m.x0 || x > m.x1 || y < m.y0 || y > m.y1)
      continue;
    if (best.length < 64 || n.id === chosen || n.degree > best[best.length - 1].degree) {
      best.push({i, path: n.path, radius: n.radius, degree: n.id === chosen ? Infinity : n.degree});
      best.sort((a, b) => b.degree - a.degree);
      if (best.length > 64)
        best.pop();
    }
  }
  postMessage({kind: "labels", items: best});
}
onmessage = ({data: m}) => {
  try {
    if (m.kind === "data") {
      if (["rows", "bodies", "remove"].includes(m.event)) complete = false;
      let chunk = chunks.get(m.event) || [];
      chunk.push(m.text);
      if (!m.last) {
        chunks.set(m.event, chunk);
        return;
      }
      chunks.delete(m.event);
      const data = JSON.parse(chunk.join(""));
      if (m.event === "reset") {
        files.clear();
        complete = false;
        textReady = false;
        scopesReady = false;
        asked = "";
        ignores = data;
      } else if (m.event === "exclusions") {
        ignores = data;
        complete = false;
      } else if (m.event === "remove")
        for (const id of data) {
          files.delete(id);
          stable.delete(id);
        }
      else if (m.event === "rows")
        for (const row of data)
          files.set(row.id, row);
      else if (m.event === "bodies")
        for (const [id, body, scopes] of data) {
          const row = files.get(id);
          if (row)
            Object.assign(row, {body, scopes, lines: null});
        }
      else if (m.event === "complete") {
        complete = true;
        textReady = data.bodies;
        scopesReady = data.scopes;
        rebuild();
      } else if (m.event === "timeline") {
        clearInterval(historyStep);
        const stamp = t => typeof t === "number" ? t * 1000 : Date.parse(t);
        const dated = data.filter(([, t]) => Number.isFinite(stamp(t)))
                          .sort((a, b) => stamp(a[1]) - stamp(b[1]));
        if (!dated.length) {
          postMessage({kind: "invalid", message: "This provider has no file creation dates."});
          return;
        }
        chronology = new Set();
        let at = 0;
        historyStep = setInterval(() => {
          const end = Math.min(dated.length, at + Math.ceil(dated.length / 40));
          while (at < end)
            chronology.add(dated[at++][0]);
          if (at === dated.length) {
            clearInterval(historyStep);
            chronology = null;
            postMessage({kind: "timelineEnd"});
          }
          rebuild();
        }, 110);
      } else if (m.event === "error") {
        complete = false;
        files.clear();
        stable.clear();
        nodes = [];
        links = [];
        chosen = null;
        clearInterval(historyStep);
        generation++;
        postMessage({kind: "failure", message: data});
      }
    } else if (m.kind === "stopTimeline") {
      clearInterval(historyStep);
      chronology = null;
      rebuild();
    } else if (m.kind === "settings") {
      settings = m.settings;
      rebuild();
    } else if (m.kind === "tick" && m.generation === generation)
      step();
    else if (m.kind === "ping")
      postMessage({kind: "pong", serial: m.serial});
    else if (m.kind === "fit" && nodes.length) {
      let left = Infinity, right = -Infinity, top = Infinity, bottom = -Infinity;
      for (let i = 0; i < positions.length; i += 2) {
        left = Math.min(left, positions[i]);
        right = Math.max(right, positions[i]);
        top = Math.min(top, positions[i + 1]);
        bottom = Math.max(bottom, positions[i + 1]);
      }
      postMessage({kind: "bounds", left, right, top, bottom});
    } else if (m.kind === "labels")
      labels(m);
    else if (m.kind === "choose")
      selection(m.id);
    else if (m.kind === "pick") {
      let found = null, nearest = m.radius * m.radius;
      nodes.forEach((n, i) => {
        const d = (positions[2 * i] - m.x) ** 2 + (positions[2 * i + 1] - m.y) ** 2;
        if (d <= nearest) {
          nearest = d;
          found = n.id;
        }
      });
      selection(found);
    } else if (m.kind === "list") {
      const term = m.term.toLowerCase(), matches = [];
      for (const n of nodes)
        if (n.path.toLowerCase().includes(term))
          matches.push(n);
      const offset = Math.min(m.offset, Math.max(0, matches.length - 1));
      postMessage(
          {kind: "list", items: matches.slice(offset, offset + 30), total: matches.length, offset});
    }
  } catch (e) {
    postMessage({kind: "invalid", message: e.message});
  }
};
