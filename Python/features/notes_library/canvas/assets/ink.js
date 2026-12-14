'use strict';
// Freehand vector drawing for Better Canvas boards.
//
// A drawing card stores its strokes as integer quarter-units relative to the
// card, plus the card size they were drawn at ("viewBox"), so moving and
// resizing the card keep the ink aligned. Stroke widths come from the
// notebook brush profiles, injected by the host as INK.
const INK = /*INK_PROFILES*/null;
// The notebook editor's brush nibs and eraser glyphs ({nibs, glyphs}), injected by the host.
const INK_ICONS = /*INK_ICONS*/null;
const INK_SCALE = 0.6;     // Notebook page units to canvas world units.
const INK_PADDING = 12;    // World units between the ink and its card edge.
const INK_JOIN = 160;      // Strokes this close to the last drawing join it.
const INK_PRESETS = 2;     // Saved pens beside the pen: three brushes in all, as in the notebook editor.
const ink = {
    active: false,
    tool: 15,
    color: 0,
    width: 2,
    erasing: false,
    selecting: false,       // the lasso
    eraser: 'partial',      // 'partial' cuts strokes, 'whole' removes the strokes it touches
    eraserSize: 16,         // screen pixels
    presets: [],            // saved pens [{id, brush: [tool, color, width]}], from the host
    pen: null,              // id of the saved pen in use
    inline: false,          // the drawing tools sit on the toolbar row (fitTools)
    lastMode: 'pen',        // the tool drawing comes back to: 'pen', 'erase' or 'select'
    penSeen: false,         // a pen drew here, so on phones and tablets fingers point
    penPoints: false,       // the user chose to use the pen as a pointer, like a finger
    // Fingers and the mouse draw too: Draw was turned on with its button.
    // When a pen turned drawing on by itself, they keep panning and selecting.
    anyInput: false,
    // The system asks fingers never to draw ("Only Draw with Apple Pencil" on iPad and iPhone Duo).
    pencilOnly: false,
    constantPressure: false,  // the stylus reports no usable pressure (iPhone Duo)
    previousMode: 'erase',    // what Apple Pencil's "switch to previous tool" returns to
    draft: null,
    erased: null,
    lastDrawing: null,
};

