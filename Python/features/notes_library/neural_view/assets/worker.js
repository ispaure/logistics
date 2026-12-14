const files = new Map(), chunks = new Map();
let settings = {}, ignores = [], textReady = false, scopesReady = false, asked = "",
    complete = false;
let nodes = [], links = [], positions = new Float32Array(), velocities = new Float32Array();
let neighborhoodsById = new Map(), orphans = [];
let frames = 0, chosen = null, generation = 0, stable = new Map();
// A node held under the pointer; its links pull neighbours along while held.
let held = -1, heldId = null, heldAt = [0, 0], heldPrev = [0, 0];
// Notes linked to the held node, with how much of its movement each one takes.
let followers = [], followWeights = [], followSites = [];
// Positions saved from an earlier session; the first layout starts from them.
let restored = false;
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
  const weights = nodes.map(n => n.kind === "note" || n.kind === "canvas" ? 1 : .28);
  const strength = neighbors.map((peers, i) => peers.reduce(
      (sum, peer) => sum + Math.min(weights[i], weights[peer]), 0));
  const volume = Float64Array.from(strength);
  const total = Math.max(1, strength.reduce((sum, value) => sum + value, 0));
  const limit = Math.max(64, Math.ceil(10 * Math.sqrt(nodes.length)));
  // Prefer internal links over the connectivity a community would have by chance.
  // Tags, attachments and missing references still draw their links, but carry
  // less weight so a common tag cannot collapse the actual note communities.
  for (let pass = 0; pass < 12; pass++) {
    let changed = false;
    for (let offset = 0; offset < nodes.length; offset++) {
      const i = pass % 2 ? nodes.length - 1 - offset : offset;
      const current = groups[i], votes = new Map();
      if (!neighbors[i].length)
        continue;
      volume[current] -= strength[i];
      for (const peer of neighbors[i]) {
        const group = groups[peer];
        if (group === current || sizes[group] < limit)
          votes.set(group, (votes.get(group) || 0) + Math.min(weights[i], weights[peer]));
      }
      const scoreFor = (group, weight) => weight - 1.4 * strength[i] * volume[group] / total;
      let best = current, score = scoreFor(current, votes.get(current) || 0);
      for (const [group, weight] of votes) {
        const support = scoreFor(group, weight);
        if (support > score + .0001) {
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
      volume[best] += strength[i];
    }
    if (!changed)
      break;
  }
  mergeSmallNeighborhoods(groups, sizes, neighbors, weights, limit);
  const sites = new Map();
  for (let i = 0; i < nodes.length; i++) {
    if (!neighbors[i].length)
      continue;
    const group = groups[i];
    if (!sites.has(group))
      sites.set(group, {id: group, radius: 14 + 13 * Math.sqrt(sizes[group]), connections: new Map(), members: []});
    const site = sites.get(group);
    site.members.push(i);
    for (const peer of neighbors[i]) {
      const other = groups[peer];
      if (other !== group)
        site.connections.set(other, (site.connections.get(other) || 0) + Math.min(weights[i], weights[peer]));
    }
  }
  packNeighborhoods(sites);
  for (const site of sites.values())
    site.anchor = [site.x, site.y];
  neighborhoodsById = sites;
  nodes.forEach((node, i) => {
    const group = groups[i], site = sites.get(group);
    node.group = group;
    node.anchor = site ? site.anchor : [0, 0];
    node.spread = site ? site.radius : 0;
  });
  placeOrphans(sites);
}

function placeOrphans(sites) {
  orphans = nodes.filter(node => !node.spread).sort((a, b) => a.seed[0] - b.seed[0]);
  const ordered = [...sites.values()];
  const totalRadius = ordered.reduce((sum, site) => sum + site.radius, 0);
  let siteIndex = 0, start = 0, end = ordered[0]?.radius || 0;
  orphans.forEach((node, i) => {
    // Assign space in proportion to each pocket's perimeter.
    while (siteIndex + 1 < ordered.length && (i + .5) * totalRadius >= end * orphans.length) {
      start = i;
      end += ordered[++siteIndex].radius;
    }
    const rank = i - start, site = ordered[siteIndex];
    const angle = rank * 2.39996323 + (site ? nodes[site.id].seed[1] / 80 : 0);
    node.orphanSite = site;
    node.orphanDirection = [Math.cos(angle), Math.sin(angle)];
    node.orphanArea = 34 * (rank + .5);
    node.orphanInset = node.seed[1] / 80;
  });
  updateOrphanAnchors();
}

function updateOrphanAnchors() {
  for (const node of orphans) {
    const site = node.orphanSite;
    const inner = site ? (site.envelope ?? site.radius * .76) + 12 + node.orphanInset : 0;
    const distance = Math.sqrt(inner * inner + node.orphanArea);
    node.anchor[0] = (site?.anchor[0] || 0) + distance * node.orphanDirection[0];
    node.anchor[1] = (site?.anchor[1] || 0) + distance * node.orphanDirection[1];
  }
}

function mergeSmallNeighborhoods(groups, sizes, neighbors, weights, limit) {
  const small = Math.max(10, Math.round(.75 * Math.sqrt(nodes.length)));
  for (let pass = 0; pass < 6; pass++) {
    const connected = new Map(), parent = new Map();
    for (let i = 0; i < nodes.length; i++) {
      const group = groups[i];
      if (sizes[group] >= small)
        continue;
      for (const peer of neighbors[i]) {
        const other = groups[peer];
        if (other === group)
          continue;
        if (!connected.has(group))
          connected.set(group, new Map());
        const tally = connected.get(group);
        tally.set(other, (tally.get(other) || 0) + Math.min(weights[i], weights[peer]));
      }
    }
    for (const [group, candidates] of [...connected].sort(([a], [b]) => sizes[a] - sizes[b])) {
      const size = sizes[group];
      if (size >= small || parent.has(group))
        continue;
      let target = group, score = 0;
      for (const [other, weight] of candidates) {
        if (parent.has(other) || sizes[other] + size > limit || sizes[other] < size ||
            (sizes[other] === size && other > group) || weight < (size < 6 ? .25 : 1.5))
          continue;
        const scoreFor = weight / (1 + .003 * sizes[other]);
        if (scoreFor > score) {
          score = scoreFor;
          target = other;
        }
      }
      if (target !== group) {
        sizes[target] += size;
        sizes[group] = 0;
        parent.set(group, target);
      }
    }
    if (!parent.size)
      break;
    for (let i = 0; i < groups.length; i++) {
      while (parent.has(groups[i]))
        groups[i] = parent.get(groups[i]);
    }
  }
}

function packNeighborhoods(sites) {
  const ordered = [...sites.values()].sort((a, b) => b.radius - a.radius);
  const grid = new Map(), span = 2 * (ordered[0]?.radius || 1) + 26;
  let extent = 0;
  const key = (x, y) => x + "," + y;
  function fits(site, x, y) {
    const cx = Math.floor(x / span), cy = Math.floor(y / span);
    for (let dx = -1; dx <= 1; dx++)
      for (let dy = -1; dy <= 1; dy++)
        for (const peer of grid.get(key(cx + dx, cy + dy)) || []) {
          const links = Math.max(site.connections.get(peer.id) || 0, peer.connections.get(site.id) || 0);
          const gap = site.radius + peer.radius + Math.max(8, 26 / Math.sqrt(1 + links));
          if ((x - peer.x) ** 2 + (y - peer.y) ** 2 < gap * gap)
            return false;
        }
    return true;
  }
  for (const site of ordered) {
    let x = 0, y = 0, weight = 0;
    for (const [id, links] of site.connections) {
      const peer = sites.get(id);
      if (peer?.x !== undefined) {
        x += peer.x * links;
        y += peer.y * links;
        weight += links;
      }
    }
    const [sx, sy] = nodes[site.id].seed, angle = Math.atan2(sy, sx);
    const centerX = weight ? x / weight : sx * extent / 850;
    const centerY = weight ? y / weight : sy * extent / 850;
    [site.x, site.y] = [(extent + site.radius + 52) * Math.cos(angle),
                        (extent + site.radius + 52) * Math.sin(angle)];
    for (let n = 0; n < 560; n++) {
      const near = n < 140, spiral = angle + n * 2.39996323;
      const distance = near ? (22 + site.radius * .34) * Math.sqrt(n)
                            : (extent + site.radius + 80) * Math.sqrt((n - 139) / 420);
      x = (near ? centerX : 0) + Math.cos(spiral) * distance;
      y = (near ? centerY : 0) + Math.sin(spiral) * distance;
      if (fits(site, x, y)) {
        [site.x, site.y] = [x, y];
        break;
      }
    }
    const cell = key(Math.floor(site.x / span), Math.floor(site.y / span));
    if (!grid.has(cell))
      grid.set(cell, []);
    grid.get(cell).push(site);
    extent = Math.max(extent, Math.abs(site.x) + site.radius, Math.abs(site.y) + site.radius);
  }
}

function relaxNeighborhoods() {
  if (!neighborhoodsById.size)
    return;
  let span = 36, meanX = 0, meanY = 0, total = 0;
  for (const site of neighborhoodsById.values()) {
    let x = 0, y = 0, square = 0;
    for (const i of site.members) {
      const px = positions[2 * i], py = positions[2 * i + 1];
      x += px;
      y += py;
      square += px * px + py * py;
    }
    const count = site.members.length;
    site.x = x / count;
    site.y = y / count;
    const variance = Math.max(0, square / count - site.x ** 2 - site.y ** 2);
    // Use the occupied core so the fringes of neighboring pockets can interleave.
    site.envelope = Math.max(8, 4 + 1.06 * Math.sqrt(variance));
    site.dx = site.dy = 0;
    span = Math.max(span, site.envelope * 2 + 18);
    meanX += x;
    meanY += y;
    total += count;
  }
  const grid = new Map(), key = (x, y) => x + "," + y;
  for (const site of neighborhoodsById.values()) {
    site.cx = Math.floor(site.x / span);
    site.cy = Math.floor(site.y / span);
    const cell = key(site.cx, site.cy);
    if (!grid.has(cell))
      grid.set(cell, []);
    grid.get(cell).push(site);
    // A light group-level center pull also compacts disconnected pockets.
    site.dx = (meanX / total - site.x) * .019 * settings.center;
    site.dy = (meanY / total - site.y) * .019 * settings.center;
  }
  function apply(a, b, dx, dy, force) {
    // Larger neighborhoods move less without pinning their smaller neighbors.
    const balance = Math.sqrt(b.members.length) / (Math.sqrt(a.members.length) + Math.sqrt(b.members.length));
    a.dx += dx * force * balance;
    a.dy += dy * force * balance;
    b.dx -= dx * force * (1 - balance);
    b.dy -= dy * force * (1 - balance);
  }
  for (const site of neighborhoodsById.values()) {
    for (const [id, weight] of site.connections) {
      const peer = neighborhoodsById.get(id);
      if (id <= site.id || !peer)
        continue;
      const dx = peer.x - site.x, dy = peer.y - site.y, distance = Math.hypot(dx, dy);
      const gap = Math.max(2, settings.distance * .16 / Math.sqrt(weight));
      const excess = distance - site.envelope - peer.envelope - gap;
      if (excess > 0)
        apply(site, peer, dx, dy, Math.min(.34, .18 + .045 * Math.log1p(weight)) * settings.attract * excess / distance);
    }
    for (let x = site.cx - 1; x <= site.cx + 1; x++)
      for (let y = site.cy - 1; y <= site.cy + 1; y++)
        for (const peer of grid.get(key(x, y)) || []) {
          if (peer.id <= site.id)
            continue;
          const dx = peer.x - site.x, dy = peer.y - site.y, distance = Math.hypot(dx, dy);
          const overlap = site.envelope + peer.envelope + 2 - distance;
          if (overlap > 0)
            apply(site, peer, distance < .001 ? 1 : dx, dy, -.48 * overlap / (distance < .001 ? 1 : distance));
        }
  }
  const heat = Math.max(cooling(), .18 * (1 - frames / layoutSteps));
  for (const site of neighborhoodsById.values()) {
    const gain = heat * Math.min(1, 22 / Math.max(1, Math.hypot(site.dx, site.dy)));
    // The shift is applied over the next four steps, so a pocket glides
    // rather than jumping every fourth frame.
    site.anchor[0] = site.x;
    site.anchor[1] = site.y;
    site.shiftX = site.dx * gain / 4;
    site.shiftY = site.dy * gain / 4;
  }
}

function shiftNeighborhoods() {
  if (!neighborhoodsById.size)
    return;
  for (const site of neighborhoodsById.values()) {
    const dx = site.shiftX || 0, dy = site.shiftY || 0;
    if (!dx && !dy)
      continue;
    site.anchor[0] += dx;
    site.anchor[1] += dy;
    for (const i of site.members) {
      positions[2 * i] += dx;
      positions[2 * i + 1] += dy;
    }
  }
  updateOrphanAnchors();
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
      (value, axis) => n.anchor[axis] + value * n.spread / 460), i * 2));
  for (const id of stable.keys())
    if (!files.has(id) && !candidates.has(id))
      stable.delete(id);
  frames = 0;
  if (restored && complete && nodes.length) {
    // Reopening with saved positions: only a gentle settle for what changed.
    restored = false;
    const known = nodes.reduce((count, n) => count + stable.has(n.id), 0);
    if (known >= nodes.length * .9)
      frames = restoredFrames;
  }
  generation++;
  // A rebuild reorders nodes; keep holding the same note if it is still shown.
  if (held >= 0) {
    held = nodes.findIndex(n => n.id === heldId);
    gatherFollowers();
  }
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
      {kind: "frame", generation, xy, moving: (frames < layoutSteps || held >= 0) && !settings.reduced}, [xy.buffer]);
}
// Layout temperature: full strength early, then an ease-out that reaches zero
// at the last step, so the settle decelerates instead of stopping mid-motion.
function cooling() {
  const t = Math.min(1, frames / layoutSteps), rest = 1 - t * t;
  return rest * rest;
}
// Per-scene typed copies of node and link inputs, rebuilt when the scene changes.
let layout = null;
function layoutData() {
  const n = nodes.length;
  if (layout && layout.generation === generation && layout.count === n &&
      layout.linkCount === links.length && layout.nodes === nodes)
    return layout;
  const radius = new Float64Array(n), spread = new Float64Array(n);
  for (let i = 0; i < n; i++) {
    radius[i] = nodes[i].radius;
    spread[i] = nodes[i].spread || 0;
  }
  const m = links.length, linkA = new Int32Array(m), linkB = new Int32Array(m);
  const linkLength = new Float64Array(m), linkScale = new Float64Array(m);
  const linkBetween = new Uint8Array(m), stiffness = new Float64Array(n);
  for (let k = 0; k < m; k++) {
    const [a, b] = links[k], na = nodes[a], nb = nodes[b];
    linkA[k] = a;
    linkB[k] = b;
    linkBetween[k] = na.group !== nb.group ? 1 : 0;
    linkLength[k] = settings.distance * (.8 + Math.abs(na.seed[0] - nb.seed[0]) / 880);
    linkScale[k] = 1 / Math.sqrt(Math.max(1, Math.min(na.degree, nb.degree)));
    // How strongly the links hold each node; hubs add up hundreds of springs.
    const k2 = (linkBetween[k] ? .018 : .075) * settings.attract * linkScale[k];
    stiffness[a] += k2;
    stiffness[b] += k2;
  }
  layout = {generation, count: n, linkCount: m, nodes, radius, spread, stiffness, linkA, linkB,
            linkLength, linkScale, linkBetween, ax: new Float64Array(n), ay: new Float64Array(n),
            fx: new Float64Array(n), fy: new Float64Array(n), load: new Float64Array(n)};
  return layout;
}
// A flat quadtree over typed arrays. Cells are rebuilt each step without
// allocating; `order` holds node indices grouped by cell.
const tree = {cap: 0, cells: 0, order: new Int32Array(), spare: new Int32Array(),
              stack: new Int32Array(256)};
