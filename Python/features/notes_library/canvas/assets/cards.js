'use strict';
// Board card types beyond JSON Canvas: headings, to-do lists, tables, color
// swatches and columns. Every field is a string, so the shared edit form and
// the file's validation treat them like the standard cards.
//   heading  {text}                large title, no frame
//   todo     {label, items}        items: one "- [ ] task" or "- [x] task" per line
//   table    {table}               one row per line, cells separated by "|"
//   swatch   {label}              the card's color is the swatch
//   column   {label}              cards dropped into it stack top to bottom
const RICH_CARDS = {
    heading: {label: 'Heading', fields: {text: 'Heading'}, size: [360, 70]},
    todo: {label: 'To-do list', fields: {label: 'To-do', items: '- [ ] '}, size: [260, 150]},
    table: {label: 'Table', fields: {table: 'Item | Notes\n | '}, size: [360, 140]},
    swatch: {label: 'Color', fields: {label: '', color: '#4a90d9'}, size: [140, 150]},
    column: {label: 'Column', fields: {label: 'Column'}, size: [300, 420]},
};
const TODO_ROW = 26, COLUMN_HEADER = 40, COLUMN_GAP = 10;

function isRichCard(n) {
    return Object.hasOwn(RICH_CARDS, n?.type);
}
function todoItems(n) {
    return (n.items || '').split('\n').map(line => {
        const m = /^\s*[-*]\s+\[( |x|X)\]\s?(.*)$/.exec(line);
        return m ? {done: m[1] !== ' ', text: m[2]} : {done: false, text: line.replace(/^\s*[-*]\s+/, '')};
    }).filter((item, i, all) => item.text || i < all.length - 1 || all.length === 1);
}
function todoTop(n) {
    return n.y + (n.label ? 36 : 10);
}
// The to-do item under a board point, if it lands on a checkbox row.
function todoItemAt(n, world) {
    if (n.type !== 'todo' || world.x > n.x + 40)
        return -1;
    const index = Math.floor((world.y - todoTop(n)) / TODO_ROW);
    return index >= 0 && index < todoItems(n).length ? index : -1;
}
function toggleTodo(n, index) {
    const lines = (n.items || '').split('\n');
    let seen = -1;
    for (let i = 0; i < lines.length; i++) {
        if (!lines[i].trim() && i === lines.length - 1)
            continue;
        if (++seen !== index)
            continue;
        const m = /^(\s*[-*]\s+\[)( |x|X)(\].*)$/.exec(lines[i]);
        lines[i] = m ? m[1] + (m[2] === ' ' ? 'x' : ' ') + m[3] : '- [x] ' + lines[i].replace(/^\s*[-*]\s+/, '');
        break;
    }
    board.editRows([[n.id, {...n, items: lines.join('\n')}]]);
}
// Called on a plain tap: returns true when the card handled it itself.
function tapCard(id, world) {
    const n = board.model.nodes.get(id);
    if (!n || !board.model.writable)
        return false;
    const index = todoItemAt(n, world);
    if (index < 0)
        return false;
    toggleTodo(n, index);
    return true;
}

