'use strict';
// In-place editing: a card's content is edited right on the board.
//   text, heading, to-do and table cards edit their own text;
//   notes stored in the board edit their Markdown (saved with the board);
//   text cards and notes edit in the live Markdown view (markdown_input.js);
//   notes from the library are read from and saved to their own file through
//   the host ("noteRead" / "noteWrite"), checked against the version read;
//   Kanban notes open as an editable board (kanban.js).
// Escape, Ctrl/Cmd+Enter, Done (phones and tablets) or clicking elsewhere
// finishes the edit. An on-screen keyboard moves the view to the card while
// it is edited; finishing returns to the view from before.
let inPlace = {open: false};
const IN_PLACE_FIELDS = {text: 'text', heading: 'text', todo: 'items', table: 'table'};

function editInPlace(n) {
    closeInPlace();
    if (n.type === 'file' && !isEmbedded(n)) {
        inPlace = {open: false, waiting: n.id};
        board.tell('Opening ' + fileTitle(n) + '…');
        board.send({op: 'noteRead', name: n.file, key: n.id});
        return;
    }
    if (isEmbeddedNote(n))
        return openTextEditor(n, board.notes.get(n.file) ?? '', text => {
            board.notes.set(n.file, text);
            board.changedNotes.set(n.file, text);
            board.changed();
        }, {panel: true, markdown: true});
    const field = IN_PLACE_FIELDS[n.type];
    if (field)
        openTextEditor(n, n[field] || '', text => {
            const current = board.model.nodes.get(n.id);
            if (current && text !== (current[field] || ''))
                board.editRows([[n.id, {...current, [field]: text}]]);
        }, {heading: n.type === 'heading', markdown: n.type === 'text'});
}
board.receiveNote = (key, value) => {
    if (inPlace.waiting !== key)
        return;
    inPlace = {open: false};
    const n = board.model?.nodes.get(key);
    if (!n)
        return;
    if (value.error)
        return board.tell(value.error);
    board.tell('');
    if (value.kanban)
        return openKanban(n, value.kanban);
    openTextEditor(n, value.text, text => {
        board.tell('Saving ' + fileTitle(n) + '…');
        board.send({op: 'noteWrite', name: n.file, text, stamp: value.stamp, key});
    }, {panel: true, markdown: true});
};
board.noteWritten = (key, value) => {
    const n = board.model?.nodes.get(key);
    board.tell(value.error || (n ? 'Saved ' + fileTitle(n) + '.' : ''));
    if (n)
        board.refreshEmbedded(n.file);
};

// options.panel: an editor at least big enough to read a note, even when the
// card is small or the board is zoomed out. Otherwise the editor matches the
// card exactly, scaled with the board, so the text stays where it was.
// options.markdown: the live Markdown view instead of a plain text box.
function openTextEditor(n, value, save, options = {}) {
    const box = document.createElement('div'), label = 'Edit ' + (n.type === 'file' ? fileTitle(n) : 'card');
    const input = options.markdown ? createMarkdownInput(value, label) : plainInput(value, label), area = input.element;
    box.className = 'inplace' + (options.panel ? ' panel' : '') + (options.heading ? ' heading' : '');
    box.append(area);
    document.getElementById('stage').append(box);
    inPlace = {open: true, node: n.id, box, panel: !!options.panel, input, finish: () => {
        if (input.value !== input.initial)
            save(input.value);
    }};
    area.addEventListener('keydown', ev => {
        if (editorKey('finish-edit', ev)) {
            ev.preventDefault();
            closeInPlace();
        }
    });
    area.addEventListener('blur', () => setTimeout(() => {
        if (inPlace.box === box && !box.contains(document.activeElement))
            closeInPlace();
    }, 0));
    editorOpened();
    input.focusEnd();
}
function plainInput(value, label) {
    const area = document.createElement('textarea');
    area.value = value;
    area.setAttribute('aria-label', label);
    // A text box reads line breaks as '\n'; compare against that, so opening
    // and closing a card with other line breaks changes nothing.
    return {element: area, initial: area.value, get value() { return area.value; }, focusEnd() {
        area.focus();
        area.setSelectionRange(area.value.length, area.value.length);
    }};
}
function closeInPlace() {
    const current = inPlace;
    if (!current.open)
        return;
    inPlace = {open: false};
    current.box.remove();
    doneEditing.hidden = true;
    current.finish();
    restoreView();
    board.controls();
    board.draw();
    canvas.focus({preventScroll: true});
}
// Follows the camera after every paint.
function placeInPlace() {
    if (!inPlace.open)
        return;
    const n = board.model?.nodes.get(inPlace.node);
    if (!n)
        return closeInPlace();
    const g = board.geometry(n), {x, y, z} = board.camera, style = inPlace.box.style;
    const left = x + g.x * z, top = y + g.y * z, shown = visibleArea();
    // Done sits at the top right of the part of the board left visible.
    doneEditing.style.top = shown.top + 8 + 'px';
    if (inPlace.panel) {
        const width = Math.max(g.width * z, inPlace.minWidth || 380), height = Math.max(g.height * z, inPlace.minHeight || 280);
        const room = shown.top + shown.height;
        Object.assign(style, {
            left: Math.max(4, Math.min(left, canvas.clientWidth - width - 4)) + 'px',
            top: Math.max(shown.top + 4, Math.min(top, room - height - 4)) + 'px',
            width: Math.min(width, canvas.clientWidth - 8) + 'px', height: Math.max(80, Math.min(height, shown.height - 8)) + 'px',
            transform: ''
        });
    } else
        Object.assign(style, {
            left: left + 'px', top: top + 'px', width: g.width + 'px', height: g.height + 'px',
            transform: 'scale(' + z + ')'
        });
}
// Clicking the board outside the editor finishes it (a press inside does not).
document.addEventListener('pointerdown', ev => {
    if (!inPlace.open || inPlace.box.contains(ev.target))
        return;
    const moved = !!editView;
    closeInPlace();
    // The view went back to where it was: this tap only finished the edit, so
    // it does not pick or pan whatever is now under the finger.
    if (moved && ev.target === canvas) {
        ev.preventDefault();
        ev.stopPropagation();
    }
}, true);

