'use strict';
// Card actions: one list per selection, shown three ways.
//   - a small toolbar floating just above the selected card (#cardbar);
//   - the right-click menu (desktop hosts ask board.contextAt and run
//     board.runAction with the chosen id);
//   - double-click / Enter runs the first action.
// Each action is {id, label, icon, run}. The first one is the card's main
// action: edit in place where the card can be edited here, otherwise open.
const ACTION_ICONS = {
    edit: '<path d="M4 16l1-4 8-8 3 3-8 8z"/><path d="M11.5 5.5l3 3"/>',
    open: '<path d="M11 3h6v6M17 3l-8 8"/><path d="M15 12v5H3V5h5"/>',
    play: '<path d="M6 4l10 6-10 6z"/>',
    reveal: '<path d="M2.5 5.5h5l1.5 2h8.5v8.5h-15z"/><path d="M10 10.5v3M8.5 12h3"/>',
    shape: '<rect x="2.5" y="3" width="8" height="8" rx="1.5"/><circle cx="13.5" cy="13" r="4"/>',
    'shape-': '<rect x="3" y="5" width="14" height="10" rx="2.5"/>',
    'shape-pill': '<rect x="2.5" y="6" width="15" height="8" rx="4"/>',
    'shape-diamond': '<path d="M10 3l7 7-7 7-7-7z"/>',
    'shape-parallelogram': '<path d="M6 5h11l-3 10H3z"/>',
    'shape-circle': '<circle cx="10" cy="10" r="6.5"/>',
    'shape-predefined-process': '<rect x="2.5" y="5" width="15" height="10"/><path d="M5.5 5v10M14.5 5v10"/>',
    'shape-document': '<path d="M3 4h14v10c-3-2-5 2-7 1s-4-2-7 0z"/>',
    'shape-database': '<ellipse cx="10" cy="5" rx="6" ry="2.2"/><path d="M4 5v10c0 1.2 2.7 2.2 6 2.2s6-1 6-2.2V5"/>',
    connect: '<circle cx="5" cy="10" r="2.2"/><circle cx="15" cy="10" r="2.2"/><path d="M7.2 10h5.6"/>',
    settings: '<path d="M4 6h12M4 14h12"/><circle cx="8" cy="6" r="1.8"/><circle cx="12.5" cy="14" r="1.8"/>',
    library: '<path d="M10 3v9M6.5 8.5L10 12l3.5-3.5"/><path d="M3.5 13v3.5h13V13"/>',
    remove: '<path d="M4.5 6h11M8 6V4h4v2M6 6l1 11h6l1-11"/>',
    fit: '<path d="M3 7V3h4M13 3h4v4M17 13v4h-4M7 17H3v-4"/>',
    from: '<path d="M16 10H5M9 6l-4 4 4 4"/>',
    to: '<path d="M4 10h11M11 6l4 4-4 4"/>',
    cancel: '<path d="M5 5l10 10M15 5L5 15"/>',
    more: '<circle cx="4.5" cy="10" r="1.3"/><circle cx="10" cy="10" r="1.3"/><circle cx="15.5" cy="10" r="1.3"/>',
};
const CARDBAR_BUTTONS = 4;
ACTION_ICONS.arrow = '<path d="M3.5 10h12M11.5 6l4 4-4 4"/>';
ACTION_ICONS.dash = '<path d="M3 10h3M8.5 10h3M14 10h3"/>';
ACTION_ICONS.previous = '<path d="M12.5 4.5L7 10l5.5 5.5"/>';
ACTION_ICONS.next = '<path d="M7.5 4.5L13 10l-5.5 5.5"/>';