function growTree(cap) {
  const old = tree, next = {
    left: new Float64Array(cap), top: new Float64Array(cap), size: new Float64Array(cap),
    x: new Float64Array(cap), y: new Float64Array(cap), count: new Int32Array(cap),
    start: new Int32Array(cap), end: new Int32Array(cap), child: new Int32Array(4 * cap)
  };
  if (old.cap)
    for (const name of Object.keys(next))
      next[name].set(old[name].subarray(0, name === "child" ? 4 * old.cells : old.cells));
  Object.assign(tree, next, {cap});
}
function treeCell(start, end, left, top, size, depth) {
  if (tree.cells === tree.cap)
    growTree(tree.cap * 2);
  const c = tree.cells++, order = tree.order, half = size / 2;
  const midX = left + half, midY = top + half, leaf = end - start <= 8 || depth >= 16;
  let x = 0, y = 0;
  for (let k = start; k < end; k++) {
    const i = order[k];
    x += positions[2 * i];
    y += positions[2 * i + 1];
  }
  tree.left[c] = left;
  tree.top[c] = top;
  tree.size[c] = size;
  tree.x[c] = x / (end - start);
  tree.y[c] = y / (end - start);
  tree.count[c] = end - start;
  tree.start[c] = start;
  tree.end[c] = end;
  if (leaf) {
    tree.child[4 * c] = -2;
    return c;
  }
  // Stable counting partition into the four quadrants.
  const spare = tree.spare, counts = [0, 0, 0, 0];
  for (let k = start; k < end; k++) {
    const i = order[k];
    counts[+(positions[2 * i] >= midX) + 2 * +(positions[2 * i + 1] >= midY)]++;
  }
  const offsets = [start, start + counts[0], start + counts[0] + counts[1],
                   start + counts[0] + counts[1] + counts[2]];
  const bounds = offsets.slice();
  for (let k = start; k < end; k++) {
    const i = order[k];
    spare[offsets[+(positions[2 * i] >= midX) + 2 * +(positions[2 * i + 1] >= midY)]++] = i;
  }
  order.set(spare.subarray(start, end), start);
  for (let q = 0; q < 4; q++) {
    const child = counts[q] ? treeCell(bounds[q], bounds[q] + counts[q], q & 1 ? midX : left,
                                       q & 2 ? midY : top, half, depth + 1) : -1;
    tree.child[4 * c + q] = child;
  }
  return c;
}
function buildTree() {
  const n = nodes.length;
  if (tree.order.length !== n) {
    tree.order = new Int32Array(n);
    tree.spare = new Int32Array(n);
  }
  if (tree.cap < 64)
    growTree(Math.max(64, 2 * n));
  let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity;
  for (let i = 0; i < n; i++) {
    const x = positions[2 * i], y = positions[2 * i + 1];
    tree.order[i] = i;
    if (x < left) left = x;
    if (x > right) right = x;
    if (y < top) top = y;
    if (y > bottom) bottom = y;
  }
  tree.cells = 0;
  treeCell(0, n, left, top, Math.max(1, right - left, bottom - top) + 1, 0);
}
const stableStep = .3;
// While a node is held, the layout stays warm so linked notes follow it; after
// release the remaining cool-down eases everything back to rest.
const heldWarmth = .3, heldFrames = Math.round(layoutSteps * .7);
const restoredFrames = Math.round(layoutSteps * .78);
// Share of the held node's movement its direct neighbours, then their
// neighbours, take each frame. Higher values make clusters follow more closely.
const followStrength = [.7, .35], maxFollowers = 600;
function gatherFollowers() {
  followers = [];
  followWeights = [];
  followSites = [];
  if (held < 0)
    return;
  const adjacent = Array.from(nodes, () => []);
  for (const [a, b] of links) {
    adjacent[a].push(b);
    adjacent[b].push(a);
  }
  const seen = new Set([held]);
  let ring = [held];
  for (const weight of followStrength) {
    const next = [];
    for (const i of ring)
      for (const k of adjacent[i])
        if (!seen.has(k) && followers.length < maxFollowers) {
          seen.add(k);
          next.push(k);
          followers.push(k);
          followWeights.push(weight);
        }
    ring = next;
  }
  // Each touched cluster's center moves by its members' average share, so the
  // rest of the cluster drifts along instead of pulling the followers back.
  const shares = new Map();
  const add = (i, weight) => {
    const site = neighborhoodsById.get(nodes[i].group);
    if (site)
      shares.set(site, (shares.get(site) || 0) + weight);
  };
  add(held, 1);
  followers.forEach((i, f) => add(i, followWeights[f]));
  followSites = [...shares].map(([site, total]) => [site, Math.min(1, total / site.members.length)]);
}
function carryFollowers() {
  const dx = heldAt[0] - heldPrev[0], dy = heldAt[1] - heldPrev[1];
  heldPrev = [heldAt[0], heldAt[1]];
  if (!dx && !dy)
    return;
  for (let f = 0; f < followers.length; f++) {
    const j = 2 * followers[f], w = followWeights[f];
    positions[j] += dx * w;
    positions[j + 1] += dy * w;
  }
  for (const [site, share] of followSites) {
    site.anchor[0] += dx * share;
    site.anchor[1] += dy * share;
  }
}
function step() {
  if ((frames >= layoutSteps && held < 0) || settings.reduced || !nodes.length)
    return;
  if (held >= 0)
    frames = Math.min(frames, heldFrames);
  const data = layoutData(), n = nodes.length;
  const heat = held >= 0 ? Math.max(cooling(), heldWarmth) : cooling();
  if (held >= 0)
    carryFollowers();
  const {radius, spread, stiffness, ax, ay, fx, fy, load} = data;
  if (frames % 4 === 0)
    relaxNeighborhoods();
  shiftNeighborhoods();
  buildTree();
  for (let i = 0; i < n; i++) {
    ax[i] = nodes[i].anchor[0];
    ay[i] = nodes[i].anchor[1];
  }
  const charge = settings.repel * settings.distance * 2.7;
  const radiusScale = (settings.size ?? 1) * 1.65, centerSetting = settings.center;
  const {left: cLeft, top: cTop, size: cSize, x: cX, y: cY, count: cCount, start: cStart,
         end: cEnd, child, order, stack} = tree;
  for (let i = 0; i < n; i++) {
    const j = 2 * i, x = positions[j], y = positions[j + 1], ri = radius[i];
    const maxGap = 5 + (ri + 14) * radiusScale;
    const tx = x - ax[i], ty = y - ay[i];
    const tether = Math.max(0, Math.sqrt(tx * tx + ty * ty) - spread[i] * .65);
    const center = centerSetting * (spread[i] ? .009 + .00009 * Math.min(tether, 220) : .042);
    let sx = -tx * center, sy = -ty * center, top = 0;
    stack[top++] = 0;
    while (top) {
      const c = stack[--top], dx = x - cX[c], dy = y - cY[c];
      const left = cLeft[c], up = cTop[c], size = cSize[c];
      const far = size * 1.42 + maxGap;
      const contains = x >= left && x <= left + size && y >= up && y <= up + size;
      if (!contains && dx * dx + dy * dy > far * far) {
        const d2 = dx * dx + dy * dy, distance = Math.max(.001, Math.sqrt(d2));
        const force = Math.min(3, charge * cCount[c] / (d2 + 90)) / distance;
        sx += dx * force;
        sy += dy * force;
      } else if (child[4 * c] === -2) {
        for (let s = cStart[c], e = cEnd[c]; s < e; s++) {
          const k = order[s];
          if (k === i)
            continue;
          let px = x - positions[2 * k];
          const py = y - positions[2 * k + 1];
          if (!px && !py)
            px = Math.sign(i - k) * .01;
          const d2 = px * px + py * py, distance = Math.max(.001, Math.sqrt(d2));
          const gap = 5 + (ri + radius[k]) * radiusScale;
          const force = (Math.min(3, charge / (d2 + 90)) + .24 * Math.max(0, gap - distance)) /
              distance;
          sx += px * force;
          sy += py * force;
        }
      } else {
        for (let q = 3; q >= 0; q--) {
          const next = child[4 * c + q];
          if (next >= 0)
            stack[top++] = next;
        }
      }
    }
    fx[i] = sx;
    fy[i] = sy;
    load[i] = stiffness[i] + center;
  }
  const {linkA, linkB, linkLength, linkScale, linkBetween} = data, attract = settings.attract;
  for (let k = 0, m = linkA.length; k < m; k++) {
    const a = linkA[k], b = linkB[k], i = 2 * a, j = 2 * b;
    const dx = positions[j] - positions[i], dy = positions[j + 1] - positions[i + 1];
    const distance = Math.max(1, Math.sqrt(dx * dx + dy * dy));
    const between = linkBetween[k];
    let preferred = 0;
    if (between) {
      const gx = ax[a] - ax[b], gy = ay[a] - ay[b];
      preferred = .36 * Math.sqrt(gx * gx + gy * gy);
    }
    const length = Math.max(preferred, linkLength[k]) + radius[a] + radius[b];
    const f = (distance - length) / distance * (between ? .018 : .075) * attract * linkScale[k];
    fx[a] += dx * f;
    fy[a] += dy * f;
    fx[b] -= dx * f;
    fy[b] -= dy * f;
  }
  for (let i = 0; i < n; i++) {
    // A node held by many springs or contacts takes a proportionally smaller
    // step, so its combined pull cannot overshoot and swing it back and forth.
    const gain = Math.min(heat, stableStep / load[i]);
    const j = 2 * i, gx = fx[i] * gain, gy = fy[i] * gain;
    let vx = velocities[j], vy = velocities[j + 1];
    // Momentum that opposes the current force would overshoot and bounce back;
    // drop it so each node glides into place instead of oscillating.
    if (vx * gx + vy * gy < 0)
      vx = vy = 0;
    vx = .68 * vx + gx;
    vy = .68 * vy + gy;
    const speed = Math.sqrt(vx * vx + vy * vy);
    if (speed > 12) {
      vx *= 12 / speed;
      vy *= 12 / speed;
    }
    if (i === held) {
      // The pointer places the held node; it neither drifts nor carries momentum.
      velocities[j] = velocities[j + 1] = 0;
      positions[j] = heldAt[0];
      positions[j + 1] = heldAt[1];
      continue;
    }
    velocities[j] = vx;
    velocities[j + 1] = vy;
    positions[j] += vx;
    positions[j + 1] += vy;
  }
  frames++;
  sendFrame();
}
function nearestNode(x, y, radius) {
  let found = -1, nearest = radius * radius;
  for (let i = 0; i < nodes.length; i++) {
    const d = (positions[2 * i] - x) ** 2 + (positions[2 * i + 1] - y) ** 2;
    if (d <= nearest) {
      nearest = d;
      found = i;
    }
  }
  return found;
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
      } else if (m.event === "positions") {
        for (const [id, xy] of Object.entries(data))
          if (!stable.has(id) && Array.isArray(xy) && xy.length === 2)
            stable.set(id, xy);
        restored = true;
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
        neighborhoodsById.clear();
        orphans = [];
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
    else if (m.kind === "grab") {
      held = nearestNode(m.x, m.y, m.radius);
      heldId = held >= 0 ? nodes[held].id : null;
      if (held >= 0)
        heldAt = heldPrev = [positions[2 * held], positions[2 * held + 1]];
      gatherFollowers();
      postMessage({kind: "grabbed", i: held, generation});
      if (held >= 0)
        sendFrame();  // Restart the view's tick loop if the layout had settled.
    } else if (m.kind === "hold" && held >= 0) {
      heldAt = [m.x, m.y];
      if (settings.reduced) {
        // Reduced motion moves only the held note, without animating the rest.
        carryFollowers();
        positions[2 * held] = m.x;
        positions[2 * held + 1] = m.y;
        sendFrame();
      }
    } else if (m.kind === "snapshot") {
      const saved = {};
      nodes.forEach((n, i) => {
        saved[n.id] = [Math.round(positions[2 * i] * 10) / 10, Math.round(positions[2 * i + 1] * 10) / 10];
      });
      postMessage({kind: "snapshot", generation, positions: saved});
    } else if (m.kind === "release") {
      held = -1;
      followers = [];
      followWeights = [];
      followSites = [];
      heldId = null;
      sendFrame();
    } else if (m.kind === "pick") {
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
