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
function loopRoute(n, sourceSide = 'right', targetSide = 'top') {
    const sides = ['top', 'right', 'bottom', 'left'];
    const normals = [{x: 0, y: -1}, {x: 1, y: 0}, {x: 0, y: 1}, {x: -1, y: 0}];
    let i = sides.indexOf(sourceSide);
    if (i < 0)
        i = 1;
    let j = sides.indexOf(targetSide);
    if (j < 0)
        j = 0;
    const a = anchor(n, n, sides[i]), b = anchor(n, n, sides[j]);
    const pad = 28;
    const outside = (p, v) => ({x: p.x + pad * v.x, y: p.y + pad * v.y});
    const out = outside(a, normals[i]), enter = outside(b, normals[j]);
    if (i === j) {
        const axis = normals[i].x ? 'y' : 'x';
        const delta = Math.min(8, (axis === 'x' ? n.width : n.height) / 4);
        a[axis] -= delta;
        out[axis] -= delta;
        b[axis] += delta;
        enter[axis] += delta;
        return [a, out, enter, b];
    }
    const left = n.x - pad, right = n.x + n.width + pad;
    const top = n.y - pad, bottom = n.y + n.height + pad;
    const corners = [{x: right, y: top}, {x: right, y: bottom}, {x: left, y: bottom}, {x: left, y: top}];
    const route = [a, out];
    const step = (j - i + 4) % 4 === 3 ? -1 : 1;
    while (i !== j) {
        route.push(corners[step === 1 ? i : (i + 3) % 4]);
        i = (i + step + 4) % 4;
    }
    return [...route, enter, b];
}
// A line's label sits on a plain box at the middle of its route.
const LABEL_FONT = '13px system-ui';
const labelMeasure = document.createElement('canvas').getContext('2d');
function edgeLabelBox(e, ends) {
    if (!e.label)
        return null;
    const mid = Math.floor(ends.length / 2);
    const x = (ends[mid - 1].x + ends[mid].x) / 2, y = (ends[mid - 1].y + ends[mid].y) / 2;
    const text = e.label.slice(0, 140);
    labelMeasure.font = LABEL_FONT;
    const width = labelMeasure.measureText(text).width + 6;
    return {x: x - width / 2, y: y - 10, width, height: 18, text};
}
function includesPoint(n, p, margin = 0) {
    return p.x >= n.x - margin && p.x <= n.x + n.width + margin && p.y >= n.y - margin &&
        p.y <= n.y + n.height + margin;
}
// Cards are rounded, lifted a little off the board by a soft shadow, and
// opaque, so the dotted grid never shows through them.
const CARD_RADIUS = 10;
// Text cards can take the shapes of Obsidian's Advanced Canvas, saved as
// styleAttributes.shape so both editors draw the same board. Other canvas
// readers draw them as rectangles.
const CARD_SHAPES = [['', 'Rounded rectangle'], ['pill', 'Pill'], ['diamond', 'Diamond'],
                     ['parallelogram', 'Parallelogram'], ['circle', 'Circle'],
                     ['predefined-process', 'Predefined process'], ['document', 'Document'], ['database', 'Database']];
