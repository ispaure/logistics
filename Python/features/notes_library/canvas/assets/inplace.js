'use strict';
// In-place editing: a card's content is edited right on the board.
//   text, heading, to-do and table cards edit their own text;
//   notes stored in the board edit their Markdown (saved with the board);
//   text cards and notes edit in the live Markdown view (markdown_input.js);
//   notes from the library are read from and saved to their own file through
//   the host ("noteRead" / "noteWrite"), checked against the version read;
//   Kanban notes open as an editable board (kanban.js).
// Escape, Ctrl/Cmd+Enter or clicking elsewhere finishes the edit.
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
        if (ev.key === 'Escape' || ((ev.ctrlKey || ev.metaKey) && ev.key === 'Enter')) {
            ev.preventDefault();
            closeInPlace();
        }
    });
    area.addEventListener('blur', () => setTimeout(() => {
        if (inPlace.box === box && !box.contains(document.activeElement))
            closeInPlace();
    }, 0));
    placeInPlace();
    board.controls();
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
    current.finish();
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
    const left = x + g.x * z, top = y + g.y * z;
    if (inPlace.panel) {
        const width = Math.max(g.width * z, inPlace.minWidth || 380), height = Math.max(g.height * z, inPlace.minHeight || 280);
        Object.assign(style, {
            left: Math.max(4, Math.min(left, canvas.clientWidth - width - 4)) + 'px',
            top: Math.max(4, Math.min(top, canvas.clientHeight - height - 4)) + 'px',
            width: Math.min(width, canvas.clientWidth - 8) + 'px', height: Math.min(height, canvas.clientHeight - 8) + 'px',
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
    if (inPlace.open && !inPlace.box.contains(ev.target))
        closeInPlace();
}, true);