function inkBrush(tool) {
    // Strokes from a newer version may name a brush this one lacks.
    return INK.brushes[tool] || INK.brushes[17];
}
function inkPressure(brush, width, pressure) {
    const curve = brush.pressure_widths;
    if (!curve)
        return brush.widths[width - 1] * (1 - brush.pressure + brush.pressure * Math.pow(pressure, brush.exponent));
    if (pressure <= curve[0][0])
        return curve[0][1][width - 1];
    for (let i = 1; i < curve.length; i++) {
        const [start, before] = curve[i - 1], [end, after] = curve[i];
        if (pressure <= end)
            return before[width - 1] + (pressure - start) / (end - start) * (after[width - 1] - before[width - 1]);
    }
    return curve.at(-1)[1][width - 1];
}
// Same width rules as the notebook editor: pressure curve, pencil tilt and calligraphy nib.
function inkWidth(samples, i, tool, width) {
    const brush = inkBrush(tool), [x, y, pressure, tilt = 0] = samples[i];
    let w = inkPressure(brush, brush.fixed_width ? 1 : width, pressure);
    if (brush.tilt_widths) {
        const side = Math.max(0, Math.min(1, (tilt - brush.tilt_start) / (brush.tilt_full - brush.tilt_start)));
        w += (brush.tilt_widths[width - 1] - w) * side * side;
    }
    if (brush.directional) {
        const before = samples[i ? i - 1 : Math.min(1, samples.length - 1)];
        const delta = Math.atan2(y - before[1], x - before[0]) - brush.nib_angle;
        w *= Math.hypot(Math.sin(delta), brush.nib_ratio * Math.cos(delta));
    }
    return Math.max(.25, w * INK_SCALE);
}
function fallbackPressure(tool) {
    const intensity = inkBrush(tool).default_intensity;
    return intensity === undefined ? .5 : intensity / 100;
}
function inkRgba(stroke, dark) {
    let rgba;
    if (stroke.tool === 23)
        rgba = INK.shaders[stroke.color];
    else if (stroke.tool === 18)
        rgba = INK.highlights[stroke.color];
    const hex = INK.palette[stroke.color] || '#000000';
    let rgb = rgba ? rgba.slice(0, 3) : [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
    const highlighter = inkBrush(stroke.tool).family === 'highlighter';
    // Dark boards swap black and white ink and use the notebook's dark ink colors.
    if (dark && (rgb.every(v => v === 0) || rgb.every(v => v === 255)))
        rgb = rgb.map(v => 255 - v);
    else if (dark && !highlighter)
        rgb = INK.dark_ink_colors[rgb.join(',')] || rgb;
    const alpha = (rgba ? rgba[3] / 255 : 1) * (dark && highlighter ? .36 : 1);
    return `rgba(${rgb.join(',')},${alpha})`;
}
function inkPath(points, family) {
    // points: [x, y, width] in the drawing's coordinate space.
    const path = new Path2D();
    if (family === 'calligraphy') {
        const {nib_angle: angle, nib_ratio: ratio} = inkBrush(21);
        for (let i = 0; i < points.length; i++) {
            const [x, y, w] = points[i];
            path.moveTo(x + Math.cos(angle) * w / 2, y + Math.sin(angle) * w / 2);
            path.ellipse(x, y, w / 2, Math.max(.2, w / 2 * ratio * 2), angle, 0, Math.PI * 2);
        }
    }
    for (let i = 0; i < points.length; i++) {
        const [bx, by, bw] = points[i], r = bw / 2;
        path.moveTo(bx + r, by);
        path.arc(bx, by, r, 0, Math.PI * 2);
        if (!i)
            continue;
        const [ax, ay, aw] = points[i - 1], dx = bx - ax, dy = by - ay, length = Math.hypot(dx, dy);
        if (!length)
            continue;
        const nx = -dy / length, ny = dx / length, ar = aw / 2;
        path.moveTo(ax + nx * ar, ay + ny * ar);
        path.lineTo(ax - nx * ar, ay - ny * ar);
        path.lineTo(bx - nx * r, by - ny * r);
        path.lineTo(bx + nx * r, by + ny * r);
        path.closePath();
    }
    return path;
}
function strokeTriples(stroke) {
    const result = [];
    for (let i = 0; i + 2 < stroke.points.length; i += 3)
        result.push([stroke.points[i] / 4, stroke.points[i + 1] / 4, stroke.points[i + 2] / 4]);
    return result;
}
const inkPaths = new WeakMap();
function paintStroke(c, stroke, dark, path = inkPaths.get(stroke)) {
    if (!path) {
        path = inkPath(strokeTriples(stroke), inkBrush(stroke.tool).family);
        inkPaths.set(stroke, path);
    }
    const marker = ['highlighter', 'shader'].includes(inkBrush(stroke.tool).family);
    // Like a real highlighter, light boards darken what is underneath instead of covering it.
    c.globalCompositeOperation = marker && !dark ? 'multiply' : 'source-over';
    c.fillStyle = inkRgba(stroke, dark);
    c.fill(path);
    c.globalCompositeOperation = 'source-over';
}
// Paint a drawing card; called from the shared paint loop.
function paintDrawing(c, n, active, palette, z) {
    // While erasing, show what is left of this drawing.
    const erased = ink.erased?.get(n.id);
    if (erased) {
        for (const stroke of erased)
            paintStroke(c, stroke, board.dark, inkPath(stroke.world, inkBrush(stroke.tool).family));
        return;
    }
    const [vw, vh] = n.viewBox || [n.width, n.height];
    c.save();
    c.translate(n.x, n.y);
    c.scale(n.width / Math.max(1, vw), n.height / Math.max(1, vh));
    for (const stroke of n.strokes || [])
        paintStroke(c, stroke, board.dark);
    c.restore();
    if (active) {
        c.save();
        c.setLineDash([6 / z, 4 / z]);
        c.strokeStyle = palette.selection;
        c.lineWidth = 1.5 / z;
        c.strokeRect(n.x, n.y, n.width, n.height);
        c.restore();
    }
}
function paintInkDraft(c) {
    const d = ink.draft;
    if (d?.lasso?.length > 1) {
        const z = board.camera.z;
        c.save();
        c.setLineDash([5 / z, 4 / z]);
        c.strokeStyle = board.palette.selection;
        c.lineWidth = 1.5 / z;
        c.beginPath();
        d.lasso.forEach((p, i) => i ? c.lineTo(p.x, p.y) : c.moveTo(p.x, p.y));
        c.closePath();
        c.stroke();
        c.globalAlpha = .08;
        c.fillStyle = board.palette.selection;
        c.fill();
        c.restore();
        return;
    }
    if (!d?.samples?.length)
        return;
    const points = d.samples.map((s, i) => [s[0], s[1], inkWidth(d.samples, i, d.tool, d.width)]);
    const path = inkPath(points, inkBrush(d.tool).family);
    paintStroke(c, d, board.dark, path);
}

// Card geometry <-> world-space strokes.
function worldStrokes(n) {
    const [vw, vh] = n.viewBox || [n.width, n.height];
    const sx = n.width / Math.max(1, vw), sy = n.height / Math.max(1, vh), sw = Math.sqrt(sx * sy);
    return (n.strokes || []).map(stroke => ({
        ...stroke,
        world: strokeTriples(stroke).map(([x, y, w]) => [n.x + x * sx, n.y + y * sy, w * sw])
    }));
}
function drawingFromWorld(id, strokes) {
    let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity;
    for (const s of strokes)
        for (const [x, y, w] of s.world) {
            left = Math.min(left, x - w);
            top = Math.min(top, y - w);
            right = Math.max(right, x + w);
            bottom = Math.max(bottom, y + w);
        }
    const x = Math.floor(left - INK_PADDING), y = Math.floor(top - INK_PADDING);
    const width = Math.max(8, Math.ceil(right + INK_PADDING) - x), height = Math.max(8, Math.ceil(bottom + INK_PADDING) - y);
    const quarter = v => Math.round(v * 4);
    return {
        id, type: 'drawing', x, y, width, height, viewBox: [width, height],
        strokes: strokes.map(s => ({
            tool: s.tool, color: s.color, width: s.width,
            points: s.world.flatMap(([px, py, w]) => [quarter(px - x), quarter(py - y), Math.max(1, quarter(w))])
        }))
    };
}
function drawingAt(world, margin = 0) {
    const nodes = board.model.rows.nodes;
    for (let i = nodes.length - 1; i >= 0; i--) {
        const n = nodes[i];
        if (n.type === 'drawing' && world.x >= n.x - margin && world.y >= n.y - margin &&
            world.x <= n.x + n.width + margin && world.y <= n.y + n.height + margin)
            return n;
    }
    return null;
}
function commitStroke(d) {
    if (d.samples.length === 0)
        return;
    if (d.samples.length === 1)
        d.samples.push([d.samples[0][0] + .01, d.samples[0][1], d.samples[0][2], d.samples[0][3]]);
    const stroke = {
        tool: d.tool, color: d.color, width: d.width,
        world: d.samples.map((s, i) => [s[0], s[1], inkWidth(d.samples, i, d.tool, d.width)])
    };
    const start = {x: d.samples[0][0], y: d.samples[0][1]};
    const last = board.model.nodes.get(ink.lastDrawing);
    const target = drawingAt(start) || (last?.type === 'drawing' && drawingAt(start, INK_JOIN) === last ? last : null);
    const id = target ? target.id : board.model.freshId();
    const node = drawingFromWorld(id, [...(target ? worldStrokes(target) : []), stroke]);
    if (target)
        Object.assign(node, {color: target.color}), node.color === undefined && delete node.color;
    board.editRows([[id, node]]);
    ink.lastDrawing = id;
}
// The eraser either removes every stroke it touches ('whole') or cuts the
// touched part out, leaving the rest of the stroke in pieces ('partial').
function eraseAt(world) {
    const radius = ink.eraserSize / 2 / board.camera.z;
    for (const n of board.model.rows.nodes) {
        if (n.type !== 'drawing' || world.x < n.x - radius || world.y < n.y - radius ||
            world.x > n.x + n.width + radius || world.y > n.y + n.height + radius)
            continue;
        const strokes = ink.erased.get(n.id) || worldStrokes(n);
        const near = ([x, y, w]) => Math.hypot(x - world.x, y - world.y) <= radius + w / 2;
        let changed = false;
        const kept = [];
        // Hit when the eraser touches any segment, not only a sampled point.
        const touches = stroke => stroke.world.some((p, i) => i ?
            lineDistance(world, {x: stroke.world[i - 1][0], y: stroke.world[i - 1][1]}, {x: p[0], y: p[1]}) <= radius + p[2] / 2 :
            near(p));
        for (const stroke of strokes) {
            if (!touches(stroke)) {
                kept.push(stroke);
                continue;
            }
            changed = true;
            if (ink.eraser === 'whole')
                continue;
            let run = [];
            for (const point of densify(stroke.world, radius / 2)) {
                if (near(point)) {
                    if (run.length > 1)
                        kept.push({...stroke, world: run});
                    run = [];
                } else
                    run.push(point);
            }
            if (run.length > 1)
                kept.push({...stroke, world: run});
        }
        if (changed)
            ink.erased.set(n.id, kept);
    }
}
// Extra points along long segments, so a cut lands where the eraser was.
function densify(points, step) {
    const out = [];
    points.forEach((p, i) => {
        const q = points[i - 1];
        if (q) {
            const gaps = Math.min(64, Math.floor(Math.hypot(p[0] - q[0], p[1] - q[1]) / Math.max(step, .5)));
            for (let k = 1; k < gaps; k++) {
                const t = k / gaps;
                out.push([q[0] + (p[0] - q[0]) * t, q[1] + (p[1] - q[1]) * t, q[2] + (p[2] - q[2]) * t]);
            }
        }
        out.push(p);
    });
    return out;
}
function commitErase() {
    const rows = [...ink.erased].map(([id, strokes]) => [id, strokes.length ? drawingFromWorld(id, strokes) : null]);
    ink.erased = null;
    if (rows.length)
        board.editRows(rows);
}

// Lasso: draw a loop around strokes to pick them up; a tap picks the stroke
// under it. Only the strokes move: cards and other ink stay where they are.
// Strokes picked from part of a drawing are split into their own drawing,
// so dragging moves only them, like moving lines in the notebook editor.
function insidePolygon(x, y, polygon) {
    let inside = false;
    for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
        const a = polygon[i], b = polygon[j];
        if ((a.y > y) !== (b.y > y) && x < (b.x - a.x) * (y - a.y) / (b.y - a.y) + a.x)
            inside = !inside;
    }
    return inside;
}
function selectInk(lasso) {
    const pad = 6 / board.camera.z, xs = lasso.map(p => p.x), ys = lasso.map(p => p.y);
    const box = {left: Math.min(...xs) - pad, top: Math.min(...ys) - pad,
                 right: Math.max(...xs) + pad, bottom: Math.max(...ys) + pad};
    const tap = box.right - box.left < 3 * pad && box.bottom - box.top < 3 * pad, at = lasso[0];
    // A stroke is in the loop when most of it is.
    const touches = s => tap ?
        s.world.some(([x, y, w], i) => lineDistance(at, {x: s.world[Math.max(0, i - 1)][0], y: s.world[Math.max(0, i - 1)][1]},
                                                    {x, y}) <= pad + w / 2) :
        s.world.filter(([x, y]) => insidePolygon(x, y, lasso)).length * 2 >= s.world.length;
    const picked = [], rows = [], split = [];
    for (const n of board.model.rows.nodes) {
        if (n.type !== 'drawing' || n.x > box.right || n.y > box.bottom ||
            n.x + n.width < box.left || n.y + n.height < box.top)
            continue;
        const strokes = worldStrokes(n), chosen = strokes.filter(touches);
        if (!chosen.length)
            continue;
        if (chosen.length === strokes.length) {
            picked.push(n.id);
            continue;
        }
        split.push(...chosen);
        const rest = drawingFromWorld(n.id, strokes.filter(s => !chosen.includes(s)));
        if (n.color !== undefined)
            rest.color = n.color;
        rows.push([n.id, rest]);
    }
    if (split.length) {
        const id = board.model.freshId();
        rows.push([id, drawingFromWorld(id, split)]);
        picked.push(id);
        board.editRows(rows);
    }
    board.pick(null);
    for (const id of picked)
        board.pick(id, false, true);
    board.tell(picked.length ? 'Drag the selected ink to move it.' : '');
}