// Notebooks and PDFs page through on the card; the host sends the page count.
function isPaged(n) {
    return n?.type === 'file' && /\.(?:rmdoc|pdf)$/i.test(n.file || '');
}
function pageEdge(pixels) {
    return pixels <= 360 ? 320 : pixels <= 900 ? 800 : pixels <= 1600 ? 1600 : 2400;
}
// The page a card shows: saved on the card ("page"), so the board reopens on
// it; a board that cannot be edited remembers it until it closes.
function cardPage(n) {
    const page = board.pages.has(n.id) ? board.pages.get(n.id) : Number.isInteger(n?.page) ? n.page : 0;
    const pages = board.pageCounts.get(n?.file) || 0;
    // A notebook that lost pages since shows its last one.
    return pages ? Math.min(page, pages - 1) : page;
}
function pageInfo(n) {
    return {page: cardPage(n), pages: board.pageCounts.get(n.file) || 0};
}
function turnPage(n, step) {
    const {page, pages} = pageInfo(n);
    const next = Math.max(0, Math.min(page + step, (pages || 1) - 1));
    if (next === page)
        return;
    if (board.model.writable) {
        const {page: _, ...card} = n;
        board.editRows([[n.id, next ? {...card, page: next} : card]], [], {page: true});
    } else {
        board.pages.set(n.id, next);
    }
    board.draw();
    board.controls();
}
// Scroll a selected text or note card by whole lines; true when it scrolled.
function scrollCard(id, lines) {
    const n = board.model?.nodes.get(id);
    if (!n || !(n.type === 'text' || (n.type === 'file' && /\.(?:md|markdown)$/i.test(n.file || ''))))
        return false;
    const current = board.scrolls.get(id) || 0;
    if (lines > 0 && board.textEnds.get(id) !== false)
        return current > 0;  // already showing the end: keep the wheel on the card
    board.scrolls.set(id, Math.max(0, current + lines));
    board.draw();
    return true;
}

function action(id, label, icon, run) {
    return {id, label, icon, run};
}
// Cards whose content is edited directly on the board.
function editsInPlace(n) {
    if (!n || !board.model.writable)
        return false;
    if (['text', 'heading', 'todo', 'table'].includes(n.type))
        return true;
    if (isEmbeddedNote(n))
        return true;
    // Notes from the library: plain Markdown, and Kanban boards, which edit as boards.
    return n.type === 'file' && !isEmbedded(n) && /\.(?:md|markdown)$/i.test(n.file || '');
}
function cardActions() {
    const writable = board.model?.writable, list = [];
    if (!board.model)
        return list;
    if (board.connection !== null)
        return [action('cancel', 'Cancel connection', 'cancel', () => {
            board.connection = null;
            board.tell('');
            board.controls();
        })];
    const edge = board.model.edges.get(board.edge);
    if (edge) {
        if (writable)
            list.push(action('lineEnds', 'Line ends', 'arrow', () => lineMenu('ends', edge)),
                      action('lineStyle', 'Line style', 'dash', () => lineMenu('style', edge)),
                      action('editLine', 'Edit line…', 'settings', () => board.edit()));
        list.push(action('from', 'Go to start', 'from', () => {
            board.pick(edge.fromNode);
            board.fit(board.selected);
        }), action('to', 'Go to end', 'to', () => {
            board.pick(edge.toNode);
            board.fit(board.selected);
        }));
        if (writable)
            list.push(action('remove', 'Remove line', 'remove', () => board.remove()));
        return list;
    }
    const ids = [...board.selected], n = ids.length === 1 ? board.model.nodes.get(ids[0]) : null;
    if (n) {
        if (editsInPlace(n))
            list.push(action('editHere', 'Edit', 'edit', () => editInPlace(n)));
        if (isVideo(n))
            list.push(action('play', 'Play', 'play', () => playVideo(n)));
        if (isPaged(n)) {
            const {page, pages} = pageInfo(n);
            if (pages > 1) {
                list.push(action('previous', 'Previous page', 'previous', () => turnPage(n, -1)),
                          action('next', 'Next page (' + (page + 1) + ' of ' + pages + ')', 'next', () => turnPage(n, 1)));
            }
        }
        if (isEmbeddedNotebook(n) && writable)
            list.push(action('editNotebook', 'Edit notebook', 'edit', () => board.send({op: 'editEmbedded', name: n.file})));
        if (n.type === 'link')
            list.push(action('open', 'Open link', 'open', () => board.open(n)));
        else if (n.type === 'file' && !isEmbedded(n))
            list.push(action('open', isVideo(n) ? 'Open in player' : 'Open', 'open', () => board.open(n)));
        if (n.type === 'file' && !isEmbedded(n) && board.reveals)
            list.push(action('reveal', 'Show in Files', 'reveal', () => board.send({op: 'reveal', name: n.file})));
        if (n.type === 'drawing' && writable && board.container)
            list.push(action('ink', 'Add ink', 'edit', () => board.edit()));
        // Lines start from the dots on a card's sides (or the C key), not from here.
        if (writable && n.type === 'text')
            list.push(action('shape', 'Shape', 'shape', () => shapeMenu(n)));
        if (writable && !isEmbeddedNote(n) && n.type !== 'drawing')
            list.push(action('settings', settingsLabel(n), 'settings', () => cardSettings(n)));
        if (writable && isEmbedded(n))
            list.push(action('library', 'Move to library…', 'library', () => promoteDialog(n)));
    }
    if (ids.length && writable)
        list.push(action('remove', ids.length > 1 ? 'Remove cards' : 'Remove', 'remove', () => board.remove()));
    if (ids.length)
        list.push(action('fit', 'Zoom to fit', 'fit', () => board.fit(board.selected)));
    return list;
}
// Quick choices for a selected line: which ends have arrows, and its dash.
const LINE_ENDS = [['Plain line', 'none', 'none'], ['Arrow at end', 'none', 'arrow'],
                   ['Arrow at start', 'arrow', 'none'], ['Arrows at both ends', 'arrow', 'arrow']];
