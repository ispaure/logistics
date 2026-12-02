'use strict';
const contacts = new Map();
let pinch = null, drag = null, space = false, holdTimer = 0, lastTap = null;
function hit(p) {
    const world = board.world(p), tolerance = 7 / board.camera.z;
    const nodes = board.model.rows.nodes;
    let group = null;
    for (let i = nodes.length - 1; i >= 0; i--) {
        const n = board.geometry(nodes[i]);
        if (!includesPoint(n, world, tolerance))
            continue;
        const handle = board.selected.has(n.id) &&
            Math.hypot(world.x - n.x - n.width, world.y - n.y - n.height) < 18 / board.camera.z;
        if (handle && board.model.writable)
            return {id: n.id, resize: true};
        if (n.type !== 'group')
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
    board.pending.clear();
    board.marquee = null;
    board.draw();
}
canvas.addEventListener('pointerdown', ev => {
    if (!board.model || (ev.pointerType === 'mouse' && ![0, 1].includes(ev.button)))
        return;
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
        if (target.resize)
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
function activate(target, p) {
    if (target.edge)
        return board.model.writable && board.edit();
    const n = board.model.nodes.get(target.id);
    if (n && ['link', 'file'].includes(n.type))
        board.open(n);
    else if (n && board.model.writable)
        board.edit();
    else if (!n && board.model.writable)
        add(board.world(p));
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
    if (ev.type === 'pointerup' && d && !dialog.open) {
        if (d.moved && d.mode === 'marquee') {
            const {a, b} = board.marquee;
            for (const n of board.model.rows.nodes) {
                if (n.x >= Math.min(a.x, b.x) && n.y >= Math.min(a.y, b.y) &&
                    n.x + n.width <= Math.max(a.x, b.x) && n.y + n.height <= Math.max(a.y, b.y))
                    board.selected.add(n.id);
            }
            board.edge = null;
            board.controls();
        } else if (d.moved && board.pending.size)
            board.editRows([...board.pending]);
        else if (!d.moved && !d.held && ev.button === 0 && !space) {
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
    if (ev.ctrlKey || ev.metaKey || space)
        board.zoom(board.camera.z * Math.exp(-ev.deltaY * mult * .007), point(ev));
    else {
        board.camera.x -= (ev.shiftKey ? ev.deltaY : ev.deltaX) * mult;
        board.camera.y -= (ev.shiftKey ? 0 : ev.deltaY) * mult;
        board.draw();
    }
}, {passive: false});
document.addEventListener('keydown', ev => {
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
    else if (mod && !key.startsWith('arrow'))
        return;
    else if (key === ' ') {
        space = true;
    } else if (key === 'escape') {
        board.connection = null;
        board.tell('');
        board.pick(null);
    } else if (key === '+' || key === '=')
        board.zoom(board.camera.z * 1.3);
    else if (key === '-')
        board.zoom(board.camera.z / 1.3);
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
