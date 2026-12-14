'use strict';
const contacts = new Map();
let pinch = null, drag = null, space = false, holdTimer = 0, lastTap = null, wheelLines = 0;
// Wheel notches and zoom buttons ease to their level (services/web_assets/smooth_zoom.js).
board.smooth = createSmoothZoom({
    get: () => board.camera.z,
    set: (z, p) => board.zoom(z, p ?? undefined),
    min: 1e-14, max: 12,
});
// Connection dots sit in the middle of each side of the card under the mouse
// (or the selected card on touch screens); drag from one to another card.
const SIDES = ['top', 'right', 'bottom', 'left'];
function sidePoint(n, side) {
    return side === 'top'    ? {x: n.x + n.width / 2, y: n.y} :
           side === 'right'  ? {x: n.x + n.width, y: n.y + n.height / 2} :
           side === 'bottom' ? {x: n.x + n.width / 2, y: n.y + n.height} :
                               {x: n.x, y: n.y + n.height / 2};
}
function connectable(n) {
    return !!n && n.type !== 'drawing' && board.model.writable && !ink.active;
}
function dotCards() {
    const ids = new Set();
    if (board.hover)
        ids.add(board.hover);
    if (board.selected.size === 1)
        ids.add([...board.selected][0]);
    return [...ids].map(id => board.model.nodes.get(id)).filter(connectable).map(n => board.geometry(n));
}
function dotAt(world, cards = dotCards()) {
    const reach = 11 / board.camera.z;
    for (const n of cards)
        for (const side of SIDES) {
            const s = sidePoint(n, side);
            if (Math.hypot(world.x - s.x, world.y - s.y) < reach)
                return {id: n.id, side};
        }
    return null;
}
// Where a connection being dragged would land: a side dot of the card under
// the pointer, or that card with its side left automatic.
function linkTarget(world, from) {
    const z = board.camera.z;
    for (let i = board.model.rows.nodes.length - 1; i >= 0; i--) {
        const n = board.geometry(board.model.rows.nodes[i]);
        if (n.id === from || !connectable(n))
            continue;
        let best = null;
        for (const side of SIDES) {
            const s = sidePoint(n, side), d = Math.hypot(world.x - s.x, world.y - s.y);
            if (d < 24 / z && (!best || d < best.d))
                best = {id: n.id, side, d};
        }
        if (best)
            return best;
        if (includesPoint(n, world, 4 / z) && n.type !== 'group' && n.type !== 'column')
            return {id: n.id, side: null};
    }
    return null;
}
function hit(p) {
    const world = board.world(p), tolerance = 7 / board.camera.z;
    if (board.model.writable) {
        const dot = dotAt(world);
        if (dot)
            return {id: dot.id, connect: dot.side};
    }
    const nodes = board.model.rows.nodes;
    let group = null;
    for (let i = nodes.length - 1; i >= 0; i--) {
        const n = board.geometry(nodes[i]);
        // Ink lies over other cards; only the Select pen tool picks it up, so
        // clicks and drags pass through to the cards and board beneath.
        if (n.type === 'drawing' && !board.selected.has(n.id))
            continue;
        if (!includesPoint(n, world, tolerance))
            continue;
        // The corner grip resizes any card (other than ink and headings) the
        // mouse is over; with touch and pens only the selected card, so
        // dragging another card's corner moves it. A selected card's grip is
        // a little easier to catch.
        const chosen = board.selected.has(n.id);
        const reach = (chosen ? 18 : 13) / board.camera.z;
        const handle = n.type !== 'drawing' && (n.type !== 'heading' || chosen) && (chosen || !board.touchInput) &&
            Math.hypot(world.x - n.x - n.width, world.y - n.y - n.height) < reach;
        if (handle && board.model.writable)
            return {id: n.id, resize: true};
        if (n.type !== 'group' && n.type !== 'column')
            return {id: n.id};
        if (!group)
            group = n;
        if (world.y - n.y < 25 ||
            Math.min(world.x - n.x, n.x + n.width - world.x, n.y + n.height - world.y) < tolerance)
            return {id: n.id};
    }
    for (let i = board.model.rows.edges.length - 1; i >= 0; i--) {
        const edge = board.model.rows.edges[i], ends = board.ends(edge);
        if (ends?.some((p, i) => i > 0 && lineDistance(world, ends[i - 1], p) < tolerance))
            return {id: edge.id, edge: true};
    }
    return group ? {id: group.id} : {id: null};
}
function point(ev) {
    const r = canvas.getBoundingClientRect();
    return {x: ev.clientX - r.left, y: ev.clientY - r.top};
}
function between() {
    const [a, b] = [...contacts.values()];
    return {x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, d: Math.max(1, Math.hypot(a.x - b.x, a.y - b.y))};
}
function abandon() {
    clearTimeout(holdTimer);
    drag = null;
    board.link = null;
    board.pending.clear();
    board.marquee = null;
    board.draw();
}
// The last kind of pointer decides how resize grips show (see paintGrip).
// A pen seen hovering (a desktop tablet, Apple Pencil hover) counts as able to hover.
let penHoverAt = -Infinity;
function hovers(ev) {
    if (ev.pointerType === 'pen' && ev.type === 'pointermove' && !ev.buttons)
        penHoverAt = performance.now();
    return ev.pointerType === 'mouse' || (ev.pointerType === 'pen' && performance.now() - penHoverAt < 600);
}
function noteInput(ev) {
    const touch = !hovers(ev);
    if (touch !== board.touchInput) {
        board.touchInput = touch;
        board.gripHover = null;
        board.draw();
    }
}
canvas.addEventListener('pointerdown', ev => {
    if (!board.model || (ev.pointerType === 'mouse' && ![0, 1].includes(ev.button)))
        return;
    noteInput(ev);
    ev.preventDefault();
    canvas.focus({preventScroll: true});
    canvas.setPointerCapture(ev.pointerId);
    const p = point(ev);
    contacts.set(ev.pointerId, p);
    if (contacts.size >= 2) {
        abandon();
        const mid = between();
        pinch = {world: board.world(mid), zoom: board.camera.z, d: mid.d};
        return;
    }
    const target = hit(p), touch = ev.pointerType === 'touch', selected = board.selected.has(target.id);
    let mode = 'pan';
    if (!space && ev.button !== 1) {
        if (target.connect)
            mode = 'connect';
        else if (target.resize)
            mode = 'resize';
        else if (target.id === null && ev.shiftKey)
            mode = 'marquee';
        else if (target.id !== null && !target.edge && board.model.writable && (!touch || selected))
            mode = 'move';
    }
    drag = {
        p,
        world: board.world(p),
        last: p,
        mode,
        target,
        extend: ev.shiftKey,
        dx: 0,
        dy: 0,
        moved: false,
        held: false,
        touch
    };
    if (touch) {
        holdTimer = setTimeout(() => {
            if (!drag || drag.moved || pinch)
                return;
            drag.held = true;
            if (target.id === null && board.model.writable) {
                add(board.world(p));
                return;
            }
            if (target.id !== null) {
                board.pick(target.id, target.edge, board.selected.size > 0 && !selected);
                drag.mode = !target.edge && board.model.writable ? 'move' : 'pan';
            }
        }, 500);
    }
});
canvas.addEventListener('pointermove', ev => {
    if (!contacts.has(ev.pointerId))
        return;
    const p = point(ev);
    contacts.set(ev.pointerId, p);
    if (pinch && contacts.size >= 2) {
        const mid = between();
        board.zoom(pinch.zoom * mid.d / pinch.d, mid);
        board.camera.x = mid.x - pinch.world.x * board.camera.z;
        board.camera.y = mid.y - pinch.world.y * board.camera.z;
        board.draw();
        return;
    }
    if (!drag || dialog.open)
        return;
    const d = drag;
    if (!d.moved && Math.hypot(p.x - d.p.x, p.y - d.p.y) < (d.touch ? 7 : 3))
        return;
    clearTimeout(holdTimer);
    if (!d.moved && (d.mode === 'move' || d.mode === 'resize')) {
        if (!board.selected.has(d.target.id))
            board.pick(d.target.id, false, d.extend);
        d.ids = d.mode === 'move' ? board.containedSelection() : new Set([d.target.id]);
    }
    d.moved = true;
    const w = board.world(p);
    d.dx = Math.round(w.x - d.world.x);
    d.dy = Math.round(w.y - d.world.y);
    if (d.mode === 'pan') {
        board.camera.x += p.x - d.last.x;
        board.camera.y += p.y - d.last.y;
    } else if (d.mode === 'connect') {
        board.link = {from: d.target.id, side: d.target.connect, to: w, target: linkTarget(w, d.target.id)};
    } else if (d.mode === 'marquee') {
        board.marquee = {a: d.world, b: w};
    } else
        for (const id of d.ids) {
            const n = board.model.nodes.get(id);
            board.pending.set(
                id,
                d.mode === 'resize' ?
                    {...n, width: Math.max(40, n.width + d.dx), height: Math.max(32, n.height + d.dy)} :
                    {...n, x: n.x + d.dx, y: n.y + d.dy});
        }
    d.last = p;
    board.draw();
});
// Double-click or Enter: the card's main action (edit in place, or open).
function activate(target, p) {
    if (target.edge)
        return board.model.writable && board.edit();
    // Double-tapping empty board does nothing: items are added from the toolbar.
    const n = board.model.nodes.get(target.id);
    if (n)
        runPrimary(n.id);
}
function finish(ev) {
    if (!contacts.has(ev.pointerId))
        return;
    const p = point(ev);
    contacts.delete(ev.pointerId);
    clearTimeout(holdTimer);
    if (pinch) {
        if (contacts.size < 2)
            pinch = null;
        abandon();
        return;
    }
    const d = drag;
    if (ev.type === 'pointerup' && d && !dialog.open && d.mode === 'connect') {
        const link = board.link;
        board.link = null;
        if (d.moved && link?.target)
            board.connectSides(link.from, link.side, link.target.id, link.target.side);
        else if (!d.moved) {
            // A tap on a dot: the next card tapped is the other end.
            board.pick(d.target.id);
            board.connection = d.target.id;
            board.connectionSide = d.target.connect;
            board.tell('Choose the card to connect to.');
            board.controls();
        }
    } else if (ev.type === 'pointerup' && d && !dialog.open) {
        if (d.moved && d.mode === 'marquee') {
            const {a, b} = board.marquee;
            for (const n of board.model.rows.nodes) {
                if (n.type !== 'drawing' && n.x >= Math.min(a.x, b.x) && n.y >= Math.min(a.y, b.y) &&
                    n.x + n.width <= Math.max(a.x, b.x) && n.y + n.height <= Math.max(a.y, b.y))
                    board.selected.add(n.id);
            }
            board.edge = null;
            board.controls();
        } else if (d.moved && board.pending.size)
            board.editRows(arrangeColumns([...board.pending]));
        else if (!d.moved && !d.held && ev.button === 0 && !space && d.target.id !== null && !d.target.edge &&
                 board.selected.has(d.target.id) && tapCard(d.target.id, board.world(p))) {
            // A checkbox or other in-card control handled the tap.
        } else if (!d.moved && !d.held && ev.button === 0 && !space) {
            const wasConnecting = board.connection !== null;
            board.pick(d.target.id, d.target.edge, d.extend);
            const now = performance.now();
            if (!wasConnecting && lastTap && lastTap.id === d.target.id && now - lastTap.at < 360 &&
                Math.hypot(p.x - lastTap.p.x, p.y - lastTap.p.y) < 16) {
                activate(d.target, p);
                lastTap = null;
            } else
                lastTap = {id: d.target.id, at: now, p};
        }
    }
    abandon();
}
// The mouse shows the connection dots of the card it is over.
canvas.addEventListener('pointermove', ev => {
    if (!contacts.size)
        noteInput(ev);
    if (board.touchInput || (ev.pointerType === 'pen' && ev.buttons) || contacts.size || !board.model?.writable)
        return;
    // Its resize grip fades in on the card under the mouse (or hovering pen).
    const under = hit(point(ev));
    const grip = !under.edge && under.id !== null ? under.id : null;
    if (grip !== board.gripHover) {
        board.gripHover = grip;
        board.draw();
    }
    const world = board.world(point(ev));
    let over = null;
    const dot = dotAt(world);
    if (dot)
        over = dot.id;
    else {
        const target = hit(point(ev));
        const n = !target.edge && target.id !== null ? board.model.nodes.get(target.id) : null;
        over = connectable(n) && n.type !== 'group' && n.type !== 'column' ? n.id : null;
    }
    canvas.style.cursor = ink.active ? canvas.style.cursor : dot ? 'crosshair' : '';
    if (over !== board.hover) {
        board.hover = over;
        board.draw();
    }
});
canvas.addEventListener('pointerleave', () => {
    if (board.hover || board.gripHover) {
        board.hover = board.gripHover = null;
        board.draw();
    }
});
canvas.addEventListener('pointerup', finish);
canvas.addEventListener('pointercancel', finish);
canvas.addEventListener('lostpointercapture', ev => {
    if (contacts.has(ev.pointerId))
        finish(ev);
});
canvas.addEventListener('wheel', ev => {
    if (!board.model)
        return;
    ev.preventDefault();
    const mult = ev.deltaMode === 1 ? 16 : ev.deltaMode === 2 ? canvas.clientHeight : 1;
    // Over a selected note or text card, the wheel scrolls its text instead of the board.
    const under = !(ev.ctrlKey || ev.metaKey || space) && board.selected.size === 1 ? hit(point(ev)).id : null;
    if (under && board.selected.has(under) && Math.abs(ev.deltaY) > Math.abs(ev.deltaX)) {
        wheelLines += ev.deltaY * mult / 40;
        const lines = Math.trunc(wheelLines);
        wheelLines -= lines;
        if (!lines || scrollCard(under, lines))
            return;
    }
    if (ev.ctrlKey || ev.metaKey || space)
        board.smooth.wheel(ev, point(ev));
    else {
        board.camera.x -= (ev.shiftKey ? ev.deltaY : ev.deltaX) * mult;
        board.camera.y -= (ev.shiftKey ? 0 : ev.deltaY) * mult;
        board.draw();
    }
}, {passive: false});
// Safari and the iPad report a trackpad pinch as gesture events, not Ctrl+wheel.
// Finger pinches arrive that way on iOS too; the pointer pinch keeps those.
board.smooth.gestures(canvas, ev => point(ev), () => contacts.size > 0);
document.addEventListener('keydown', ev => {
    // Typing in an in-place editor or a menu is not a board shortcut.
    if (ev.target.closest?.('input, textarea, select, [contenteditable], #cardmenu, .inplace'))
        return;
    if (!board.model || dialog.open || ev.altKey ||
        (document.activeElement?.tagName === 'BUTTON' && [' ', 'Enter'].includes(ev.key)))
        return;
    const key = ev.key.toLowerCase(), mod = ev.ctrlKey || ev.metaKey, model = board.model;
    if (mod && key === 'z')
        board.history(ev.shiftKey);
    else if (mod && key === 'y')
        board.history(true);
    else if (mod && key === 'a') {
        board.selected = new Set(model.nodes.keys());
        board.edge = null;
        board.controls();
        board.draw();
    } else if (mod && key === 's')
        board.send({op: 'save'});
    else if (mod && (key === '+' || key === '='))
        board.smooth.zoomIn();
    else if (mod && key === '-')
        board.smooth.zoomOut();
    else if (mod && key === '0')
        board.zoom(1);
    else if (mod && !key.startsWith('arrow'))
        return;
    else if (key === ' ') {
        space = true;
    } else if (key === 'escape') {
        if (ink.active)
            setDrawing(false);
        board.connection = null;
        board.tell('');
        board.pick(null);
    } else if (key === '+' || key === '=')
        board.smooth.zoomIn();
    else if (key === '-')
        board.smooth.zoomOut();
    else if (key === '0')
        board.zoom(1);
    else if (key === 'f' || (ev.shiftKey && ev.code === 'Digit1'))
        board.fit();
    else if (ev.shiftKey && ev.code === 'Digit2')
        board.fit(board.selected);
    else if (key === 'j')
        jump(board.connection !== null);
    else if (key === 'n' && model.writable)
        add();
    else if (key === 'p' && model.writable && board.container)
        toggleDrawing();
    else if (key === 'e' && ink.active)
        setInkMode(ink.erasing ? 'pen' : 'erase');
    else if (key === 'v' && ink.active)
        setInkMode(ink.selecting ? 'pen' : 'select');
    else if (key === 'c' && model.writable && board.selected.size === 1) {
        board.connection = [...board.selected][0];
        board.controls();
        jump(true);
    } else if ((key === 'backspace' || key === 'delete') && model.writable)
        board.remove();
    else if (key === 'enter' && board.edge !== null && model.writable)
        board.edit();
    else if (key === 'enter' && board.selected.size === 1)
        activate({id: [...board.selected][0]}, board.center());
    else if (key === 'e' && model.writable)
        board.edit();
    else if ((key === 'pagedown' || key === 'pageup') && board.selected.size === 1 &&
             isPaged(model.nodes.get([...board.selected][0])))
        turnPage(model.nodes.get([...board.selected][0]), key === 'pagedown' ? 1 : -1);
    else if (key.startsWith('arrow')) {
        const step = ev.shiftKey ? 20 : 2,
              dx = key === 'arrowleft' ? -step :
            key === 'arrowright'       ? step :
                                         0;
        const dy = key === 'arrowup' ? -step : key === 'arrowdown' ? step : 0;
        if (board.selected.size && model.writable)
            board.move(dx, dy, ev.ctrlKey);
        else {
            board.camera.x -= dx * 6;
            board.camera.y -= dy * 6;
            board.draw();
        }
    } else if (key === '[' || key === ']') {
        const rows = model.rows.nodes;
        if (!rows.length)
            return;
        const i = rows.findIndex(n => board.selected.has(n.id));
        board.pick(rows[(i + (key === ']' ? 1 : -1) + rows.length) % rows.length].id);
        board.fit(board.selected);
    } else
        return;
    ev.preventDefault();
});
document.addEventListener('keyup', ev => {
    if (ev.key === ' ')
        space = false;
});
window.addEventListener('blur', () => {
    space = false;
    contacts.clear();
    pinch = null;
    abandon();
});
