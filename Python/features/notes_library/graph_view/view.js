const $ = id => document.getElementById(id);
const canvas = document.querySelector("canvas"), labels = $("labels"), cam = {
  x: 0,
  y: 0,
  z: 1
};
const html = document.documentElement, commands = [];
if (html.dataset.theme === "auto")
  html.dataset.theme = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
const booleans = ["local", "tags", "attachments", "existing", "orphans", "arrows", "reduced"];
const numbers = ["depth", "fade", "size", "width", "center", "repel", "attract", "distance"];
const mediaMotion = matchMedia("(prefers-reduced-motion: reduce)");
let graphics, worker, closed = false, currentScene = 0, xy = null, moving = false, selected = -1,
                      selectedNode = null;
let names = [], offset = 0, latest = null, first = true, ticks = 0, painting = false,
    waitTick = false, lastLabel = 0;
let timer = null, watchdog = null, tokenGeneration = 0, loadedScene = false, hoverTimer = null;
let visibleLinks = 0;
let cameraTimer = null;
let fitAfterLayout = true;
let fittedZoom = 1;
let indexProgress = null, indexing = false;
const instrumentation = {
  frames: [],
  enabled: false,
  last: 0,
  update: 0
};
function queue(kind, path) {
  if (closed)
    return;
  if (commands.length < 16 && !commands.some(c => c.kind === kind && c.path === path))
    commands.push({kind, path});
}
function notice(message) {
  $("notice").textContent = message;
}
function showProgress(update) {
  indexing = true;
  indexProgress = update.phase === "folders" ? update : {...indexProgress, ...update};
  const {phase, nodes, links, tags, done, total} = indexProgress;
  const n = value => value.toLocaleString();
  const steps = {
    folders: "Scanning folders",
    links: "Indexing links" + (total ? " " + n(done) + "/" + n(total) : ""),
    building: "Building graph",
    contents: "Indexing note contents" + (total ? " " + n(done) + "/" + n(total) : "")
  };
  const counts = [];
  for (const [count, name] of [[nodes, "file"], [links, "link"], [tags, "tag"]])
    if (count !== undefined)
      counts.push(n(count) + " " + name + (count === 1 ? "" : "s"));
  notice(steps[phase] + (counts.length ? " · " + counts.join(" · ") : "…"));
}
function values() {
  const s = {
    query: $("query").value,
    exclude: $("exclude").value,
    active: activePath,
    dark: html.dataset.theme === "dark",
    groups: []
  };
  for (const k of booleans)
    s[k] = $(k).checked;
  for (const k of numbers)
    s[k] = Number($(k).value);
  for (const row of $("groups").children)
    s.groups.push({query: row.children[0].value, color: row.children[1].value});
  return s;
}
function send(kind, attrs = {}) {
  if (!closed && worker)
    worker.postMessage({kind, ...attrs});
}
function list() {
  send("list", {term: $("find").value, offset});
}
function pickList(node, keep = false) {
  const button = document.createElement("button");
  button.textContent = node.path;
  button.onclick = () => {
    send("choose", {id: node.id});
    if (!keep && graphics)
      panel(null);
  };
  return button;
}
function selection(m) {
  selected = m.i;
  selectedNode = m.node;
  const name = $("selection");
  name.textContent = m.node ? (m.node.kind === "tag" ? m.node.path : m.node.path.split("/").pop()) : "";
  name.title = m.node?.path || "";
  $("open").hidden = !m.node || !["note", "canvas", "attachment"].includes(m.node.kind);
  document.querySelector(".neighborList").replaceChildren(...m.nearby.map(n => pickList(n, true)));
  $("neighbors").hidden = !m.node;
  repaint();
}
function panel(id) {
  for (const [name, toggle] of [["settings", "settingsToggle"], ["nodeList", "listToggle"]]) {
    $(name).hidden = id !== name;
    $(toggle).setAttribute("aria-pressed", String(id === name));
  }
  if (id === "nodeList") {
    list();
    $("find").focus();
  } else if (id === "settings")
    $("settings").querySelector("button").focus();
  else
    canvas.focus();
}
function setSettings() {
  clearTimeout(timer);
  latest = values();
  $("depth").disabled = !latest.local;
  send("settings", {settings: latest});
  guard();
}
function guard() {
  clearTimeout(watchdog);
  const sent = ++tokenGeneration;
  send("ping", {serial: sent});
  watchdog = setTimeout(() => {
    if (!closed) failWorker("Search took too long. Edit the filter or reset settings to reload.");
  }, 8000);
}
function failWorker(message) {
  clearTimeout(watchdog);
  worker?.terminate();
  worker = null;
  xy = null;
  names = [];
  loadedScene = moving = waitTick = false;
  first = true;
  indexProgress = null;
  indexing = false;
  visibleLinks = 0;
  commands.length = 0;
  graphics?.scene({count: 0, edgeCount: 0, attributes: new Float32Array(), endpoints: new Uint32Array()});
  canvas.style.visibility = "hidden";
  labels.replaceChildren();
  $("listItems").replaceChildren();
  $("count").textContent = $("range").textContent = "";
  selection({i: -1, node: null, nearby: []});
  notice(message);
}
function changed() {
  clearTimeout(timer);
  timer = setTimeout(() => {
    if (!worker) {
      startWorker();
      queue("reload");
    }
    setSettings();
  }, 140);
}
function addGroup(query = "", color = "#bb713d") {
  const row = document.createElement("div");
  row.className = "row";
  const term = document.createElement("input");
  term.type = "search";
  term.placeholder = "Search term";
  term.value = query;
  term.setAttribute("aria-label", "Color group search");
  const swatch = document.createElement("input");
  swatch.type = "color";
  swatch.value = color;
  swatch.setAttribute("aria-label", "Group color");
  const remove = document.createElement("button");
  remove.textContent = "×";
  remove.setAttribute("aria-label", "Remove color group");
  remove.onclick = () => {
    row.remove();
    changed();
  };
  row.append(term, swatch, remove);
  $("groups").append(row);
  term.focus();
}
function labelThreshold() {
  return latest.fade ? Math.max(latest.fade, fittedZoom * (1 + latest.fade * .8)) : 0;
}
function redrawLabels() {
  const visible = xy && cam.z >= labelThreshold() && graphics;
  const occupied = [];
  const left = canvas.clientWidth / 2 + cam.x;
  const top = canvas.clientHeight / 2 + cam.y;
  let count = 0;
  if (visible)
    for (const item of names) {
      const radius = Math.min(42, item.radius * Math.pow(cam.z, .78) * latest.size);
      const label = item.path.split("/").pop();
      const x = left + xy[item.i * 2] * cam.z + radius + 4;
      const y = top + xy[item.i * 2 + 1] * cam.z - 8;
      const width = Math.min(190, label.length * 6.7);
      if (!Number.isFinite(x + y) || x + width < 0 || x > canvas.clientWidth ||
          y + 16 < 0 || y > canvas.clientHeight ||
          occupied.some(p => Math.abs(p.y - y) < 17 && p.x < x + width + 4 && p.x + p.width + 4 > x))
        continue;
      occupied.push({x, y, width});
      let span = labels.children[count++];
      if (!span) {
        span = document.createElement("span");
        labels.append(span);
      }
      if (span.textContent !== label)
        span.textContent = label;
      span.style.transform = "translate(" + x + "px," + y + "px)";
    }
  while (labels.children.length > count)
    labels.lastChild.remove();
  if (visible)
    labels.style.opacity = String(Math.min(1, .25 + (cam.z - labelThreshold()) * 2.5));
}
function repaint() {
  if (painting || closed)
    return;
  painting = true;
  requestAnimationFrame(now => {
    painting = false;
    if (closed)
      return;
    if (instrumentation.enabled && instrumentation.last && instrumentation.frames.length < 3600)
      instrumentation.frames.push(now - instrumentation.last);
    instrumentation.last = now;
    if (graphics && latest)
      graphics.paint(cam, latest, selected, undefined, cameraTimer !== null);
    if (cameraTimer === null && now - lastLabel > 100 && xy && latest && cam.z >= labelThreshold()) {
      const w = canvas.clientWidth / 2, h = canvas.clientHeight / 2;
      lastLabel = now;
      send("labels", {
        x0: (-w - cam.x) / cam.z,
        x1: (w - cam.x) / cam.z,
        y0: (-h - cam.y) / cam.z,
        y1: (h - cam.y) / cam.z
      });
    }
    redrawLabels();
    if (moving && cameraTimer === null && !waitTick && !document.hidden) {
      waitTick = true;
      send("tick", {generation: currentScene});
    }
  });
}
function cameraMoved() {
  fitAfterLayout = false;
  clearTimeout(cameraTimer);
  cameraTimer = setTimeout(() => { cameraTimer = null; repaint(); }, 200);
  repaint();
}
function zoom(factor, x = 0, y = 0) {
  const next = Math.max(.025, Math.min(20, cam.z * factor)), ratio = next / cam.z;
  cam.x = x + (cam.x - x) * ratio;
  cam.y = y + (cam.y - y) * ratio;
  cam.z = next;
  cameraMoved();
}
function startWorker() {
  const url =
      URL.createObjectURL(new Blob([$("workerSource").textContent], {type: "text/javascript"}));
  const nextWorker = new Worker(url);
  worker = nextWorker;
  URL.revokeObjectURL(url);
  worker.onerror = () => {
    if (!closed && worker === nextWorker) failWorker("The graph worker stopped. Refresh the library.");
  };
  worker.onmessage = ({data: m}) => {
    if (closed || worker !== nextWorker)
      return;
    switch (m.kind) {
      case "pong":
        if (m.serial === tokenGeneration)
          clearTimeout(watchdog);
        break;
      case "contents":
      case "contexts":
        notice("Searching note contents…");
        queue(m.kind);
        break;
      case "failure":
        failWorker(m.message);
        break;
      case "invalid":
        $("timeline").textContent = "Play creation history";
        notice(m.message);
        break;
      case "timelineEnd":
        $("timeline").textContent = "Play creation history";
        break;
      case "scene":
        visibleLinks = m.edgeCount;
        loadedScene = true;
        canvas.style.visibility = "";
        currentScene = m.generation;
        waitTick = false;
        instrumentation.update = performance.now();
        graphics?.scene(m);
        $("count").textContent =
            m.count.toLocaleString() + " nodes · " + m.edgeCount.toLocaleString() + " links";
        if (!indexing) {
          indexProgress = null;
          notice(graphics ? (m.count ? "" : "No files match these filters.") :
                            "GPU graph unavailable. Browse the nodes list.");
        }
        if (!$("nodeList").hidden)
          list();
        break;
      case "frame":
        if (m.generation !== currentScene)
          break;
        ticks++;
        waitTick = false;
        xy = m.xy;
        const settled = moving && !m.moving;
        moving = m.moving && !!graphics;
        graphics?.frame(m);
        if (first && xy.length) {
          first = false;
          send("fit");
        }
        if (settled && fitAfterLayout)
          send("fit");
        repaint();
        break;
      case "bounds": {
        const {left, right, top, bottom} = m;
        cam.z = Math.min(
            3,
            Math.max(
                .025,
                Math.min(
                    (canvas.clientWidth - 45) / Math.max(40, right - left),
                    (canvas.clientHeight - 55) / Math.max(40, bottom - top))));
        fittedZoom = cam.z;
        cam.x = -(right + left) * cam.z / 2;
        cam.y = -(bottom + top) * cam.z / 2;
        repaint();
        break;
      }
      case "selected":
        selection(m);
        break;
      case "labels":
        names = m.items;
        redrawLabels();
        break;
      case "list":
        $("listItems").replaceChildren(...m.items.map(n => pickList(n)));
        $("range").textContent = m.total ?
            (m.offset + 1) + "–" + (m.offset + m.items.length) + " of " + m.total :
            "No nodes";
        $("prev").disabled = m.offset === 0;
        $("next").disabled = m.offset + m.items.length >= m.total;
        break;
    }
  };
}
function closeGraph() {
  if (closed)
    return;
  closed = true;
  clearTimeout(watchdog);
  clearTimeout(timer);
  clearTimeout(hoverTimer);
  clearTimeout(cameraTimer);
  worker?.terminate();
  worker = null;
  graphics?.close();
  graphics = null;
  commands.length = 0;
  xy = null;
  names = [];
  selectedNode = null;
  document.body.replaceChildren();
}
window.notesGraph = {
  token: sessionToken,
  viewport([left, right, top, bottom, railLeft, railRight, opaque]) {
    for (const [name, value] of [["edge-left", left], ["edge-right", right], ["edge-top", top],
         ["edge-bottom", bottom], ["rail-left", railLeft], ["rail-right", railRight]])
      html.style.setProperty("--" + name, value + "px");
    html.toggleAttribute("data-opaque-rails", opaque);
  },
  receive(token, event, text, last) {
    if (closed || token !== sessionToken)
      return;
    if (event === "progress") {
      showProgress(JSON.parse(text));
      return;
    }
    send("data", {event, text, last});
    if (event === "complete" && last) {
      indexing = false;
      guard();
    }
  },
  poll: token => token === sessionToken && !closed ? JSON.stringify(commands.splice(0, 16)) : null,
  close: closeGraph,
  coverage(layer) {
    if (!graphics || !xy)
      return 0;
    graphics.paint(cam, latest, selected, layer);
    const pixels = graphics.coverage();
    if (layer)
      graphics.paint(cam, latest, selected);
    return pixels;
  },
  diagnostics: () => ({
    renderer: graphics?.renderer,
    version: graphics?.version,
    error: graphics?.read(),
    ticks,
    loadedScene,
    nodes: xy ? xy.length / 2 : 0,
    links: visibleLinks,
    indexProgress,
    camera: {...cam},
    frames: instrumentation.frames.slice(),
    lastUpdate: instrumentation.update
  }),
  measure(enable) {
    instrumentation.frames = [];
    instrumentation.last = 0;
    instrumentation.enabled = enable;
  }
};
try {
  graphics = graphRenderer(canvas);
} catch (e) {
  graphics = null;
}
$("local").disabled = !activePath;
$("reduced").checked = mediaMotion.matches || reduceByDefault;
$("newGroup").onclick = () => addGroup();
$("settings").addEventListener("input", changed);
$("query").oninput = changed;
$("settingsToggle").onclick = () => panel($("settings").hidden ? "settings" : null);
$("listToggle").onclick = () => panel($("nodeList").hidden ? "nodeList" : null);
for (const b of document.querySelectorAll("[data-close]"))
  b.onclick = () => {
    const id = b.closest("aside").id;
    panel(null);
    $(id === "settings" ? "settingsToggle" : "listToggle").focus();
  };
