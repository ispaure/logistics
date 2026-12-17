const $ = id => document.getElementById(id);
const canvas = document.querySelector("canvas"), labels = $("labels"), cam = {
  x: 0,
  y: 0,
  z: 1
};
const html = document.documentElement, commands = [];
// An embedded host already supplies the title and Back command.
const hostChrome = html.dataset.chrome !== "page";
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
// The automatic fit after the layout settles eases the camera into place;
// user navigation cancels it. Explicit fits (Fit, Home) still jump.
let fitTween = null, glideFit = false;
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
// The desktop host draws the count, notices, selection and view buttons in its
// own bottom row; the page reports them there instead of drawing them.
const hostFooter = html.dataset.chrome === "host";
function report(kind, path, extra = {}) {
  if (!hostFooter || closed)
    return;
  commands.splice(0, commands.length, ...commands.filter(c => c.kind !== kind));
  commands.push({kind, path, ...extra});
}
function notice(message) {
  $("notice").textContent = message;
  report("notice", message);
}
function showCount(text) {
  $("count").textContent = text;
  report("count", text);
}
function showProgress(update) {
  indexing = true;
  indexProgress = update.phase === "folders" ? update : {...indexProgress, ...update};
  const {phase, nodes, links, tags, done, total} = indexProgress;
  const n = value => value.toLocaleString();
  const steps = {
    folders: "Scanning folders",
    links: "Indexing links" + (total ? " " + n(done) + "/" + n(total) : ""),
    building: "Building Neural view",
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
  report("selection", name.textContent, {title: name.title, open: !$("open").hidden});
  document.querySelector(".neighborList").replaceChildren(...m.nearby.map(n => pickList(n, true)));
  $("neighbors").hidden = !m.node;
  repaint();
}
function panel(id) {
  for (const [name, toggle] of [["settings", "settingsToggle"], ["nodeList", "listToggle"]]) {
    $(name).hidden = id !== name;
    $(toggle).setAttribute("aria-pressed", String(id === name));
  }
  if (hostChrome) {
    commands.splice(0, commands.length, ...commands.filter(c => c.kind !== "panel"));
    queue("panel", id || "");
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
  fitTween = null;
  glideFit = false;
  indexProgress = null;
  indexing = false;
  visibleLinks = 0;
  commands.length = 0;
  graphics?.scene({count: 0, edgeCount: 0, attributes: new Float32Array(), endpoints: new Uint32Array()});
  canvas.style.visibility = "hidden";
  labels.replaceChildren();
  $("listItems").replaceChildren();
  showCount("");
  $("range").textContent = "";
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
  // Read the size once: reading layout between label writes forces reflows.
  const width = canvas.clientWidth, height = canvas.clientHeight;
  const left = width / 2 + cam.x;
  const top = height / 2 + cam.y;
  let count = 0;
  if (visible)
    for (const item of names) {
      const radius = Math.min(42, item.radius * Math.pow(cam.z, .78) * latest.size);
      const label = item.path.split("/").pop();
      const x = left + xy[item.i * 2] * cam.z + radius + 4;
      const y = top + xy[item.i * 2 + 1] * cam.z - 8;
      const span = Math.min(190, label.length * 6.7);
      if (!Number.isFinite(x + y) || x + span < 0 || x > width || y + 16 < 0 || y > height ||
          occupied.some(p => Math.abs(p.y - y) < 17 && p.x < x + span + 4 && p.x + p.width + 4 > x))
        continue;
      occupied.push({x, y, width: span});
      let text = labels.children[count++];
      if (!text) {
        text = document.createElement("span");
        labels.append(text);
      }
      if (text.textContent !== label)
        text.textContent = label;
      text.style.transform = "translate(" + x + "px," + y + "px)";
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
    if (fitTween) {
      const t = Math.min(1, (now - fitTween.start) / fitTween.duration), ease = 1 - (1 - t) ** 3;
      const {from, to} = fitTween;
      // Interpolate zoom geometrically so the scale change feels even.
      cam.z = from.z * Math.pow(to.z / from.z, ease);
      cam.x = from.x + (to.x - from.x) * ease;
      cam.y = from.y + (to.y - from.y) * ease;
      if (t >= 1)
        fitTween = null;
    }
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
    if (fitTween)
      repaint();
  });
}
function cameraMoved() {
  fitAfterLayout = false;
  fitTween = null;
  glideFit = false;
  clearTimeout(cameraTimer);
  cameraTimer = setTimeout(() => { cameraTimer = null; repaint(); }, 200);
  repaint();
}
// Wheel notches, keys and buttons ease to their level; pinches and the
// two-finger touch zoom call zoom() directly.
const smoothZoom = createSmoothZoom({
  get: () => cam.z,
  set: (z, at) => applyZoom(z / cam.z, ...(at || [0, 0])),
  min: .025, max: 20,
});
function zoom(factor, x = 0, y = 0) {
  smoothZoom.stop();
  applyZoom(factor, x, y);
}
function applyZoom(factor, x, y) {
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
    if (!closed && worker === nextWorker) failWorker("The Neural view worker stopped. Refresh the library.");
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
        showCount(m.count.toLocaleString() + " nodes · " + m.edgeCount.toLocaleString() + " links");
        if (!indexing) {
          indexProgress = null;
          notice(graphics ? (m.count ? "" : "No files match these filters.") :
                            "GPU drawing unavailable. Browse the nodes list.");
        }
        if (!$("nodeList").hidden)
          list();
        break;
      case "snapshot":
        if (m.generation === currentScene) {
          // Only the latest arrangement matters; replace any unsent one.
          const kept = commands.filter(c => c.kind !== "layout");
          commands.length = 0;
          commands.push(...kept);
          queue("layout", m.positions);
        }
        break;
      case "grabbed":
        grabbed(m);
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
        if (settled)
          send("snapshot");  // Save the settled arrangement for the next open.
        if (settled && fitAfterLayout) {
          glideFit = true;
          send("fit");
        }
        repaint();
        break;
      case "bounds": {
        const {left, right, top, bottom} = m;
        const z = Math.min(
            3,
            Math.max(
                .025,
                Math.min(
                    (canvas.clientWidth - 45) / Math.max(40, right - left),
                    (canvas.clientHeight - 55) / Math.max(40, bottom - top))));
        const to = {x: -(right + left) * z / 2, y: -(bottom + top) * z / 2, z};
        fittedZoom = z;
        smoothZoom.stop();
        if (glideFit && !latest?.reduced && graphics)
          fitTween = {from: {...cam}, to, start: performance.now(), duration: 420};
        else {
          fitTween = null;
          Object.assign(cam, to);
        }
        glideFit = false;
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
function closeNeuralView() {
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
window.neuralView = {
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
  // Host header commands.
  setQuery(text) {
    if ($("query").value !== text) {
      $("query").value = text;
      changed();
    }
  },
  showPanel: id => panel($(id)?.tagName === "ASIDE" && $(id).hidden ? id : null),
  // Host bottom-row buttons.
  zoomIn: () => smoothZoom.zoomIn(),
  zoomOut: () => smoothZoom.zoomOut(),
  fit: () => send("fit"),
  openSelected: () => $("open").click(),
  poll: token => token === sessionToken && !closed ? JSON.stringify(commands.splice(0, 16)) : null,
  close: closeNeuralView,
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
    moving,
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
  graphics = neuralViewRenderer(canvas);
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
    if (hostChrome)
      canvas.focus();
    else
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
  if (hostChrome)
    queue("query", "");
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
$("plus").onclick = () => smoothZoom.zoomIn();
$("minus").onclick = () => smoothZoom.zoomOut();
$("fit").onclick = () => send("fit");
function coordinate(e) {
  const r = canvas.getBoundingClientRect();
  return [e.clientX - r.left - r.width / 2, e.clientY - r.top - r.height / 2];
}
function pick(x, y) {
  send("pick", {x: (x - cam.x) / cam.z, y: (y - cam.y) / cam.z, radius: Math.max(14 / cam.z, 8)});
}
const pointers = new Map();
// Several fingers pinch; one pointer pans, or moves a held node.
let drag = false, grab = null, pressTimer = null;
function world(p) {
  return {x: (p[0] - cam.x) / cam.z, y: (p[1] - cam.y) / cam.z};
}
function grabAt(id, p) {
  grab = {id, state: "pending"};
  send("grab", {...world(p), radius: Math.max(14 / cam.z, 8)});
}
function letGo() {
  clearTimeout(pressTimer);
  if (grab && grab.state !== "none")
    send("release");
  grab = null;
}
function grabbed(m) {
  const ptr = grab && pointers.get(grab.id);
  if (!grab || grab.state !== "pending" || m.generation !== currentScene || !ptr) {
    if (m.i >= 0 && (!grab || !ptr))
      send("release");
    return;
  }
  if (m.i >= 0) {
    grab.state = "node";
    fitAfterLayout = false;  // The person is arranging the graph; keep the view.
    if (ptr.moved)
      send("hold", world(ptr.p));
    if (ptr.touch)
      navigator.vibrate?.(8);
    return;
  }
  // Empty space: pan by whatever the pointer moved while the hit test ran.
  grab.state = "none";
  cam.x += ptr.p[0] - ptr.last[0];
  cam.y += ptr.p[1] - ptr.last[1];
  ptr.last = ptr.p;
  if (ptr.moved)
    cameraMoved();
}
canvas.oncontextmenu = e => e.preventDefault();
canvas.onpointerdown = e => {
  try {
    canvas.setPointerCapture(e.pointerId);
  } catch {}  // An already-ended pointer cannot be captured.
  canvas.focus();
  if (e.button === 1)
    e.preventDefault();  // Middle-drag pans instead of auto-scrolling.
  const p = coordinate(e), touch = e.pointerType !== "mouse";
  pointers.set(e.pointerId, {p, start: p, last: p, moved: false, touch, primary: e.button === 0});
  drag = pointers.size > 1;
  if (drag) {
    letGo();
    return;
  }
  // A mouse press on a note moves it at once. Touch holds still for a moment
  // first, so an ordinary one-finger swipe keeps panning.
  if (!touch && e.button === 0)
    grabAt(e.pointerId, p);
  else if (touch)
    pressTimer = setTimeout(() => {
      const ptr = pointers.get(e.pointerId);
      if (ptr && !ptr.moved && pointers.size === 1)
        grabAt(e.pointerId, ptr.p);
    }, 450);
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
  if (Math.hypot(x - ptr.start[0], y - ptr.start[1]) > 4) {
    ptr.moved = true;
    clearTimeout(pressTimer);
  }
  ptr.p = p;
  if (pointers.size === 2) {
    const o = [...pointers.values()].find(v => v !== ptr).p;
    const before = Math.max(1, Math.hypot(oldX - o[0], oldY - o[1]));
    zoom(Math.hypot(x - o[0], y - o[1]) / before, (o[0] + oldX) / 2, (o[1] + oldY) / 2);
    cam.x += (x - oldX) / 2;
    cam.y += (y - oldY) / 2;
    ptr.last = p;
    cameraMoved();
    return;
  }
  if (grab && grab.id === e.pointerId && grab.state !== "none") {
    if (grab.state === "node" && ptr.moved)
      send("hold", world(p));
    return;  // Pending: wait for the hit test before panning.
  }
  if (ptr.moved) {
    cam.x += x - ptr.last[0];
    cam.y += y - ptr.last[1];
    ptr.last = p;
    cameraMoved();
  }
};
function lift(e, cancelled) {
  const ptr = pointers.get(e.pointerId);
  if (grab && grab.id === e.pointerId)
    letGo();
  // A click or tap that did not move selects; other buttons only pan.
  if (!cancelled && ptr && !ptr.moved && !drag && (ptr.primary || ptr.touch))
    pick(...coordinate(e));
  pointers.delete(e.pointerId);
  if (!pointers.size)
    drag = false;
}
canvas.onpointerup = e => lift(e, false);
canvas.onpointercancel = e => lift(e, true);
canvas.addEventListener("wheel", e => {
  e.preventDefault();
  // Ctrl/Cmd+wheel (and a trackpad pinch, which arrives as Ctrl+wheel) zooms;
  // the wheel scrolls the view, and Shift+wheel scrolls it sideways, as in
  // documents.
  const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? canvas.clientHeight : 1;
  if (e.ctrlKey || e.metaKey) {
    smoothZoom.wheel(e, coordinate(e));
    return;
  }
  const sideways = e.shiftKey && !e.deltaX;
  cam.x -= (sideways ? e.deltaY : e.deltaX) * unit;
  cam.y -= (sideways ? 0 : e.deltaY) * unit;
  cameraMoved();
}, {passive: false});
// Safari and the iPad report a trackpad pinch as gesture events, not Ctrl+wheel;
// finger pinches (also reported that way on iOS) stay with the pointer pinch.
smoothZoom.gestures(canvas, coordinate, () => pointers.size > 0);
document.onkeydown = e => {
  const matches = name => editorKey(name, e);
  if (matches('cancel')) {
    if (!$("settings").hidden || !$("nodeList").hidden)
      panel(null);
    else if (!hostChrome)
      queue("back");
    return;
  }
  // Ctrl/Cmd with +, - or 0 zooms from anywhere but a text field, as in the
  // other editors; 0 fits the whole graph.
  const zoom = ['zoom-in', 'zoom-out', 'fit'].find(matches);
  if (zoom && !e.target.closest?.("input, textarea, select, [contenteditable]")) {
    e.preventDefault();
    if (zoom === 'fit')
      send("fit");
    else if (zoom === 'zoom-out')
      smoothZoom.zoomOut();
    else
      smoothZoom.zoomIn();
    return;
  }
  if (e.target !== canvas)
    return;
  const by = e.shiftKey ? 120 : 35;
  if (matches('focused-zoom-in')) smoothZoom.zoomIn();
  else if (matches('focused-zoom-out')) smoothZoom.zoomOut();
  else if (matches('focused-fit')) send('fit');
  else if (matches('open')) $('open').click();
  else switch (e.key) {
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
  notice("Graphics context lost. Browse nodes, or reopen the Neural view.");
});
document.addEventListener("visibilitychange", repaint);
new ResizeObserver(repaint).observe(canvas);
const measureChrome = new ResizeObserver(() => {
  const header = document.querySelector("header"), footer = document.querySelector("footer");
  html.style.setProperty("--view-header", header.offsetHeight + "px");
  html.style.setProperty("--view-footer", footer.offsetHeight + "px");
});
measureChrome.observe(document.querySelector("header"));
measureChrome.observe(document.querySelector("footer"));
startWorker();
setSettings();
if (!graphics)
  panel("nodeList");
else
  canvas.focus();