const LINE_STYLES = [['Solid line', ''], ['Dashed line', 'dashed'], ['Dotted line', 'dotted']];
function setLine(edge, changes) {
    const row = {...edge, ...changes};
    for (const key of Object.keys(changes))
        if (!changes[key])
            delete row[key];
    board.editRows([], [[edge.id, row]]);
}
function lineMenu(kind, edge) {
    const anchor = cardbar.querySelector('[data-action="' + (kind === 'ends' ? 'lineEnds' : 'lineStyle') + '"]') ||
        cardbar.querySelector('button:last-child');
    const fromEnd = edge.fromEnd || 'none', toEnd = edge.toEnd || 'arrow';
    const items = kind === 'ends' ?
        LINE_ENDS.map(([label, from, to]) => ({
            label: (from === fromEnd && to === toEnd ? '✓ ' : '') + label, icon: 'arrow',
            run: () => setLine(edge, {fromEnd: from === 'none' ? '' : from, toEnd: to === 'arrow' ? '' : to})})) :
        LINE_STYLES.map(([label, style]) => ({
            label: ((edge.style || '') === style ? '✓ ' : '') + label, icon: 'dash',
            run: () => setLine(edge, {style})}));
    openCardMenu(items, anchor);
}
function shapeMenu(n) {
    const anchor = cardbar.querySelector('[data-action="shape"]') || cardbar.querySelector('button:last-child');
    const current = shapeOf(n);
    openCardMenu(CARD_SHAPES.map(([shape, label]) => ({
        label: (shape === current ? '✓ ' : '') + label, icon: 'shape-' + shape,
        run: () => {
            const style = {...(n.styleAttributes || {})};
            if (shape)
                style.shape = shape;
            else
                delete style.shape;
            const row = {...n, styleAttributes: style};
            if (!Object.keys(style).length)
                delete row.styleAttributes;
            board.editRows([[n.id, row]]);
        }})), anchor);
}
function settingsLabel(n) {
    return n.type === 'file' ? 'Change file…' : n.type === 'link' ? 'Change link…' :
        ['group', 'column', 'swatch', 'heading', 'todo'].includes(n.type) ? 'Rename and color…' : 'Card color…';
}
// The full field form, for what in-place editing does not cover (file, URL, color, label).
function cardSettings(n) {
    editFields(settingsLabel(n).replace('…', ''), n, false, {settings: true});
}
function runPrimary(id) {
    const n = board.model?.nodes.get(id);
    if (!n)
        return;
    const first = cardActions().find(a => a.id !== 'previous' && a.id !== 'next');
    if (first && !['connect', 'settings', 'remove', 'fit', 'cancel'].includes(first.id))
        first.run();
    else if (board.model.writable)
        board.edit();
}

