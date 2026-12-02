'use strict';
const presets = ['#cc5754', '#bc722d', '#b19a2b', '#478e58', '#338c97', '#8360b5'];
function itemColor(value, fallback) {
    return /^[1-6]$/.test(value)     ? presets[Number(value) - 1] :
        /^#[a-f\d]{6}$/i.test(value) ? value :
                                       fallback;
}
function bounds(nodes) {
    let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity;
    for (const n of nodes) {
        left = Math.min(left, n.x);
        top = Math.min(top, n.y);
        right = Math.max(right, n.x + n.width);
        bottom = Math.max(bottom, n.y + n.height);
    }
    return Number.isFinite(left) ? {left, top, width: right - left, height: bottom - top} : null;
}
function anchor(n, other, side) {
    const x = n.x + n.width / 2, y = n.y + n.height / 2;
    if (!side) {
        const dx = other.x + other.width / 2 - x, dy = other.y + other.height / 2 - y;
        side = Math.abs(dx) / Math.max(n.width, 1) >= Math.abs(dy) / Math.max(n.height, 1) ?
            (dx >= 0 ? 'right' : 'left') :
            (dy >= 0 ? 'bottom' : 'top');
    }
    return {
        x: side === 'left'   ? n.x :
            side === 'right' ? n.x + n.width :
                               x,
        y: side === 'top'     ? n.y :
            side === 'bottom' ? n.y + n.height :
                                y
    };
}
function includesPoint(n, p, margin = 0) {
    return p.x >= n.x - margin && p.x <= n.x + n.width + margin && p.y >= n.y - margin &&
        p.y <= n.y + n.height + margin;
}
function lineDistance(p, a, b) {
    const dx = b.x - a.x, dy = b.y - a.y, len = dx * dx + dy * dy;
    const t = len ? Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / len)) : 0;
    return Math.hypot(p.x - a.x - t * dx, p.y - a.y - t * dy);
}
function drawText(ctx, text, x, y, w, h, size) {
    if (h < size || w < 8)
        return;
    const step = size * 1.32;
    let line = 0;
    ctx.font = size + 'px system-ui';
    for (const paragraph of String(text).slice(0, 1600).split(/\r?\n/)) {
        let buffer = '';
        for (const word of paragraph.split(/\s+/)) {
            const next = buffer ? buffer + ' ' + word : word;
            if (buffer && ctx.measureText(next).width > w) {
                ctx.fillText(buffer, x, y + line++ * step);
                if ((line + 1) * step > h)
                    return;
                buffer = word;
            } else
                buffer = next;
        }
        ctx.fillText(buffer, x, y + line++ * step);
        if ((line + 1) * step > h)
            return;
    }
}
function arrow(ctx, start, end, size, color) {
    const ang = Math.atan2(end.y - start.y, end.x - start.x);
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.moveTo(end.x, end.y);
    ctx.lineTo(end.x - size * Math.cos(ang - .45), end.y - size * Math.sin(ang - .45));
    ctx.lineTo(end.x - size * Math.cos(ang + .45), end.y - size * Math.sin(ang + .45));
    ctx.closePath();
    ctx.fill();
}
function paint(board) {
    const {surface, model, camera, selected, palette: p} = board;
    const c = surface.getContext('2d'), w = surface.clientWidth, h = surface.clientHeight;
    const ratio = Math.min(window.devicePixelRatio || 1, 3);
    if (surface.width !== Math.round(w * ratio) || surface.height !== Math.round(h * ratio)) {
        surface.width = Math.round(w * ratio);
        surface.height = Math.round(h * ratio);
    }
    c.setTransform(ratio, 0, 0, ratio, 0, 0);
    c.fillStyle = p.paper;
    c.fillRect(0, 0, w, h);
    if (!model || !w || !h)
        return;
    const z = camera.z;
    let gap = 32 * z;
    while (gap < 18)
        gap *= 2;
    while (gap > 72)
        gap /= 2;
    c.fillStyle = p.grid;
    for (let x = camera.x % gap; x < w; x += gap)
        for (let y = camera.y % gap; y < h; y += gap)
            c.fillRect(x, y, 1.5, 1.5);
    const left = -camera.x / z, top = -camera.y / z, right = left + w / z, bottom = top + h / z;
    c.translate(camera.x, camera.y);
    c.scale(z, z);
    const visible = n => n.x + n.width >= left && n.y + n.height >= top && n.x <= right && n.y <= bottom;
    const detailed = z > .24;
    const drawCard = n => {
        if (!visible(n))
            return;
        const group = n.type === 'group', active = selected.has(n.id);
        const border = itemColor(n.color, group ? p.accent : p.line);
        c.fillStyle = group ? border : p.surface;
        c.globalAlpha = group ? .12 : 1;
        c.fillRect(n.x, n.y, n.width, n.height);
        c.globalAlpha = 1;
        c.strokeStyle = active ? p.selection : border;
        c.lineWidth = (active ? 2.6 : 1.3) / z;
        c.strokeRect(n.x, n.y, n.width, n.height);
        const previewable = n.type === 'file' || (group && n.background);
        let preview;
        if (previewable && detailed)
            preview = board.preview(n);
        c.save();
        c.beginPath();
        c.rect(n.x + 1, n.y + 1, Math.max(1, n.width - 2), Math.max(1, n.height - 2));
        c.clip();
        if (preview?.bitmap) {
            const img = preview.bitmap;
            if (group && n.backgroundStyle === 'repeat') {
                c.save();
                c.translate(n.x, n.y);
                c.fillStyle = c.createPattern(img, 'repeat');
                c.fillRect(0, 0, n.width, n.height);
                c.restore();
            } else {
                const contentH = Math.max(1, n.height - (group ? 0 : 32));
                const factor = (group && n.backgroundStyle !== 'ratio' ? Math.max : Math.min)(
                    n.width / img.width, contentH / img.height);
                const iw = img.width * factor, ih = img.height * factor;
                c.drawImage(
                    img, n.x + (n.width - iw) / 2, n.y + (group ? 0 : 32) + (contentH - ih) / 2, iw, ih);
            }
        }
        if (detailed || active) {
            const title = group   ? (n.label || 'Group') :
                n.type === 'file' ? (n.file.split('/').pop() || 'File') :
                n.type === 'text' ? '' :
                n.type === 'link' ? 'Web link' :
                                    n.type;
            if (title) {
                c.font = '600 15px system-ui';
                c.fillStyle = p.ink;
                c.fillText(title, n.x + 10, n.y + 20);
            }
            c.fillStyle = p.ink;
            const body = n.type === 'text' ? n.text : n.type === 'link' ? n.url : preview?.text || '';
            if (body)
                drawText(
                    c, body, n.x + 10, n.y + (title ? 42 : 23), n.width - 20,
                    n.height - (title ? 33 : 12), 15);
        }
        c.restore();
        if (active && model.writable) {
            const size = 12 / z;
            c.fillStyle = p.selection;
            c.fillRect(n.x + n.width - size, n.y + n.height - size, size, size);
        }
    };
    // Groups and cards retain their source order. Lines overlay the scene to remain navigable inside
    // groups.
    for (const original of model.rows.nodes)
        drawCard(board.geometry(original));
    for (const e of model.rows.edges) {
        const ends = board.ends(e);
        if (!ends)
            continue;
        const [a, b] = ends;
        if (Math.max(a.x, b.x) < left || Math.min(a.x, b.x) > right || Math.max(a.y, b.y) < top ||
            Math.min(a.y, b.y) > bottom)
            continue;
        const active = board.edge === e.id, color = active ? p.selection : itemColor(e.color, p.muted);
        c.strokeStyle = color;
        c.lineWidth = (active ? 3 : 1.4) / z;
        c.beginPath();
        c.moveTo(a.x, a.y);
        c.lineTo(b.x, b.y);
        c.stroke();
        if (e.fromEnd === 'arrow')
            arrow(c, b, a, 9 / z, color);
        if (e.toEnd !== 'none')
            arrow(c, a, b, 9 / z, color);
        if (e.label && (detailed || active)) {
            c.font = '13px system-ui';
            const x = (a.x + b.x) / 2, y = (a.y + b.y) / 2;
            const label = e.label.slice(0, 140), width = c.measureText(label).width;
            c.fillStyle = p.surface;
            c.fillRect(x - width / 2 - 3, y - 10, width + 6, 18);
            c.fillStyle = p.ink;
            c.textAlign = 'center';
            c.fillText(label, x, y + 4);
            c.textAlign = 'left';
        }
    }
    if (board.marquee) {
        const {a, b} = board.marquee;
        c.strokeStyle = p.selection;
        c.lineWidth = 1.4 / z;
        c.setLineDash([4 / z, 3 / z]);
        c.strokeRect(a.x, a.y, b.x - a.x, b.y - a.y);
        c.setLineDash([]);
    }
}