// Pointer input: registered on the stage in the capture phase so drawing
// takes priority over the canvas pan/select gestures while the Draw tool is on.
function inkSample(ev) {
    const r = canvas.getBoundingClientRect(), w = board.world({x: ev.clientX - r.left, y: ev.clientY - r.top});
    const pen = ev.pointerType === 'pen';
    // Some styluses report no usable pressure (iPhone Duo); they draw at the fixed pressure.
    const pressure = pen && ev.pressure > 0 && !ink.constantPressure ? ev.pressure : fallbackPressure(ink.tool);
    let tilt = 0;
    if (pen && typeof ev.altitudeAngle === 'number')
        tilt = 1 - ev.altitudeAngle / (Math.PI / 2);
    else if (pen && (ev.tiltX || ev.tiltY))
        tilt = Math.min(1, Math.max(Math.abs(ev.tiltX || 0), Math.abs(ev.tiltY || 0)) / 90);
    return [w.x, w.y, pressure, tilt];
}
// The eraser end of a stylus (Surface, Wacom, some Android pens) reports button 5 / buttons 32.
function penEraser(ev) {
    return ev.pointerType === 'pen' && (ev.button === 5 || (ev.buttons & 32) !== 0);
}
function inkWorld(ev) {
    const r = canvas.getBoundingClientRect();
    return board.world({x: ev.clientX - r.left, y: ev.clientY - r.top});
}
// On phones and tablets a pen always draws on a board, as in notes apps: it
// turns Draw on by itself, with fingers still panning and selecting. Fingers
// (and the mouse) draw once Draw is chosen with its button, unless the system
// asks for pen-only drawing. On desktop, pens follow the Draw button like the mouse.
function inkOwns(ev) {
    if (ev.target !== canvas || !board.model?.writable || !board.container || dialog.open)
        return false;
    if (ev.pointerType === 'pen' && !ink.penPoints) {
        ink.penSeen = true;
        // The pen comes back to the tool it last drew with.
        if (!ink.active && board.mobile)
            setDrawing(true, false);
        return ink.active;
    }
    // A finger (or a pen used as one) that may not draw goes back to pointing:
    // it pans and selects, and the pen's next stroke picks its tool up again.
    if (ev.pointerType !== 'mouse' && board.mobile && ink.active && !fingersDraw()) {
        setDrawing(false);
        return false;
    }
    if (!ink.active || !ink.anyInput)
        return false;
    return ev.pointerType === 'mouse' ? ev.button === 0 : fingersDraw();
}
// A hand resting on the screen while a pen draws (or just after it lifts,
// or while it hovers over a board fingers draw on) never pans or draws.
const PEN_GRACE = 250;  // ms
let penContact = false, penNear = false, penBlockedUntil = 0;
// Fingers draw only with a tool chosen by hand, before any pen has drawn here,
// and unless the system asks for pen-only drawing.
function fingersDraw() {
    return ink.active && ink.anyInput && !ink.pencilOnly && !(board.mobile && ink.penSeen && !ink.penPoints);
}
function palmBlocked(ev) {
    return ev.pointerType === 'touch' && ev.target === canvas &&
        (penContact || (penNear && fingersDraw()) || performance.now() < penBlockedUntil);
}
// A finger stroke or pan that started just before the pen arrived was the hand.
function rejectPendingTouch() {
    if (ink.draft && ink.draft.touch) {
        ink.draft = null;
        ink.erased = null;
        board.draw();
    }
    abandon();
}
function notePenDown() {
    penContact = true;
    rejectPendingTouch();
}
// iPad Pencil hover from UIKit (features/notebooks/mobile/ios_input.py), in web
// view coordinates; a pen above the toolbars leaves fingers alone.
window.logisticsPenProximity = (nearby, x = 0, y = 0, width = innerWidth, height = innerHeight) => {
    const over = nearby && width > 0 && height > 0 &&
        document.elementFromPoint(x * innerWidth / width, y * innerHeight / height) === canvas;
    if (over && !penNear && fingersDraw())
        rejectPendingTouch();
    if (!over && penNear)
        penBlockedUntil = performance.now() + PEN_GRACE;
    penNear = over;
};
function notePenUp() {
    penContact = false;
    penBlockedUntil = performance.now() + PEN_GRACE;
}
function resetPenContact() {
    penContact = penNear = false;
    penBlockedUntil = 0;
}
window.addEventListener('blur', resetPenContact);
document.addEventListener('visibilitychange', () => {
    if (document.hidden)
        return resetPenContact();
    // Back from the background: the system's pen-only choice may have changed.
    if (board.model && board.mobile)
        board.send({op: 'pencilOnly'});
});
// Apple Pencil double-tap or Pencil Pro squeeze, as chosen in Settings › Apple Pencil
// (the host reads UIPencilInteraction's preferred action). It turns drawing on first.
board.pencilAction = action => {
    if (!board.model?.writable || !board.container || dialog.open)
        return;
    if (!['switchEraser', 'switchPrevious', 'showColorPalette', 'showInkAttributes', 'showContextualPalette']
        .includes(action))
        return;
    if (!ink.active)
        setDrawing(true, false);
    if (action === 'switchEraser')
        setInkMode(ink.erasing ? (ink.previousMode === 'erase' ? 'pen' : ink.previousMode) : 'erase');
    else if (action === 'switchPrevious')
        setInkMode(ink.previousMode === inkMode() ? 'pen' : ink.previousMode);
    // The palettes are the pen bar, now showing.
    else if (ink.erasing || ink.selecting)
        setInkMode('pen');
};
board.setPencilOnly = value => {
    ink.pencilOnly = !!value;
    renderDrawButton();
};
const stage = document.getElementById('stage');
for (const name of ['pointerdown', 'pointermove'])
    stage.addEventListener(name, ev => {
        if (ev.pointerType === 'pen' && name === 'pointermove' && !ev.buttons && fingersDraw())
            penBlockedUntil = performance.now() + PEN_GRACE;
        if (!palmBlocked(ev))
            return;
        ev.preventDefault();
        ev.stopImmediatePropagation();
    }, true);
