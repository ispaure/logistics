'use strict';
// Kanban notes on the board.
// The card draws the note's lists (the host's preview sends {kanban: {lanes}}).
// Editing opens the board in place: tick cards, edit or add them, drag them
// between lists. Every change is one command on the note's Markdown, applied
// and saved by the host ("kanban" request) with the note's version stamp, so
// a note changed in another app is reloaded instead of overwritten.
const KANBAN_LANE_MIN = 96, KANBAN_ROW = 24;

function cardLine(text) {
    // First line, with [[target|alias]] shown as alias and [[folder/name]] as name.
    return String(text || '').split('\n')[0]
        .replace(/\[\[([^\]|]+)\|([^\]]+)\]\]/g, '$2')
        .replace(/\[\[([^\]]+)\]\]/g, (m, target) => target.split('/').pop().replace(/\.md$/i, ''))
        .replace(/\*\*|__|`/g, '').trim();
}

// Paint: called from the shared card painter with the card already clipped.
function paintKanban(c, n, kanban, p, top) {
    const lanes = kanban.lanes || [];
    if (!lanes.length)
        return;
    const gap = 8, inner = n.width - 20;
    const laneWidth = Math.max(KANBAN_LANE_MIN, (inner - gap * (lanes.length - 1)) / lanes.length);
    lanes.forEach((lane, i) => {
        const x = n.x + 10 + i * (laneWidth + gap);
        if (x > n.x + n.width)
            return;
        c.fillStyle = p.paper;
        c.fillRect(x, top, laneWidth, n.y + n.height - top - 8);
        c.fillStyle = p.ink;
        c.font = '600 12px system-ui';
        c.fillText(fit(c, lane.title + '  ' + lane.total, laneWidth - 10), x + 6, top + 16);
        c.font = '12px system-ui';
        lane.cards.forEach((card, row) => {
            const y = top + 24 + row * KANBAN_ROW;
            if (y + KANBAN_ROW > n.y + n.height - 8)
                return;
            c.fillStyle = p.surface;
            c.fillRect(x + 4, y, laneWidth - 8, KANBAN_ROW - 4);
            c.strokeStyle = p.line;
            c.lineWidth = 1;
            c.strokeRect(x + 4, y, laneWidth - 8, KANBAN_ROW - 4);
            c.fillStyle = p.ink;
            c.globalAlpha = card.checked ? .55 : 1;
            c.fillText(fit(c, (card.checked ? '✓ ' : '') + cardLine(card.text), laneWidth - 18), x + 9, y + 14);
            c.globalAlpha = 1;
        });
    });
}
function fit(c, text, width) {
    if (c.measureText(text).width <= width)
        return text;
    let end = text.length;
    while (end > 1 && c.measureText(text.slice(0, end) + '…').width > width)
        end--;
    return text.slice(0, end) + '…';
}

// The in-place board.
function openKanban(n, model) {
    closeInPlace();
    const box = document.createElement('div');
    box.className = 'inplace panel kanban';
    box.setAttribute('role', 'region');
    box.setAttribute('aria-label', 'Kanban board ' + fileTitle(n));
    document.getElementById('stage').append(box);
    inPlace = {open: true, node: n.id, box, panel: true, minWidth: 640, minHeight: 380, model, kanban: true,
               finish: () => board.refreshEmbedded(n.file)};
    renderKanban();
    placeInPlace();
    board.controls();
    box.querySelector('button, [tabindex]')?.focus();
    box.addEventListener('keydown', ev => {
        if (ev.key === 'Escape' && !ev.target.closest('textarea')) {
            ev.preventDefault();
            closeInPlace();
        }
    });
}
board.kanbanModel = (key, model) => {
    if (!inPlace.kanban || inPlace.node !== key)
        return;
    inPlace.model = model;
    if (model.notice || model.error)
        board.tell(model.notice || model.error);
    renderKanban();
};
function kanbanCommand(action, args) {
    const n = board.model.nodes.get(inPlace.node);
    if (!n)
        return;
    board.send({op: 'kanban', name: n.file, key: n.id, action, args: {...args, stamp: inPlace.model.stamp}});
}
function renderKanban() {
    const {box, model} = inPlace, n = board.model.nodes.get(inPlace.node);
    box.replaceChildren();
    const head = document.createElement('div');
    head.className = 'khead';
    const title = document.createElement('strong');
    title.textContent = fileTitle(n);
    const done = document.createElement('button');
    done.type = 'button';
    done.textContent = 'Done';
    done.onclick = () => closeInPlace();
    head.append(title, done);
    const lanes = document.createElement('div');
    lanes.className = 'klanes';
    box.append(head, lanes);
    if (model.error) {
        lanes.textContent = model.error;
        return;
    }
    model.lanes.forEach((lane, laneIndex) => lanes.append(kanbanLane(lane, laneIndex, model.writable)));
}
function kanbanLane(lane, laneIndex, writable) {
    const section = document.createElement('section');
    section.className = 'klane';
    const h = document.createElement('h3');
    h.textContent = lane.title;
    const count = document.createElement('span');
    count.textContent = String(lane.cards.length);
    h.append(count);
    const list = document.createElement('div');
    list.className = 'kcards';
    lane.cards.forEach((card, cardIndex) => list.append(kanbanCard(card, laneIndex, cardIndex, writable)));
    section.append(h, list);
    if (writable) {
        const add = document.createElement('button');
        add.type = 'button';
        add.className = 'kadd';
        add.textContent = '+ Add card';
        add.onclick = () => cardEditor(add, '', text => text.trim() && kanbanCommand('addCard', {lane: laneIndex, text}));
        section.append(add);
        // Drop a dragged card: its position is the gap nearest the pointer.
        section.addEventListener('dragover', ev => {
            if (ev.dataTransfer.types.includes('text/x-kanban-card')) {
                ev.preventDefault();
                section.classList.add('over');
            }
        });
        section.addEventListener('dragleave', () => section.classList.remove('over'));
        section.addEventListener('drop', ev => {
            section.classList.remove('over');
            const raw = ev.dataTransfer.getData('text/x-kanban-card');
            if (!raw)
                return;
            ev.preventDefault();
            const from = JSON.parse(raw);
            const cards = [...list.children];
            let position = cards.findIndex(el => ev.clientY < el.getBoundingClientRect().top + el.offsetHeight / 2);
            if (position < 0)
                position = cards.length;
            if (from.lane === laneIndex && position > from.card)
                position--;
            if (from.lane !== laneIndex || position !== from.card)
                kanbanCommand('moveCard', {lane: from.lane, card: from.card, toLane: laneIndex, position});
        });
    }
    return section;
}
function kanbanCard(card, laneIndex, cardIndex, writable) {
    const item = document.createElement('div');
    item.className = 'kcard' + (card.checked ? ' checked' : '');
    if (card.task) {
        const check = document.createElement('input');
        check.type = 'checkbox';
        check.checked = card.checked;
        check.disabled = !writable;
        check.setAttribute('aria-label', 'Done: ' + cardLine(card.text));
        check.onchange = () => kanbanCommand('checkCard', {lane: laneIndex, card: cardIndex, checked: check.checked});
        item.append(check);
    }
    const text = document.createElement('span');
    text.textContent = cardLine(card.text) || ' ';
    text.title = card.text;
    item.append(text);
    if (writable) {
        item.draggable = true;
        item.addEventListener('dragstart', ev => {
            ev.dataTransfer.setData('text/x-kanban-card', JSON.stringify({lane: laneIndex, card: cardIndex}));
            ev.dataTransfer.effectAllowed = 'move';
        });
        text.tabIndex = 0;
        const edit = () => cardEditor(item, card.text, value => value !== card.text && value.trim() &&
                                      kanbanCommand('editCard', {lane: laneIndex, card: cardIndex, text: value}));
        text.onclick = edit;
        text.onkeydown = ev => ev.key === 'Enter' && (ev.preventDefault(), edit());
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.className = 'kremove';
        remove.textContent = '×';
        remove.title = 'Delete card';
        remove.setAttribute('aria-label', 'Delete card ' + cardLine(card.text));
        remove.onclick = () => kanbanCommand('deleteCard', {lane: laneIndex, card: cardIndex});
        item.append(remove);
    }
    return item;
}
// A text box in place of a card (or of "+ Add card"); Enter saves, Shift+Enter
// adds a line, Escape cancels.
function cardEditor(target, value, save) {
    const area = document.createElement('textarea');
    area.className = 'kedit';
    area.value = value;
    area.rows = Math.min(8, Math.max(2, value.split('\n').length));
    target.replaceWith(area);
    area.focus();
    let finished = false;
    const finish = keep => {
        if (finished)
            return;
        finished = true;
        if (keep)
            save(area.value);
        renderKanban();
    };
    area.addEventListener('keydown', ev => {
        if (ev.key === 'Enter' && !ev.shiftKey) {
            ev.preventDefault();
            finish(true);
        } else if (ev.key === 'Escape') {
            ev.preventDefault();
            ev.stopPropagation();
            finish(false);
        }
    });
    area.addEventListener('blur', () => finish(true));
}