// Done: on phones and tablets the edit has a button to finish it, as
// tapping outside the card does.
const doneEditing = document.createElement('button');
doneEditing.id = 'doneEditing';
doneEditing.type = 'button';
doneEditing.title = 'Finish editing';
doneEditing.innerHTML = '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M4 10.5l4 4 8-9"/></svg><span>Done</span>';
doneEditing.hidden = true;
doneEditing.onclick = () => closeInPlace();
document.getElementById('stage').append(doneEditing);
function editorOpened() {
    doneEditing.hidden = !board.mobile;
    placeInPlace();
    board.controls();
    // A keyboard already showing (another card was just edited) frames this one.
    boardResized();
}

// On-screen keyboards. A keyboard that shows while a card is edited takes the
// bottom of the board (the board shrinks, or the visible part of the page
// does); the view then moves and zooms so the whole card sits in the space
// left above it. A hardware keyboard takes no room, so the view stays put.
const KEYBOARD_ROOM = 100;  // px a keyboard takes before the view moves
let fullBoard = null;       // the board's visible width and height with no keyboard
let editView = null;        // the camera from before the view moved, restored afterwards
// The part of the board on screen, in board pixels. While iOS has the page
// scrolled, its visual viewport offset includes that scroll and element
// positions are already shifted by it, so the scroll is taken back out.
function visibleArea() {
    const r = canvas.getBoundingClientRect(), vv = window.visualViewport;
    if (!vv)
        return {top: 0, height: r.height, width: r.width};
    const screenTop = vv.offsetTop - window.scrollY;
    const top = Math.max(0, screenTop - r.top), bottom = Math.min(r.height, screenTop + vv.height - r.top);
    return {top, height: Math.max(0, bottom - top), width: r.width};
}
// The page itself never scrolls. iOS scrolls it up to show a field the
// keyboard would cover, which pushes the toolbar off screen and leaves the
// card behind the keyboard; the view moves the card instead (frameEditedCard).
window.addEventListener('scroll', () => {
    if (window.scrollX || window.scrollY)
        window.scrollTo(0, 0);
});
function boardResized() {
    const shown = visibleArea();
    if (!inPlace.open || !fullBoard) {
        if (board.mobile && board.model && fullBoard?.width && shown.width && fullBoard.width !== shown.width) {
            // Keep the board's focal point and zoom when the Files pane takes width.
            board.smooth?.stop();
            board.camera.x += (shown.width - fullBoard.width) / 2;
            board.draw();
        }
        fullBoard = shown;
        return;
    }
    // Turned while a keyboard shows: frame the card again in the new shape.
    if (fullBoard.width !== shown.width) {
        if (editView)
            frameEditedCard(shown);
        return;
    }
    if (fullBoard.height - shown.height > KEYBOARD_ROOM)
        frameEditedCard(shown);
    placeInPlace();
}
function frameEditedCard(shown) {
    const n = board.model?.nodes.get(inPlace.node);
    if (!n)
        return;
    if (board.smooth && !board.smooth.applying)
        board.smooth.stop();
    editView = editView || {...board.camera};
    // The zoom bar would sit just above the keyboard, over the card.
    document.getElementById('stage').classList.add('keyboard');
    const g = board.geometry(n), margin = 12;
    // Clear of Done at the top right.
    const top = shown.top + (doneEditing.hidden ? margin : doneEditing.offsetHeight + 16);
    const width = Math.max(40, shown.width - 2 * margin), height = Math.max(40, shown.top + shown.height - margin - top);
    const before = editView.z, fitWidth = width / g.width, fitHeight = height / g.height;
    // The whole card when it fits, at least as large as before (up to 100%);
    // a tall card keeps readable text and shows from its top.
    const z = Math.max(1e-14, Math.min(fitWidth, Math.max(fitHeight, Math.min(before, .8)), Math.max(before, 1)));
    const tall = g.height * z > height;
    board.camera = {
        z,
        x: shown.width / 2 - (g.x + g.width / 2) * z,
        y: (tall ? top : top + (height - g.height * z) / 2) - g.y * z,
    };
    $('zoom').textContent = Math.round(100 * z) + '%';
    board.draw();
}
function restoreView() {
    document.getElementById('stage').classList.remove('keyboard');
    if (!editView)
        return;
    board.camera = editView;
    editView = null;
    $('zoom').textContent = Math.round(100 * board.camera.z) + '%';
}
new ResizeObserver(boardResized).observe(canvas);
window.visualViewport?.addEventListener('resize', boardResized);
window.visualViewport?.addEventListener('scroll', boardResized);