$("refresh").onclick = () => {
  const fresh = !worker;
  if (fresh) {
    startWorker();
    setSettings();
  }
  notice("Refreshing library…");
  queue(fresh ? "reload" : "refresh");
};
$("timeline").onclick = () => {
  const stop = $("timeline").textContent === "Stop history";
  if (stop)
    send("stopTimeline");
  else
    queue("timeline");
  $("timeline").textContent = stop ? "Play creation history" : "Stop history";
  if (!stop)
    panel(null);
};
$("defaults").onclick = () => {
  for (const k of numbers)
    $(k).value = $(k).defaultValue;
  for (const k of booleans)
    $(k).checked = $(k).defaultChecked;
  $("reduced").checked = mediaMotion.matches || reduceByDefault;
  $("query").value = "";
  $("exclude").value = "";
  $("groups").replaceChildren();
  changed();
};
$("open").onclick = () => {
  if (selectedNode)
    queue("open", selectedNode.id);
};
$("back").onclick = () => queue("back");
$("prev").onclick = () => {
  offset = Math.max(0, offset - 30);
  list();
};
$("next").onclick = () => {
  offset += 30;
  list();
};
$("find").oninput = () => {
  offset = 0;
  list();
};
$("plus").onclick = () => zoom(1.25);
$("minus").onclick = () => zoom(.8);
$("fit").onclick = () => send("fit");
function coordinate(e) {
  const r = canvas.getBoundingClientRect();
  return [e.clientX - r.left - r.width / 2, e.clientY - r.top - r.height / 2];
}
function pick(x, y) {
  send("pick", {x: (x - cam.x) / cam.z, y: (y - cam.y) / cam.z, radius: Math.max(14 / cam.z, 8)});
}
const pointers = new Map();
let drag = false;
canvas.onpointerdown = e => {
  canvas.setPointerCapture(e.pointerId);
  canvas.focus();
  const p = coordinate(e);
  pointers.set(e.pointerId, {p, start: p});
  drag = pointers.size > 1;
};
canvas.onpointermove = e => {
  const ptr = pointers.get(e.pointerId), p = coordinate(e);
  if (!ptr) {
    if (e.pointerType === "mouse") {
      clearTimeout(hoverTimer);
      hoverTimer = setTimeout(() => pick(...p), 85);
    }
    return;
  }
  const [x, y] = p, [oldX, oldY] = ptr.p;
  if (Math.hypot(x - ptr.start[0], y - ptr.start[1]) > 4)
    drag = true;
  if (pointers.size === 2) {
    const o = [...pointers.values()].find(v => v !== ptr).p;
    const before = Math.max(1, Math.hypot(oldX - o[0], oldY - o[1]));
    zoom(Math.hypot(x - o[0], y - o[1]) / before, (o[0] + oldX) / 2, (o[1] + oldY) / 2);
    cam.x += (x - oldX) / 2;
    cam.y += (y - oldY) / 2;
  } else if (drag) {
    cam.x += x - oldX;
    cam.y += y - oldY;
  }
  ptr.p = p;
  if (drag) cameraMoved();
};
canvas.onpointerup = e => {
  if (!drag && pointers.has(e.pointerId))
    pick(...coordinate(e));
  pointers.delete(e.pointerId);
};
canvas.onpointercancel = e => {
  pointers.delete(e.pointerId);
  drag = true;
};
canvas.addEventListener("wheel", e => {
  e.preventDefault();
  zoom(Math.exp(-Math.max(-130, Math.min(130, e.deltaY)) * .003), ...coordinate(e));
}, {passive: false});
document.onkeydown = e => {
  if (e.key === "Escape") {
    if (!$("settings").hidden || !$("nodeList").hidden)
      panel(null);
    else
      queue("back");
    return;
  }
  if (e.target !== canvas)
    return;
  const by = e.shiftKey ? 120 : 35;
  switch (e.key) {
    case "+":
    case "=":
      zoom(1.2);
      break;
    case "-":
      zoom(1 / 1.2);
      break;
    case "Home":
      send("fit");
      break;
    case "ArrowLeft":
      cam.x += by;
      break;
    case "ArrowRight":
      cam.x -= by;
      break;
    case "ArrowUp":
      cam.y += by;
      break;
    case "ArrowDown":
      cam.y -= by;
      break;
    case "Enter":
      $("open").click();
      break;
    default:
      return;
  }
  e.preventDefault();
  cameraMoved();
};
canvas.addEventListener("webglcontextlost", e => {
  e.preventDefault();
  if (closed)
    return;
  graphics = null;
  moving = false;
  panel("nodeList");
  notice("Graphics context lost. Browse nodes, or reopen the graph.");
});
document.addEventListener("visibilitychange", repaint);
new ResizeObserver(repaint).observe(canvas);
const measureChrome = new ResizeObserver(() => {
  const header = document.querySelector("header"), footer = document.querySelector("footer");
  html.style.setProperty("--graph-header", header.offsetHeight + "px");
  html.style.setProperty("--graph-footer", footer.offsetHeight + "px");
});
measureChrome.observe(document.querySelector("header"));
measureChrome.observe(document.querySelector("footer"));
startWorker();
setSettings();
if (!graphics)
  panel("nodeList");
else
  canvas.focus();