stage.addEventListener('pointerdown', ev => {
    if (ev.pointerType === 'pen' && ev.target === canvas && !ink.penPoints)
        notePenDown();
    if (!inkOwns(ev))
        return;
    if (ink.selecting) {
        const w = inkWorld(ev);
        // Pressing on ink that is already selected lets the canvas move it.
        if (board.model.rows.nodes.some(n => n.type === 'drawing' && board.selected.has(n.id) && includesPoint(n, w)))
            return;
        ink.draft = {pointer: ev.pointerId, select: true, lasso: [w], touch: ev.pointerType === 'touch'};
    } else if (ink.erasing || penEraser(ev)) {
        ink.erased = new Map();
        ink.draft = {pointer: ev.pointerId, erase: true, touch: ev.pointerType === 'touch'};
        eraseAt(board.world({x: ev.clientX - canvas.getBoundingClientRect().left,
                             y: ev.clientY - canvas.getBoundingClientRect().top}));
    } else
        ink.draft = {pointer: ev.pointerId, tool: ink.tool, color: ink.color, width: ink.width, samples: [inkSample(ev)],
                     touch: ev.pointerType === 'touch'};
    ev.preventDefault();
    ev.stopImmediatePropagation();
    try {
        canvas.setPointerCapture(ev.pointerId);
    } catch (error) {
        // A pointer that already ended cannot be captured; the stroke still works.
    }
    board.draw();
}, true);
stage.addEventListener('pointermove', ev => {
    const d = ink.draft;
    if (!d || d.pointer !== ev.pointerId)
        return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    const events = ev.getCoalescedEvents ? ev.getCoalescedEvents() : [ev];
    for (const e of events.length ? events : [ev]) {
        if (d.select) {
            const w = inkWorld(e), last = d.lasso[d.lasso.length - 1];
            if (Math.hypot(w.x - last.x, w.y - last.y) * board.camera.z > 2)
                d.lasso.push(w);
        }
        else if (d.erase) {
            const r = canvas.getBoundingClientRect();
            eraseAt(board.world({x: e.clientX - r.left, y: e.clientY - r.top}));
        } else
            d.samples.push(inkSample(e));
    }
    board.draw();
}, true);
function endInk(ev) {
    if (ev.pointerType === 'pen')
        notePenUp();
    const d = ink.draft;
    if (!d || d.pointer !== ev.pointerId)
        return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    ink.draft = null;
    if (d.select) {
        if (ev.type !== 'pointercancel')
            selectInk(d.lasso);
    } else if (ev.type === 'pointercancel')
        ink.erased = null;
    else if (d.erase)
        commitErase();
    else
        commitStroke(d);
    board.draw();
}
stage.addEventListener('pointerup', endInk, true);
stage.addEventListener('pointercancel', endInk, true);