// Toolbar above the selection.
const cardbar = document.createElement('div');
cardbar.id = 'cardbar';
cardbar.setAttribute('role', 'toolbar');
cardbar.setAttribute('aria-label', 'Card actions');
cardbar.hidden = true;
const cardmenu = document.createElement('div');
let cardMenuAnchor = null;
cardmenu.id = 'cardmenu';
cardmenu.className = 'ec-panel';
cardmenu.setAttribute('role', 'menu');
cardmenu.hidden = true;
document.getElementById('stage').append(cardbar, cardmenu);

function iconButton(item) {
    const b = document.createElement('button');
    b.type = 'button';
    b.title = item.label;
    b.dataset.action = item.id || '';
    b.setAttribute('aria-label', item.label);
    b.innerHTML = '<svg viewBox="0 0 20 20" aria-hidden="true">' + (ACTION_ICONS[item.icon] || ACTION_ICONS.more) + '</svg>';
    b.onclick = ev => {
        ev.stopPropagation();
        closeCardMenu();
        item.run();
    };
    return b;
}
function renderCardBar() {
    const items = cardActions();
    cardbar.replaceChildren();
    closeCardMenu();
    // While Draw is on, fingers still pick cards on phones and tablets (a pen
    // turned Draw on by itself, or the system keeps fingers from drawing):
    // their actions show as usual. Only ink picked with the lasso has none here.
    if (!items.length || (ink.active && ink.selecting)) {
        cardbar.hidden = true;
        return;
    }
    // The main action shows its name; the rest are icons with hover names.
    // Page buttons sit right after the main action (Open / Edit notebook).
    const paging = items.filter(item => item.id === 'previous' || item.id === 'next');
    const others = items.filter(item => !paging.includes(item));
    const [first, ...rest] = others.length ? others : items;
    rest.unshift(...(others.length ? paging : []));
    const main = iconButton(first);
    main.classList.add('main');
    main.insertAdjacentHTML('beforeend', '<span>' + escapeHtml(first.label) + '</span>');
    cardbar.append(main);
    const shown = rest.slice(0, CARDBAR_BUTTONS - 1), extra = rest.slice(CARDBAR_BUTTONS - 1);
    for (const item of shown)
        cardbar.append(iconButton(item));
    if (extra.length) {
        const more = iconButton(action('more', 'More actions', 'more', () => openCardMenu(extra, more)));
        more.setAttribute('aria-haspopup', 'menu');
        cardbar.append(more);
    }
    cardbar.hidden = false;
    placeCardBar();
}
function escapeHtml(text) {
    return String(text).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
}
function openCardMenu(items, anchor) {
    cardmenu.replaceChildren();
    for (const item of items) {
        const b = document.createElement('button');
        b.type = 'button';
        b.setAttribute('role', 'menuitem');
        if (item.glyph)
            b.append(item.glyph.cloneNode(true));
        else
            b.innerHTML = '<svg viewBox="0 0 20 20" aria-hidden="true">' + (ACTION_ICONS[item.icon] || '') + '</svg>';
        b.append(item.label);
        b.onclick = ev => {
            ev.stopPropagation();
            closeCardMenu();
            item.run();
        };
        cardmenu.append(b);
    }
    cardMenuAnchor = anchor;
    cardmenu.hidden = false;
    placeCardMenu();
    cardmenu.querySelector('button')?.focus({preventScroll: true});
}
function placeCardMenu() {
    if (cardmenu.hidden)
        return;
    if (!cardMenuAnchor?.getClientRects().length)
        return closeCardMenu();
    const r = cardMenuAnchor.getBoundingClientRect(), stage = document.getElementById('stage').getBoundingClientRect();
    const safe = document.getElementById('tools').getBoundingClientRect();
    const left = Math.max(safe.left + 4, Math.min(r.left, safe.right - cardmenu.offsetWidth - 4));
    cardmenu.style.left = left - stage.left + 'px';
    // Below the button, or above it when the menu would run off the bottom.
    const below = r.bottom - stage.top + 4;
    const top = below + cardmenu.offsetHeight > stage.height - 4 ?
        r.top - stage.top - cardmenu.offsetHeight - 4 : below;
    cardmenu.style.top = Math.max(4, top) + 'px';
}
function closeCardMenu() {
    cardMenuAnchor = null;
    cardmenu.hidden = true;
}
document.addEventListener('pointerdown', ev => {
    if (!cardmenu.hidden && !cardmenu.contains(ev.target) && !cardbar.contains(ev.target) &&
        !document.getElementById('inkPresets')?.contains(ev.target))
        closeCardMenu();
}, true);
cardmenu.addEventListener('keydown', ev => {
    if (ev.key === 'Escape') {
        closeCardMenu();
        canvas.focus({preventScroll: true});
    }
});