function shapeOf(n) {
    const shape = n.type === 'text' && n.styleAttributes?.shape;
    return shape && CARD_SHAPES.some(([key]) => key === shape) ? shape : '';
}
function shapeSizes(w, h) {
    return {skew: Math.min(w * .2, h * .6), bar: Math.min(12, w * .1), wave: Math.min(h * .08, 10),
            lip: Math.min(h * .12, 14)};
}
function rounded(c, x, y, w, h, r) {
    if (c.roundRect)
        c.roundRect(x, y, w, h, Math.max(0, r));
    else
        c.rect(x, y, w, h);
}
function cardShape(c, n, inset = 0) {
    const x = n.x + inset, y = n.y + inset, w = Math.max(1, n.width - 2 * inset), h = Math.max(1, n.height - 2 * inset);
    const {skew, wave, lip} = shapeSizes(w, h);
    c.beginPath();
    switch (shapeOf(n)) {
    case 'pill':
        rounded(c, x, y, w, h, Math.min(w, h) / 2);
        break;
    case 'diamond':
        c.moveTo(x + w / 2, y);
        c.lineTo(x + w, y + h / 2);
        c.lineTo(x + w / 2, y + h);
        c.lineTo(x, y + h / 2);
        c.closePath();
        break;
    case 'parallelogram':
        c.moveTo(x + skew, y);
        c.lineTo(x + w, y);
        c.lineTo(x + w - skew, y + h);
        c.lineTo(x, y + h);
        c.closePath();
        break;
    case 'circle':
        c.ellipse(x + w / 2, y + h / 2, w / 2, h / 2, 0, 0, Math.PI * 2);
        break;
    case 'document':
        c.moveTo(x, y);
        c.lineTo(x + w, y);
        c.lineTo(x + w, y + h - wave);
        c.bezierCurveTo(x + w * .75, y + h - wave * 3, x + w * .25, y + h + wave, x, y + h - wave);
        c.closePath();
        break;
    case 'database':
        c.ellipse(x + w / 2, y + lip, w / 2, lip, 0, Math.PI, 0);
        c.lineTo(x + w, y + h - lip);
        c.ellipse(x + w / 2, y + h - lip, w / 2, lip, 0, 0, Math.PI);
        c.closePath();
        break;
    case 'predefined-process':
        c.rect(x, y, w, h);
        break;
    default:
        rounded(c, x, y, w, h, Math.min(CARD_RADIUS, n.width / 2, n.height / 2) - inset);
    }
}
// Room a shape takes from a text card's text, so the words stay inside it.
function shapePadding(n) {
    const w = n.width, h = n.height, {skew, bar, wave, lip} = shapeSizes(w, h), round = Math.min(w, h) * .25;
    const pad = (l, t, r = l, b = t) => ({l, t, r, b});
    switch (shapeOf(n)) {
    case 'pill': return pad(round, 0);
    case 'diamond': return pad(w * .22, h * .22);
    case 'circle': return pad(w * .15, h * .15);
    case 'parallelogram': return pad(skew, 0);
    case 'predefined-process': return pad(bar, 0);
    case 'document': return pad(0, 0, 0, wave * 2);
    case 'database': return pad(0, lip * 2, 0, lip);
    }
    return pad(0, 0);
}
function fillCard(c, n, fill, z, lifted = true) {
    c.save();
    if (lifted && z > .3 && !board.mobile && !board.busyPaint) {
        c.shadowColor = board.dark ? 'rgba(0,0,0,.45)' : 'rgba(20,30,50,.14)';
        c.shadowBlur = 10;
        c.shadowOffsetY = 2;
    }
    c.fillStyle = fill;
    cardShape(c, n);
    c.fill();
    c.restore();
}
function outlineCard(c, n, color, width) {
    c.strokeStyle = color;
    c.lineWidth = width;
    cardShape(c, n);
    c.stroke();
    // The inner bars of a predefined process, and the near rim of a database.
    const shape = shapeOf(n), {bar, lip} = shapeSizes(n.width, n.height);
    if (shape === 'predefined-process') {
        c.beginPath();
        c.moveTo(n.x + bar, n.y);
        c.lineTo(n.x + bar, n.y + n.height);
        c.moveTo(n.x + n.width - bar, n.y);
        c.lineTo(n.x + n.width - bar, n.y + n.height);
        c.stroke();
    } else if (shape === 'database') {
        c.beginPath();
        c.ellipse(n.x + n.width / 2, n.y + lip, n.width / 2, lip, 0, 0, Math.PI);
        c.stroke();
    }
}
// The resize grip shows on the card under the mouse, or on the selected card
// with touch and pens (where dragging any other card moves it). It fades in
// and out quickly; still boards (e-ink, reduced motion) switch it at once.
const GRIP_FADE_IN = 110, GRIP_FADE_OUT = 170;  // ms
const gripFades = new Map();                    // card id -> {from, to, start}
let gripsFading = false, gripsHidden = false;
function gripWanted(id, active) {
    return board.touchInput ? active : board.gripHover === id;
}
function fadeValue(fade, now) {
    if (fade.from === fade.to)
        return fade.to;
    const t = (now - fade.start) / (fade.to ? GRIP_FADE_IN : GRIP_FADE_OUT);
    return t >= 1 ? fade.to : fade.from + (fade.to - fade.from) * t * (2 - t);
}
function gripAlpha(id, active) {
    const target = gripWanted(id, active) ? 1 : 0, now = performance.now();
    let fade = gripFades.get(id);
    if (!fade && !target)
        return 0;
    if (!fade || fade.to !== target) {
        fade = {from: fade ? fadeValue(fade, now) : 0, to: target, start: now};
        gripFades.set(id, fade);
    }
    const value = board.still ? target : fadeValue(fade, now);
    if (value !== target)
        gripsFading = true;
    else if (target)
        fade.from = target;
    else
        gripFades.delete(id);
    return value;
}
// Diagonal grip in the lower-right corner of a card that can be resized.
function paintGrip(c, n, p, z, active) {
    // Saved thumbnails never show grips.
    const alpha = gripsHidden ? 0 : gripAlpha(n.id, active);
    if (!alpha)
        return;
    const s = 4 / z, x = n.x + n.width - 5 / z, y = n.y + n.height - 5 / z;
    c.save();
    c.strokeStyle = active ? p.selection : (p.muted || p.line);
    c.globalAlpha = (active ? 1 : .7) * alpha;
    c.lineWidth = 1.4 / z;
    c.lineCap = 'round';
    c.beginPath();
    for (let i = 1; i <= 2; i++) {
        c.moveTo(x - i * s, y);
        c.lineTo(x, y - i * s);
    }
    c.stroke();
    c.restore();
}
function ellipsize(c, text, width) {
    text = String(text);
    if (c.measureText(text).width <= width)
        return text;
    while (text.length > 1 && c.measureText(text + '…').width > width)
        text = text.slice(0, -1);
    return text + '…';
}
function lineDistance(p, a, b) {
    const dx = b.x - a.x, dy = b.y - a.y, len = dx * dx + dy * dy;
    const t = len ? Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / len)) : 0;
    return Math.hypot(p.x - a.x - t * dx, p.y - a.y - t * dy);
}
// Wrapped lines are worked out once per text, width and size, then reused on
// every frame: measuring words is the costliest part of painting cards, which
// matters most on phones while panning.
const textLayouts = new Map();
function layoutText(ctx, text, w, size, markdown, limit) {
    const key = size + '|' + Math.round(w) + '|' + (markdown ? 1 : 0) + '|' + limit + '|' + text;
    let layout = textLayouts.get(key);
    if (layout) {
        textLayouts.delete(key);  // keep recently used layouts at the end
        textLayouts.set(key, layout);
        return layout;
    }
    const lines = [];
    let complete = true;
    outer:
    for (const raw of String(text).slice(0, limit > 60 ? 24000 : 1600).split(/\r?\n/)) {
        const heading = markdown && /^ {0,3}#{1,6}\s+/.exec(raw);
        const font = (heading ? '600 ' : '') + size + 'px system-ui';
        ctx.font = font;
        const paragraph = heading ? raw.slice(heading[0].length) :
            markdown ? raw.replace(/^(\s*)[-*+]\s+/, '$1• ') : raw;
        let buffer = '';
        const push = value => {
            lines.push([value, font]);
            return lines.length < limit;
        };
        for (const word of paragraph.split(/\s+/)) {
            if (buffer && ctx.measureText(buffer + ' ' + word).width > w) {
                if (!push(buffer)) {
                    complete = false;
                    break outer;
                }
                buffer = '';
            }
            if (ctx.measureText(word).width <= w) {
                buffer += (buffer ? ' ' : '') + word;
                continue;
            }
            // File paths and URLs can fill a card without a space to wrap at.
            for (const glyph of word) {
                if (buffer && ctx.measureText(buffer + glyph).width > w) {
                    if (!push(buffer)) {
                        complete = false;
                        break outer;
                    }
                    buffer = '';
                }
                buffer += glyph;
            }
        }
        if (!push(buffer)) {
            complete = false;
            break;
        }
    }
    layout = {lines, complete};
    textLayouts.set(key, layout);
    if (textLayouts.size > 600)
        textLayouts.delete(textLayouts.keys().next().value);
    return layout;
}
// Returns true when the whole text fit; ``skip`` scrolls past that many lines.
function drawText(ctx, text, x, y, w, h, size, markdown, skip = 0) {
    if (h < size || w < 8)
        return true;
    const step = size * 1.32, rows = Math.max(1, Math.floor(h / step));
    // Lay out in steps of 40 lines so scrolling does not re-wrap every line.
    const limit = Math.ceil((skip + rows + 1) / 40) * 40;
    const {lines, complete} = layoutText(ctx, text, w, size, markdown, limit);
    let font = '';
    const shown = lines.slice(skip, skip + rows);
    shown.forEach(([value, lineFont], i) => {
        if (lineFont !== font)
            ctx.font = font = lineFont;
        ctx.fillText(value, x, y + i * step);
    });
    return complete && skip + rows >= lines.length;
}
function lineDash(style, z) {
    return style === 'dashed' ? [9 / z, 6 / z] : style === 'dotted' ? [.1 / z, 5 / z] : [];
}
// Side dots for connecting, and the line being dragged from one.
function paintLinks(c, p, z) {
    if (!board.model?.writable || ink.active)
        return;
    const link = board.link, cards = dotCards();
    if (link) {
        const target = link.target && board.model.nodes.get(link.target.id);
        if (target && !cards.some(n => n.id === target.id))
            cards.push(board.geometry(target));
    }
    for (const n of cards)
        for (const side of SIDES) {
            const s = sidePoint(n, side);
            const lit = link?.target?.id === n.id && link.target.side === side;
            c.beginPath();
            c.arc(s.x, s.y, (lit ? 6.5 : 5) / z, 0, Math.PI * 2);
            c.fillStyle = lit ? p.selection : p.surface;
            c.fill();
            c.lineWidth = 1.6 / z;
            c.strokeStyle = p.selection;
            c.stroke();
        }
    if (link) {
        const from = board.model.nodes.get(link.from);
        if (!from)
            return;
        const start = sidePoint(board.geometry(from), link.side);
        const end = link.target?.side ? sidePoint(board.geometry(board.model.nodes.get(link.target.id)), link.target.side) :
            link.to;
        c.strokeStyle = p.selection;
        c.lineWidth = 2 / z;
        c.setLineDash([6 / z, 4 / z]);
        c.beginPath();
        c.moveTo(start.x, start.y);
        c.lineTo(end.x, end.y);
        c.stroke();
        c.setLineDash([]);
        arrow(c, start, end, 9 / z, p.selection);
    }
}
// "3 / 12" in the lower corner of a paged card.
function pageBadge(c, n, preview, p, z) {
    const label = (preview.page + 1) + ' / ' + preview.pages;
    c.font = '600 12px system-ui';
    const w = c.measureText(label).width + 12, x = n.x + n.width - w - 22, y = n.y + n.height - 26;
    c.globalAlpha = .85;
    c.fillStyle = p.surface;
    c.beginPath();
    c.roundRect ? c.roundRect(x, y, w, 18, 9) : c.rect(x, y, w, 18);
    c.fill();
    c.globalAlpha = 1;
    c.fillStyle = p.ink;
    c.fillText(label, x + 6, y + 13);
}
// A card waiting for its picture (a file, a page turn or a group background)
// shows a placeholder in the board's own ink, so it suits light and dark boards.
const PREVIEW_LOADING = Object.freeze({loading: true});  // asked for, on its way
const PREVIEW_QUEUED = Object.freeze({queued: true});    // waits its turn to be asked for
const LOADING_FRAME = 40;                                // ms between placeholder frames
const REDUCED_MOTION = matchMedia('(prefers-reduced-motion: reduce)');
REDUCED_MOTION.addEventListener?.('change', () => {
    board.still = board.stillHost || REDUCED_MOTION.matches;
    document.documentElement.classList.toggle('still', board.still);
    board.draw();
});
function paintLoading(c, n, p, z, top, moving, dark) {
    const x = n.x, y = n.y + top, w = n.width, h = Math.max(1, n.height - top);
    const t = moving ? performance.now() / 1000 : 0;
    c.save();
    // A soft veil that breathes while the picture is on its way.
    c.globalAlpha = (dark ? .08 : .05) * (moving ? 1 + .5 * Math.sin(t * 3.2) : 1);
    c.fillStyle = p.ink;
    c.fillRect(x, y, w, h);
    c.restore();
    // A turning arc over a faint ring, about the same size on screen at any zoom.
    const r = Math.min(13 / z, w / 6, h / 6);
    if (r * z < 4)
        return;
    const cx = x + w / 2, cy = y + h / 2;
    c.save();
    c.lineWidth = r * .26;
    c.lineCap = 'round';
    c.strokeStyle = p.line || p.ink;
    c.globalAlpha = .6;
    c.beginPath();
    c.arc(cx, cy, r, 0, Math.PI * 2);
    c.stroke();
    c.globalAlpha = 1;
    const start = moving ? t * Math.PI * 2.4 : -Math.PI / 2;
    c.strokeStyle = p.accent || p.selection || p.ink;
    c.beginPath();
    c.arc(cx, cy, r, start, start + Math.PI * (moving ? .7 + .35 * Math.sin(t * 2.1) : .7));
    c.stroke();
    c.restore();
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
    // A detached surface (a saved thumbnail) keeps its own pixel size.
    const detached = !surface.isConnected;
    const c = surface.getContext('2d'), w = detached ? surface.width : surface.clientWidth,
          h = detached ? surface.height : surface.clientHeight;
    // Phones paint at most 2× (3× screens quadruple the work for little gain).
    const ratio = detached ? 1 : Math.min(window.devicePixelRatio || 1, board.mobile ? 2 : 3);
    if (!detached && (surface.width !== Math.round(w * ratio) || surface.height !== Math.round(h * ratio))) {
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
    // With many cards in view, skip their shadows to keep panning smooth.
    let inView = 0;
    for (const n of model.rows.nodes)
        if (n.type !== 'drawing' && visible(n) && ++inView > 80)
            break;
    board.busyPaint = inView > 80;
    board.loadingInView = false;
    gripsHidden = detached;
    if (!detached)
        gripsFading = false;
    const drawCard = n => {
        if (!visible(n))
            return;
        if (n.type === 'drawing') {
            paintDrawing(c, n, selected.has(n.id), p, z);
            return;
        }
        if (isRichCard(n)) {
            paintRichCard(c, n, selected.has(n.id), p, z);
            return;
        }
        const group = n.type === 'group', active = selected.has(n.id);
        const border = itemColor(n.color, group ? p.accent : p.line);
        if (isBoardCard(n)) {
            // A second card behind this one reads as "a board you can open".
            const behind = {x: n.x + 5, y: n.y + 5, width: n.width, height: n.height};
            fillCard(c, behind, p.surface, z);
            outlineCard(c, behind, border, 1.1 / z);
        }
        if (group) {
            // Solid, then tinted with the group's color.
            fillCard(c, n, p.paper, z, false);
            c.save();
            c.globalAlpha = .12;
            c.fillStyle = border;
            cardShape(c, n);
            c.fill();
            c.restore();
        } else
            fillCard(c, n, p.surface, z);
        outlineCard(c, n, active ? p.selection : border, (active ? 2.6 : 1) / z);
        const previewable = n.type === 'file' || (group && n.background);
        let preview;
        if (previewable && detailed)
            preview = board.preview(n);
        c.save();
        cardShape(c, n, 1);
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
        // Saved thumbnails leave waiting cards plain.
        if (!detached && (preview?.loading || preview?.queued)) {
            const moving = !!preview.loading && !board.still;
            paintLoading(c, n, p, z, group ? 0 : 31, moving, board.dark);
            board.loadingInView ||= moving;
        }
        if (detailed || active) {
            const title = group   ? (n.label || 'Group') :
                isBoardCard(n)    ? boardTitle(n, preview) :
                n.type === 'file' ? (isEmbeddedNote(n) ? '' : fileTitle(n)) :
                n.type === 'text' ? '' :
                n.type === 'link' ? 'Web link' :
                                    n.type;
            if (title) {
                // Files carry their name in a header band; groups a plain label.
                if (!group) {
                    c.save();
                    c.globalAlpha = board.dark ? .35 : .6;
                    c.fillStyle = p.paper;
                    c.fillRect(n.x, n.y, n.width, 30);
                    c.globalAlpha = 1;
                    c.fillStyle = border;
                    c.fillRect(n.x, n.y + 30, n.width, 1 / z);
                    c.restore();
                }
                c.font = '600 14px system-ui';
                c.fillStyle = p.ink;
                c.fillText(ellipsize(c, title, n.width - 20), n.x + 10, n.y + 20);
            }
            c.fillStyle = p.ink;
            const body = n.type === 'text' ? n.text : n.type === 'link' ? n.url : preview?.text || '';
            if (preview?.kanban)
                paintKanban(c, n, preview.kanban, p, n.y + 32);
            else if (body) {
                const pad = shapePadding(n);
                // A selected text or note card scrolls with the wheel (board.scrolls).
                board.textEnds.set(n.id, drawText(
                    c, body, n.x + 10 + pad.l, n.y + (title ? 50 : 23) + pad.t, n.width - 20 - pad.l - pad.r,
                    n.height - (title ? 42 : 12) - pad.t - pad.b, 15, n.type === 'text' || /\.(?:md|markdown)$/i.test(n.file || ''),
                    board.scrolls.get(n.id) || 0));
            }
            // The page number stays while another page loads.
            if (isPaged(n) && board.pageCounts.get(n.file) > 1)
                pageBadge(c, n, {page: cardPage(n), pages: board.pageCounts.get(n.file)}, p, z);
        }
        c.restore();
        if (model.writable && (detailed || active))
            paintGrip(c, n, p, z, active);
    };
    // Groups and cards retain their source order. Lines overlay the scene to remain navigable inside
    // groups.
    // Columns sit behind everything so the cards stacked in them stay visible.
    for (const original of model.rows.nodes)
        if (original.type === 'column')
            drawCard(board.geometry(original));
    for (const original of model.rows.nodes)
        if (original.type !== 'column')
            drawCard(board.geometry(original));
    for (const e of model.rows.edges) {
        const ends = board.ends(e);
        if (!ends)
            continue;
        const a = ends[0], b = ends.at(-1);
        if (ends.length === 2 && (Math.max(a.x, b.x) < left || Math.min(a.x, b.x) > right || Math.max(a.y, b.y) < top ||
            Math.min(a.y, b.y) > bottom))
            continue;
        const active = board.edge === e.id, color = active ? p.selection : itemColor(e.color, p.muted);
        c.strokeStyle = color;
        c.lineWidth = (active ? 3 : 1.6) / z;
        c.setLineDash(lineDash(e.style, z));
        c.lineCap = e.style === 'dotted' ? 'round' : 'butt';
        c.beginPath();
        c.moveTo(a.x, a.y);
        for (let i = 1; i < ends.length; i++)
            c.lineTo(ends[i].x, ends[i].y);
        c.stroke();
        c.setLineDash([]);
        c.lineCap = 'butt';
        if (e.fromEnd === 'arrow')
            arrow(c, ends[1], a, 9 / z, color);
        if (e.toEnd !== 'none')
            arrow(c, ends.at(-2), b, 9 / z, color);
        const box = (detailed || active) && edgeLabelBox(e, ends);
        if (box) {
            c.font = LABEL_FONT;
            c.fillStyle = p.surface;
            c.fillRect(box.x, box.y, box.width, box.height);
            c.fillStyle = p.ink;
            c.textAlign = 'center';
            c.fillText(box.text, box.x + box.width / 2, box.y + 14);
            c.textAlign = 'left';
        }
    }
    paintInkDraft(c);
    paintLinks(c, p, z);
    if (board.marquee) {
        const {a, b} = board.marquee;
        c.strokeStyle = p.selection;
        c.lineWidth = 1.4 / z;
        c.setLineDash([4 / z, 3 / z]);
        c.strokeRect(a.x, a.y, b.x - a.x, b.y - a.y);
        c.setLineDash([]);
    }
}