// Toolbar: Draw toggles the ink controls, which replace the selection actions.
const INK_TOOLS = [[15, 'Ballpoint'], [17, 'Fineliner'], [16, 'Marker'], [14, 'Pencil'], [13, 'Mechanical pencil'],
                   [21, 'Calligraphy'], [12, 'Paintbrush'], [18, 'Highlighter'], [23, 'Shader']];
function inkSwatch(tool, color) {
    const stroke = {tool, color};
    return inkRgba(stroke, board.dark);
}
const INK_WIDTHS = [[1, 'Thin'], [2, 'Medium'], [3, 'Thick']];
const ERASER_KINDS = [['partial', 'Part of a stroke', 'erase'], ['whole', 'Whole strokes', 'eraseWhole']];
const ERASER_SIZES = [[8, 'Small'], [16, 'Medium'], [32, 'Large']];
function inkIcon(path) {
    return '<svg viewBox="0 0 24 24" aria-hidden="true">' + (path || '') + '</svg>';
}
function inkNib(tool) {
    const name = (INK_TOOLS.find(([t]) => t === tool) || [0, 'Ballpoint'])[1];
    return INK_ICONS?.nibs[name] || INK_ICONS?.glyphs.pen || '';
}
// One choice in a pen option group: a pressed state, an accessible name and a click.
function inkChoice(label, chosen, content, run, className = '') {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = className + (chosen ? ' chosen' : '');
    b.title = label;
    b.setAttribute('aria-label', label);
    b.setAttribute('aria-pressed', String(chosen));
    b.innerHTML = content;
    b.onclick = run;
    return b;
}
// The options popover under the bar: the pen's brush, color and width, or the
// eraser's kind and size, as the notebook editor's writing tools show them.
function openInkPanel(name) {
    const panel = name === 'pen' ? $('inkPanel') : name === 'erase' ? $('eraserPanel') : null;
    for (const [id, button] of [['inkPanel', 'inkPen'], ['eraserPanel', 'inkErase']]) {
        $(id).hidden = $(id) !== panel;
        $(button).setAttribute('aria-expanded', String($(id) === panel));
    }
    panel?.querySelector('[aria-pressed=true]')?.focus({preventScroll: true});
}
function inkPanelOpen() {
    return !$('inkPanel').hidden || !$('eraserPanel').hidden;
}
function renderInkTools() {
    const brush = inkBrush(ink.tool), colors = brush.colors;
    if (!colors.includes(ink.color))
        ink.color = colors[0];
    const current = inkSwatch(ink.tool, ink.color);
    $('inkPen').querySelector('svg').innerHTML = inkNib(ink.tool);
    $('inkPen').querySelector('.ink-dot').style.background = current;
    $('inkBrushes').replaceChildren(...INK_TOOLS.map(([tool, label]) =>
        inkChoice(label, tool === ink.tool, inkIcon(inkNib(tool)) + '<span>' + label + '</span>', () => {
            ink.tool = tool;
            if (!inkBrush(tool).colors.includes(ink.color))
                ink.color = inkBrush(tool).colors[0];
            penChanged();
            renderInkTools();
        }, 'brush-card')));
    $('inkColors').replaceChildren(...colors.map(color =>
        inkChoice('Color ' + (color + 1), color === ink.color,
                  '<span class="disc" style="background:' + inkSwatch(ink.tool, color) + '"></span>', () => {
            ink.color = color;
            penChanged();
            renderInkTools();
        }, 'swatch')));
    // A highlighter has one width, so only Thin stays, as in the notebook editor.
    $('inkWidths').replaceChildren(...INK_WIDTHS.filter(([width]) => !brush.fixed_width || width === 1).map(([width, label]) =>
        inkChoice(brush.fixed_width ? 'Fixed width' : label, brush.fixed_width || width === ink.width,
                  '<svg viewBox="0 0 60 20" aria-hidden="true"><path d="M14 10h32" stroke-width="' + (brush.fixed_width ? 6 : width * 2) +
                  '"/></svg><span>' + (brush.fixed_width ? 'Fixed' : label) + '</span>', () => {
            if (brush.fixed_width)
                return;
            ink.width = width;
            penChanged();
            renderInkTools();
        })));
    $('inkEraserKinds').replaceChildren(...ERASER_KINDS.map(([kind, label, glyph]) =>
        inkChoice(label, kind === ink.eraser, inkIcon(INK_ICONS?.glyphs[glyph]) + '<span>' + label + '</span>', () => {
            ink.eraser = kind;
            renderInkTools();
        })));
    $('inkEraserSizes').replaceChildren(...ERASER_SIZES.map(([size, label]) =>
        inkChoice(label + ' eraser', size === ink.eraserSize,
                  '<svg viewBox="0 0 60 20" aria-hidden="true"><circle cx="30" cy="10" r="' + size / 4 + '"/></svg><span>' + label + '</span>', () => {
            ink.eraserSize = size;
            renderInkTools();
        })));
    if (!ink.active || (ink.selecting && inkPanelOpen()) || (ink.erasing && !$('inkPanel').hidden) ||
        (!ink.erasing && !$('eraserPanel').hidden))
        openInkPanel(null);
    renderPens();
    renderToolStates();
    canvas.style.cursor = !ink.active ? '' : ink.selecting ? 'default' : 'crosshair';
}
// Which drawing tool is lit: none while the board is in pointer mode.
function renderToolStates() {
    for (const [id, on] of [['inkPen', ink.active && !ink.erasing && !ink.selecting && ink.pen === null],
                            ['inkErase', ink.active && ink.erasing], ['inkSelect', ink.active && ink.selecting]]) {
        $(id).setAttribute('aria-pressed', String(on));
        $(id).classList.toggle('chosen', on);
    }
    $('inkPen').title = ink.inline ? 'Pen (hold for brush, color and width)' : 'Pen: press again for brush, color and width';
    $('inkErase').title = ink.inline ? 'Eraser (E, hold for its kind and size)' : 'Eraser (E): tap again for its kind and size';
}
function inkMode() {
    return ink.erasing ? 'erase' : ink.selecting ? 'select' : 'pen';
}
function setInkMode(mode) {
    if (ink.active && mode !== inkMode())
        ink.previousMode = inkMode();
    ink.erasing = mode === 'erase';
    ink.selecting = mode === 'select';
    if (!ink.selecting) {
        board.pick(null);
        board.tell('');
    }
    renderInkTools();
}
// anyInput: fingers and the mouse draw too (false when a pen turned Draw on).
// Drawing comes back on with the tool it last used.
function setDrawing(active, anyInput = true) {
    if (ink.active && !active)
        ink.lastMode = inkMode();
    ink.active = active && !!board.model?.writable && board.container;
    ink.anyInput = ink.active && anyInput;
    ink.lastDrawing = null;
    renderDrawButton();
    $('inkTools').hidden = !ink.active && !ink.inline;
    if (!ink.active)
        openInkPanel(null);
    ink.erasing = ink.active && ink.lastMode === 'erase';
    ink.selecting = ink.active && ink.lastMode === 'select';
    canvas.style.cursor = '';
    board.pick(null);
    renderInkTools();
    board.controls();
}
// On the toolbar row a tool turns drawing on with itself, and tapped again
// returns the board to pointing. In the floating bar (narrow screens), Draw
// does that and a second tap opens the tool's options.
function chooseTool(mode, preset) {
    const current = ink.active && inkMode() === mode && (preset === undefined || ink.pen === preset);
    if (ink.inline && current)
        return setDrawing(false);
    if (!ink.active)
        setDrawing(true);
    if (preset !== undefined)
        ink.pen = preset;
    setInkMode(mode);
}
// Hold or right-click a tool for its options, in either place.
function holdForOptions(button, open) {
    let timer = 0;
    button.addEventListener('contextmenu', ev => {
        ev.preventDefault();
        open();
    });
    button.addEventListener('pointerdown', () => {
        timer = setTimeout(() => {
            button.dataset.held = '1';
            open();
        }, 550);
    });
    for (const name of ['pointerup', 'pointerleave', 'pointercancel'])
        button.addEventListener(name, () => clearTimeout(timer));
}
function heldOnce(button) {
    const held = !!button.dataset.held;
    delete button.dataset.held;
    return held;
}
board.inkTheme = () => {
    if (ink.active)
        renderInkTools();
};
function renderDrawButton() {
    const button = $('draw');
    button.setAttribute('aria-pressed', String(ink.active));
    button.classList.toggle('chosen', ink.active);
    button.title = ink.active ? 'Stop drawing (P)' : 'Draw on the board (P)';
}
// The Draw button, menu command and P key: drawing on (with the last tool) or off.
function toggleDrawing() {
    setDrawing(!ink.active);
}
$('draw').onclick = toggleDrawing;
// Saved pens: up to INK_PRESETS. A Better Canvas board keeps them in its file and
// saves them with the board; other boards share the device's pens. Choosing one
// sets the brush, color and width; changing those while it is chosen updates
// it, as the notebook editor's presets do. Right-click or hold to remove.
function penBrush() {
    return [ink.tool, ink.color, inkBrush(ink.tool).fixed_width ? 1 : ink.width];
}
function penName([tool, color, width]) {
    const brush = (INK_TOOLS.find(([t]) => t === tool) || [0, 'Pen'])[1];
    const size = inkBrush(tool).fixed_width ? '' : ', ' + ['thin', 'medium', 'thick'][width - 1];
    return brush + size;
}
function savePens(pens) {
    ink.presets = pens;
    if (board.container) {
        board.pensChanged = true;
        board.changed();
    } else {
        board.send({op: 'pens', pens});
    }
    renderPens();
}
function penChanged() {
    const pen = ink.presets.find(p => p.id === ink.pen);
    if (pen && pen.brush.join() !== penBrush().join())
        savePens(ink.presets.map(p => p === pen ? {id: p.id, brush: penBrush()} : p));
}
function removePen(id) {
    if (ink.pen === id)
        ink.pen = null;
    savePens(ink.presets.filter(p => p.id !== id));
}
function renderPens() {
    const box = $('inkPresets');
    box.replaceChildren();
    for (const pen of ink.presets) {
        const [tool, color, width] = pen.brush, chosen = ink.active && pen.id === ink.pen && !ink.erasing && !ink.selecting;
        // The pen's nib, its color dot and a bar as thick as its width, like the notebook's saved brushes.
        const b = inkChoice('Pen: ' + penName(pen.brush), chosen,
            inkIcon(inkNib(tool)) + '<span class="ink-dot" style="background:' + inkSwatch(tool, color) +
            '"></span><span class="bar" style="height:' + (inkBrush(tool).fixed_width ? 3 : width) + 'px"></span>', () => {
                if (b.dataset.held)
                    return void delete b.dataset.held;
                // On the row a second press goes back to pointing (chooseTool); in the bar it edits the pen.
                if (chosen && !ink.inline)
                    return openInkPanel($('inkPanel').hidden ? 'pen' : null);
                [ink.tool, ink.color, ink.width] = [tool, color, inkBrush(tool).fixed_width ? ink.width : width];
                chooseTool('pen', pen.id);
            }, 'filled');
        b.title += ' (right-click or hold to remove)';
        const menu = () => openCardMenu([{label: 'Remove pen', icon: 'remove', run: () => removePen(pen.id)}], b);
        b.oncontextmenu = ev => {
            ev.preventDefault();
            menu();
        };
        let timer = 0;
        b.onpointerdown = () => {
            timer = setTimeout(() => {
                b.dataset.held = '1';
                menu();
            }, 550);
        };
        b.onpointerup = b.onpointerleave = b.onpointercancel = () => clearTimeout(timer);
        box.append(b);
    }
    if (ink.presets.length < INK_PRESETS && board.model?.writable) {
        const add = inkChoice('Save this pen', false, inkIcon(INK_ICONS?.glyphs.plus), () => {
            const id = Math.random().toString(36).slice(2, 12);
            ink.pen = id;
            savePens([...ink.presets, {id, brush: penBrush()}]);
            if (!ink.active)
                setDrawing(true);
            setInkMode('pen');
        });
        add.removeAttribute('aria-pressed');
        box.append(add);
    }
    // A saved pen more or less changes the drawing tools' width: place them again.
    if (!$('inkTools').hidden)
        fitTools();
}
// In the floating bar a second press on the active brush opens its options. On the
// row, where Draw is hidden, a second press goes back to pointing; hold for options.
$('inkPen').onclick = () => {
    if (heldOnce($('inkPen')))
        return;
    if (!ink.inline && ink.active && inkMode() === 'pen' && ink.pen === null)
        return openInkPanel($('inkPanel').hidden ? 'pen' : null);
    openInkPanel(null);
    chooseTool('pen', null);
};
// Holding the pen opens its brush, color and width, keeping a chosen saved pen.
holdForOptions($('inkPen'), () => {
    if (!ink.active || inkMode() !== 'pen')
        chooseTool('pen', ink.pen);
    openInkPanel('pen');
});
$('inkErase').onclick = () => {
    if (heldOnce($('inkErase')))
        return;
    if (ink.inline || !ink.erasing)
        chooseTool('erase');
    else
        openInkPanel($('eraserPanel').hidden ? 'erase' : null);
};
// Options open over the tools; a tool chosen this way is chosen for drawing too.
holdForOptions($('inkErase'), () => {
    if (!ink.erasing)
        chooseTool('erase');
    openInkPanel('erase');
});
// A press anywhere else closes the options, as the notebook editor's panel does.
document.addEventListener('pointerdown', ev => {
    if (inkPanelOpen() && !ev.target.closest?.('.ink-panel, #inkPen, #inkPresets, #inkErase'))
        openInkPanel(null);
}, true);
for (const id of ['inkPanel', 'eraserPanel'])
    $(id).addEventListener('keydown', ev => {
        if (ev.key === 'Escape') {
            ev.stopPropagation();
            openInkPanel(null);
            $(id === 'inkPanel' ? 'inkPen' : 'inkErase').focus({preventScroll: true});
        }
    });
$('inkSelect').onclick = () => ink.inline ? chooseTool('select') : setInkMode(ink.selecting ? 'pen' : 'select');
board.setPenPoints = value => {
    ink.penPoints = !!value;
};