function paintRichCard(c, n, active, p, z) {
    const border = itemColor(n.color, p.line);
    c.save();
    if (n.type === 'heading') {
        if (active) {
            c.strokeStyle = p.selection;
            c.lineWidth = 2 / z;
            c.strokeRect(n.x, n.y, n.width, n.height);
        }
        c.beginPath();
        c.rect(n.x, n.y, n.width, n.height);
        c.clip();
        c.fillStyle = n.color ? border : p.ink;
        const size = Math.max(14, Math.min(48, n.height * .55));
        c.font = `700 ${size}px system-ui`;
        c.textBaseline = 'middle';
        c.fillText(n.text || 'Heading', n.x + 4, n.y + n.height / 2);
    } else if (n.type === 'swatch') {
        const color = itemColor(n.color, '#888888');
        fillCard(c, n, p.surface, z);
        c.save();
        cardShape(c, n);
        c.clip();
        c.fillStyle = color;
        c.fillRect(n.x, n.y, n.width, Math.max(1, n.height - 40));
        c.restore();
        outlineCard(c, n, active ? p.selection : p.line, (active ? 2.6 : 1) / z);
        c.fillStyle = p.ink;
        c.font = '600 13px system-ui';
        c.fillText(n.label || '', n.x + 8, n.y + n.height - 22, n.width - 16);
        c.font = '12px ui-monospace,monospace';
        c.fillStyle = p.muted || p.ink;
        c.fillText(String(color).toUpperCase(), n.x + 8, n.y + n.height - 7, n.width - 16);
    } else {
        const column = n.type === 'column';
        fillCard(c, n, column ? p.paper : p.surface, z);
        outlineCard(c, n, active ? p.selection : border, (active ? 2.6 : 1) / z);
        cardShape(c, n, 1);
        c.clip();
        c.fillStyle = p.ink;
        c.font = '600 15px system-ui';
        const heading = column ? (n.label || 'Column') : n.type === 'todo' ? n.label : '';
        if (heading)
            c.fillText(heading, n.x + 10, n.y + 22);
        if (n.type === 'todo')
            paintTodo(c, n, p);
        else if (n.type === 'table')
            paintTable(c, n, p);
    }
    c.restore();
    if (board.model.writable && n.type !== 'heading' && (active || z > .24))
        paintGrip(c, n, p, z, active);
}
function paintTodo(c, n, p) {
    let y = todoTop(n);
    c.font = '14px system-ui';
    c.lineWidth = 1.4;
    for (const item of todoItems(n)) {
        c.strokeStyle = p.ink;
        c.strokeRect(n.x + 12, y + 5, 14, 14);
        if (item.done) {
            c.beginPath();
            c.moveTo(n.x + 15, y + 12);
            c.lineTo(n.x + 18.5, y + 16);
            c.lineTo(n.x + 24, y + 8);
            c.stroke();
        }
        c.fillStyle = item.done ? (p.muted || p.ink) : p.ink;
        c.fillText(item.text, n.x + 34, y + 17, n.width - 44);
        if (item.done) {
            const width = Math.min(c.measureText(item.text).width, n.width - 44);
            c.fillRect(n.x + 34, y + 12, width, 1);
        }
        y += TODO_ROW;
    }
}
function paintTable(c, n, p) {
    const rows = (n.table || '').split('\n').map(row => row.split('|').map(cell => cell.trim()));
    const columns = Math.max(1, ...rows.map(row => row.length)), rowHeight = 26;
    const width = n.width / columns;
    c.strokeStyle = p.grid || p.line;
    c.lineWidth = 1;
    rows.forEach((row, r) => {
        const y = n.y + r * rowHeight;
        if (!r) {
            c.fillStyle = p.paper;
            c.fillRect(n.x, y, n.width, rowHeight);
        }
        c.beginPath();
        c.moveTo(n.x, y + rowHeight);
        c.lineTo(n.x + n.width, y + rowHeight);
        c.stroke();
        c.font = r ? '13px system-ui' : '600 13px system-ui';
        c.fillStyle = p.ink;
        row.forEach((cell, i) => c.fillText(cell, n.x + i * width + 8, y + 17, width - 14));
    });
    for (let i = 1; i < columns; i++) {
        c.beginPath();
        c.moveTo(n.x + i * width, n.y);
        c.lineTo(n.x + i * width, n.y + rows.length * rowHeight);
        c.stroke();
    }
}

// Columns: after cards move, every column holding a moved card (or that a
// card left) restacks its cards top to bottom and grows to fit them.
function inside(n, column) {
    const cx = n.x + n.width / 2, cy = n.y + Math.min(n.height / 2, 30);
    return cx >= column.x && cx <= column.x + column.width && cy >= column.y && cy <= column.y + column.height;
}
function arrangeColumns(rows) {
    const moved = new Map(rows);
    const current = id => moved.has(id) ? moved.get(id) : board.model.nodes.get(id);
    const columns = board.model.rows.nodes.filter(n => n.type === 'column' && !moved.has(n.id))
        .map(n => current(n.id));
    for (const column of columns) {
        const before = board.model.nodes.get(column.id);
        const members = board.model.rows.nodes.map(n => current(n.id))
            .filter(n => n && n.id !== column.id && !['column', 'group'].includes(n.type) && inside(n, column));
        const touched = members.some(n => moved.has(n.id)) ||
            [...moved.values()].some(n => n && inside(board.model.nodes.get(n.id) || n, before));
        if (!touched)
            continue;
        members.sort((a, b) => a.y - b.y);
        let y = column.y + COLUMN_HEADER;
        for (const n of members) {
            const placed = {...n, x: column.x + COLUMN_GAP, y, width: column.width - 2 * COLUMN_GAP};
            moved.set(n.id, placed);
            y += n.height + COLUMN_GAP;
        }
        const height = Math.max(before.height, y - column.y);
        if (height !== column.height)
            moved.set(column.id, {...column, height});
    }
    return [...moved];
}