// Keep the toolbar just above the selection (below it when there is no room),
// hidden while dragging, pinching or editing in place.
function placeCardBar() {
    if (cardbar.hidden)
        return;
    const busy = (typeof drag !== 'undefined' && drag?.moved) || (typeof pinch !== 'undefined' && pinch) ||
        inPlace.open;
    const box = selectionBox();
    cardbar.style.visibility = busy || !box ? 'hidden' : '';
    if (busy || !box)
        return;
    const {x, y, z} = board.camera, w = cardbar.offsetWidth, h = cardbar.offsetHeight;
    const stage = canvas.getBoundingClientRect(), safe = document.getElementById('tools').getBoundingClientRect();
    const height = canvas.clientHeight;
    // Clear of the drawing options floating at the top while Draw is on.
    const context = document.getElementById('context'), above = context.hidden ? 4 : context.offsetTop + context.offsetHeight + 4;
    let left = x + (box.left + box.width / 2) * z - w / 2;
    let top = y + box.top * z - h - 8;
    if (top < above)
        top = y + (box.top + box.height) * z + 8;
    left = Math.max(safe.left - stage.left + 4, Math.min(left, safe.right - stage.left - w - 4));
    top = Math.max(above, Math.min(top, height - h - 4));
    cardbar.style.left = left + 'px';
    cardbar.style.top = top + 'px';
}
function selectionBox() {
    const edge = board.model?.edges.get(board.edge);
    if (edge) {
        const ends = board.ends(edge);
        if (!ends)
            return null;
        const mid = ends[Math.floor(ends.length / 2)];
        return {left: mid.x, top: mid.y, width: 0, height: 0};
    }
    const nodes = [...board.selected].map(id => board.model?.nodes.get(id)).filter(Boolean).map(n => board.geometry(n));
    return nodes.length ? bounds(nodes) : null;
}

// Right-click on desktop: the host asks which actions apply at a point (in
// page pixels), shows them in a native menu and runs the chosen one.
board.contextAt = (px, py) => {
    if (!board.model)
        return '[]';
    const target = hit({x: px, y: py});
    if (target.id === null || target.inside)
        board.pick(null);
    else if (target.edge ? board.edge !== target.id : !board.selected.has(target.id))
        board.pick(target.id, target.edge);
    board.contextPoint = board.world({x: px, y: py});
    const items = target.id === null || target.inside ? boardActions() : cardActions();
    return JSON.stringify(items.map(({id, label}) => ({id, label})));
};
// Right-click on open board: add a card where the pointer is, and the
// board-wide commands.
function boardActions() {
    const list = [], writable = board.model.writable, here = () => board.contextPoint || board.center();
    if (writable)
        list.push(action('addText', 'Add text card here', 'edit', () => addCard('text', here())),
                  action('addGroup', 'Add group here', 'settings', () => addCard('group', here())));
    if (board.model.rows.nodes.length)
        list.push(action('selectAll', 'Select all', 'fit', () => board.command('selectAll')));
    list.push(action('fitBoard', 'Zoom to fit', 'fit', () => board.fit()));
    if (writable && board.model.past.length)
        list.push(action('undo', 'Undo', 'previous', () => board.history(false)));
    if (writable && board.model.future.length)
        list.push(action('redo', 'Redo', 'next', () => board.history(true)));
    return list;
}
board.runAction = id => {
    const item = cardActions().find(a => a.id === id) ||
        (board.selected.size || board.edge ? null : boardActions().find(a => a.id === id));
    if (item)
        item.run();
};
