'use strict';
const $ = id => document.getElementById(id);
const canvas = document.querySelector('canvas'), dialog = $('panel');
const board = window.board = {
    surface: canvas,
    model: null,
    camera: {x: 0, y: 0, z: 1},
    selected: new Set(),
    edge: null,
    pending: new Map(),
    pictures: new Map(),
    outstanding: new Set(),
    requests: [],
    selectionMode: false,
    palette: {},
    gesture: null,
    connection: null,
    draft: null,
    start(data, writable, token, mobile) {
        this.model = new CanvasModel(data, writable);
        this.token = token;
        this.mobile = mobile;
        this.theme();
        $('add').hidden = !writable;
        document.querySelectorAll('.editTool').forEach(el => el.hidden = !writable);
        this.fit();
        this.controls();
        canvas.focus({preventScroll: true});
        return true;
    },
    theme() {
        const style = getComputedStyle(document.documentElement);
        for (const key of ['paper', 'surface', 'ink', 'line', 'grid', 'muted', 'accent', 'selection'])
            this.palette[key] = style.getPropertyValue('--' + key).trim();
        this.draw();
    },
    draw() {
        if (this.frame)
            return;
        this.frame = requestAnimationFrame(() => {
            this.frame = 0;
            this.previewBudget = 24;
            paint(this);
        });
    },
    geometry(n) {
        return this.pending.get(n.id) || n;
    },
    ends(e) {
        let a = this.model.nodes.get(e.fromNode), b = this.model.nodes.get(e.toNode);
        if (!a || !b)
            return null;
        a = this.geometry(a);
        b = this.geometry(b);
        if (a.id === b.id)
            return loopRoute(a, e.fromSide, e.toSide);
        return [anchor(a, b, e.fromSide), anchor(b, a, e.toSide)];
    },
    world(p) {
        const c = this.camera;
        return {x: (p.x - c.x) / c.z, y: (p.y - c.y) / c.z};
    },
    center() {
        return this.world({x: canvas.clientWidth / 2, y: canvas.clientHeight / 2});
    },
    zoom(z, p = {
        x: canvas.clientWidth / 2,
        y: canvas.clientHeight / 2
    }) {
        const w = this.world(p);
        this.camera.z = Math.max(1e-14, Math.min(12, z));
        this.camera.x = p.x - w.x * this.camera.z;
        this.camera.y = p.y - w.y * this.camera.z;
        $('zoom').textContent = Math.round(100 * this.camera.z) + '%';
        this.draw();
    },
    fit(ids) {
        if (!this.model)
            return;
        let b = bounds(
            ids ? [...ids].map(id => this.model.nodes.get(id)).filter(Boolean) : this.model.rows.nodes);
        b = b || {left: -180, top: -100, width: 360, height: 200};
        this.zoom(Math.min(
            ids ? 2 : 1.25, Math.max(32, canvas.clientWidth - 70) / Math.max(1, b.width),
            Math.max(32, canvas.clientHeight - 126) / Math.max(1, b.height)));
        this.camera.x = canvas.clientWidth / 2 - (b.left + b.width / 2) * this.camera.z;
        this.camera.y = canvas.clientHeight / 2 - (b.top + b.height / 2) * this.camera.z;
        this.draw();
    },
    send(action) {
        if (!this.token)
            return;
        this.requests.push(action);
        if (this.waking)
            return;
        this.waking = true;
        setTimeout(() => {
            if (this.mobile)
                location.href = 'https://canvas.invalid/' + this.token + '/action';
            else
                console.info('canvas:' + this.token);
        }, 0);
    },
    drain() {
        this.waking = false;
        return JSON.stringify(this.requests.splice(0));
    },
    preview(n) {
        if (--this.previewBudget < 0)
            return null;
        const name = n.type === 'group' ? n.background : n.file;
        const subpath = n.type === 'group' ? '' : (n.subpath || '');
        const key = JSON.stringify([name, subpath]);
        if (this.pictures.has(key))
            return this.pictures.get(key);
        if (!this.outstanding.has(key) && this.outstanding.size < 2) {
            this.outstanding.add(key);
            this.send({op: 'preview', name, subpath, key});
        }
        return null;
    },
    receivePreview(key, value) {
        this.outstanding.delete(key);
        this.pictures.set(key, value);
        if (this.pictures.size > 56)
            this.pictures.delete(this.pictures.keys().next().value);
        if (value.image) {
            const img = new Image();
            img.onload = () => {
                value.bitmap = img;
                this.draw();
            };
            img.src = value.image;
            delete value.image;
        }
        this.draw();
    },
    tell(message) {
        $('notice').textContent = String(message || '');
    },
    snapshot() {
        if (this.draft?.modified && !this.applyDraft())
            throw Error('Finish editing this card before saving.');
        return JSON.stringify({version: this.model.version, data: this.model.rows});
    },
    state() {
        return JSON.stringify({
            dirty: this.model.version !== this.model.saved || !!this.draft?.modified,
            version: this.model.version
        });
    },
    didSave(version) {
        this.model.saved = version;
        this.changed();
    },
    changed() {
        this.selected = new Set([...this.selected].filter(id => this.model.nodes.has(id)));
        if (!this.model.edges.has(this.edge))
            this.edge = null;
        this.controls();
        this.draw();
        this.send(
            {op: 'state', dirty: this.model.version !== this.model.saved || !!this.draft?.modified});
    },
    editRows(nodes = [], edges = []) {
        if (this.model.commit({nodes: new Map(nodes), edges: new Map(edges)}))
            this.changed();
    },
    history(redo) {
        if (this.model.history(redo))
            this.changed();
    },
    pick(id, edge = false, extend = false) {
        if (this.connection !== null && !edge && id !== null) {
            this.connectTo(id);
            return;
        }
        if (!extend)
            this.selected.clear();
        this.edge = edge ? id : null;
        if (!edge && id !== null) {
            if (extend && this.selected.has(id))
                this.selected.delete(id);
            else
                this.selected.add(id);
        }
        this.controls();
        this.draw();
    },
    containedSelection() {
        const ids = new Set(this.selected);
        const groups = [...ids].map(id => this.model.nodes.get(id)).filter(n => n?.type === 'group');
        for (const n of this.model.rows.nodes) {
            if (groups.some(
                    g => n.x >= g.x && n.y >= g.y && n.x + n.width <= g.x + g.width &&
                        n.y + n.height <= g.y + g.height))
                ids.add(n.id);
        }
        return ids;
    },
    move(dx, dy, resize = false) {
        const ids = resize ? this.selected : this.containedSelection();
        this.editRows([...ids].map(id => {
            const n = this.model.nodes.get(id);
            return [
                id,
                resize ? {...n, width: Math.max(40, n.width + dx), height: Math.max(32, n.height + dy)} :
                         {...n, x: n.x + dx, y: n.y + dy}
            ];
        }));
    },
    remove() {
        const ids = this.selected;
        const edges = this.model.rows.edges.filter(
            e => e.id === this.edge || ids.has(e.fromNode) || ids.has(e.toNode));
        this.editRows([...ids].map(id => [id, null]), edges.map(e => [e.id, null]));
        this.pick(null);
    },
    newNode(type, extra = {}, point = this.center()) {
        const id = this.model.freshId();
        const size = type === 'group' ? [520, 320] : [250, 145];
        const n = {
            id,
            type,
            x: Math.round(point.x - size[0] / 2),
            y: Math.round(point.y - size[1] / 2),
            width: size[0],
            height: size[1],
            ...extra
        };
        return n;
    },
    addNode(type, extra, point) {
        const n = this.newNode(type, extra, point);
        this.editRows([[n.id, n]]);
        this.pick(n.id);
        return n.id;
    },
    connectTo(id) {
        const start = this.connection;
        this.connection = null;
        this.tell('');
        if (!this.model.nodes.has(start) || !this.model.nodes.has(id))
            return;
        const edge = this.model.freshId();
        this.editRows([], [[edge, {id: edge, fromNode: start, toNode: id}]]);
        this.pick(edge, true);
        this.edit();
    },
    controls() {
        if (!this.model)
            return;
        $('undo').disabled = !this.model.past.length;
        $('redo').disabled = !this.model.future.length;
        const nav = $('actions');
        nav.replaceChildren();
        const put = (label, fn) => nav.append(button(label, fn));
        const first = [...this.selected][0], n = this.model.nodes.get(first),
              edge = this.model.edges.get(this.edge);
        const single = this.selected.size === 1;
        if (this.connection !== null) {
            put('Choose target…', () => jump(true));
            put('Cancel connection', () => {
                this.connection = null;
                this.tell('');
                this.controls();
            });
        } else if (edge) {
            put('From', () => {
                this.pick(edge.fromNode);
                this.fit(this.selected);
            });
            put('To', () => {
                this.pick(edge.toNode);
                this.fit(this.selected);
            });
            if (this.model.writable) {
                put('Edit line', () => this.edit());
                put('Reconnect', () => {
                    menu('Reconnect line');
                    for (const [key, label] of [
                             ['fromNode', 'Choose start card'], ['toNode', 'Choose end card']]) {
                        $('fields').append(
                            button(label, () => jump(false, n => {
                                              this.editRows([], [[edge.id, {...edge, [key]: n.id}]]);
                                          })));
                    }
                });
                put('Remove', () => this.remove());
            }
        } else if (n) {
            if (single && ['file', 'link'].includes(n.type))
                put('Open', () => this.open(n));
            if (this.model.writable) {
                if (single)
                    put('Edit', () => this.edit());
                if (single)
                    put('Connect', () => {
                        this.connection = n.id;
                        this.tell('Choose the card to connect to.');
                        this.controls();
                    });
                put('Remove', () => this.remove());
            }
            put('Fit selection', () => this.fit(this.selected));
        }
        nav.hidden = !nav.children.length;
    },
    open(n) {
        if (n.type === 'file')
            this.send({op: 'open', name: n.file, subpath: n.subpath || ''});
        if (n.type === 'link')
            this.send({op: 'url', url: n.url});
    },
    edit() {
        const e = this.model.edges.get(this.edge);
        if (e)
            return editFields('Edit connection', e, true);
        const n = this.model.nodes.get([...this.selected][0]);
        if (n && this.model.writable)
            editFields('Edit ' + (n.type === 'link' ? 'web link' : n.type + ' card'), n, false);
    },
    applyDraft() {
        const draft = this.draft;
        if (!draft)
            return true;
        if (!$('form').reportValidity())
            return false;
        const value = {...draft.original};
        for (const [key, control, initial] of draft.inputs) {
            if (control.value === initial)
                continue;
            const v = control.type === 'number' ? control.valueAsNumber : control.value;
            if (control.type === 'number') {
                value[key] = v;
                continue;
            }
            if (v !== String(draft.original[key] ?? '') && (v || !draft.optional.has(key)))
                value[key] = v;
            else if (!v && draft.optional.has(key) && draft.original[key])
                delete value[key];
        }
        this.draft = null;
        dialog.close();
        this.editRows(draft.edge ? [] : [[value.id, value]], draft.edge ? [[value.id, value]] : []);
        if (!draft.edge)
            this.pick(value.id);
        return true;
    }
};
function button(label, action) {
    const b = document.createElement('button');
    b.type = 'button';
    b.textContent = label;
    b.onclick = action;
    return b;
}
function menu(title) {
    if (dialog.open)
        dialog.close();
    board.draft = null;
    $('fields').replaceChildren();
    $('buttons').replaceChildren();
    dialog.querySelector('h2').textContent = title;
    $('buttons').append(button('Close', () => dialog.close()));
    dialog.showModal();
}
function editFields(title, original, edge) {
    menu(title);
    const inputs = [], optional = new Set();
    const field = (key, label, options = null, required = false) => {
        const box = document.createElement('label');
        box.textContent = label;
        const input = document.createElement(options ? 'select' : key === 'text' ? 'textarea' : 'input');
        if (options)
            for (const opt of options) {
                const o = document.createElement('option');
                o.value = opt;
                o.textContent = opt || 'Automatic';
                input.append(o);
            }
        if (['width', 'height', 'x', 'y'].includes(key)) {
            input.type = 'number';
            input.step = '1';
            if (key === 'width' || key === 'height')
                input.min = '1';
        }
        input.value = original[key] ?? '';
        input.required = required;
        if (key === 'subpath')
            input.pattern = '#.*';
        if (!required && key !== 'text')
            optional.add(key);
        if (key === 'url') {
            input.type = 'url';
            input.pattern = 'https?://.+';
        }
        input.oninput = () => {
            board.draft.modified = true;
            board.send({op: 'state', dirty: true});
        };
        box.append(input);
        $('fields').append(box);
        inputs.push([key, input, input.value]);
    };
    if (edge) {
        field('label', 'Label');
        for (const [prefix, label] of [['from', 'Start'], ['to', 'End']]) {
            field(prefix + 'Side', label + ' side', ['', 'top', 'right', 'bottom', 'left']);
            field(prefix + 'End', label + ' marker', ['', 'none', 'arrow']);
        }
    } else if (original.type === 'text')
        field('text', 'Text');
    else if (original.type === 'file') {
        field('file', 'Vault file', null, true);
        field('subpath', 'Heading, block or view (#…)');
    } else if (original.type === 'link')
        field('url', 'Web address', null, true);
    else if (original.type === 'group') {
        field('label', 'Group name');
        field('background', 'Background file');
        field('backgroundStyle', 'Background style', ['', 'cover', 'ratio', 'repeat']);
    }
    field('color', 'Color (1–6 or #RRGGBB)');
    if (!edge) {
        const geometry = document.createElement('details'), label = document.createElement('summary');
        label.textContent = 'Position and size';
        geometry.append(label);
        $('fields').append(geometry);
        for (const [key, name] of [
                 ['x', 'Horizontal position'], ['y', 'Vertical position'], ['width', 'Width'],
                 ['height', 'Height']]) {
            field(key, name, null, true);
            geometry.append(inputs.at(-1)[1].parentNode);
        }
    }
    board.draft = {original, edge, inputs, optional, modified: false};
    const apply = button('Apply', () => board.applyDraft());
    apply.className = 'primary';
    $('buttons').append(apply);
    inputs[0]?.[1].focus();
}
function title(n) {
    return String(n.label || n.file || n.url || n.text || n.type).split('\n')[0].slice(0, 100) || n.type;
}
function jump(connect = false, choose = null) {
    menu(connect || choose ? 'Choose a card' : 'Jump to card');
    const field = document.createElement('input');
    field.placeholder = 'Find a card or group';
    field.setAttribute('aria-label', field.placeholder);
    const list = document.createElement('div');
    list.className = 'items';
    $('fields').append(field, list);
    const fill = () => {
        list.replaceChildren();
        const q = field.value.toLowerCase();
        let count = 0;
        for (const n of board.model.rows.nodes) {
            const label = title(n);
            if (!label.toLowerCase().includes(q))
                continue;
            list.append(button(label, () => {
                dialog.close();
                if (choose)
                    choose(n);
                else {
                    board.pick(n.id);
                    if (!connect)
                        board.fit(board.selected);
                }
            }));
            if (++count === 150)
                break;
        }
    };
    field.oninput = fill;
    fill();
    field.focus();
}
let folder = '', listing = 0, chooseAt = null;
function browse(path) {
    folder = path;
    const serial = ++listing;
    menu(path || 'Choose a vault file');
    if (path)
        $('fields').append(
            button('Parent folder', () => browse(path.split('/').slice(0, -1).join('/'))));
    const list = document.createElement('div');
    list.id = 'filesList';
    list.className = 'items';
    $('fields').append(list);
    board.send({op: 'list', path, serial});
}
board.files = (serial, rows) => {
    const list = $('filesList');
    if (!list || serial !== listing)
        return;
    const filter = document.createElement('input');
    filter.placeholder = 'Filter files';
    filter.setAttribute('aria-label', filter.placeholder);
    list.before(filter);
    const fill = () => {
        list.replaceChildren();
        const matches = rows.filter(r => r.name.toLowerCase().includes(filter.value.toLowerCase()));
        for (const r of matches.slice(0, 250))
            list.append(button((r.directory ? '▸ ' : '') + r.name, () => {
                if (r.directory)
                    return browse(r.path);
                dialog.close();
                board.addNode('file', {file: r.path}, chooseAt);
            }));
        if (matches.length > 250) {
            const info = document.createElement('small');
            info.textContent = 'Filter to see more files.';
            list.append(info);
        }
    };
    filter.oninput = fill;
    fill();
};
function add(point = board.center()) {
    menu('Add to canvas');
    for (const [type, label, fields] of [
             ['text', 'Text', {text: ''}], ['file', 'Vault file'],
             ['link', 'Web link', {url: 'https://'}], ['group', 'Group', {label: 'Group'}]]) {
        $('fields').append(button(label, () => {
            if (type === 'file') {
                chooseAt = point;
                return browse('');
            }
            dialog.close();
            editFields('Add ' + label.toLowerCase(), board.newNode(type, fields, point), false);
        }));
    }
}
$('form').onsubmit = ev => {
    ev.preventDefault();
    board.applyDraft();
};
dialog.addEventListener('close', () => {
    if (dialog.open)
        return;
    board.draft = null;
    if (board.model)
        board.changed();
    canvas.focus({preventScroll: true});
});
$('add').onclick = () => add();
$('jump').onclick = () => jump();
$('fit').onclick = () => board.fit();
$('less').onclick = () => board.zoom(board.camera.z / 1.3);
$('more').onclick = () => board.zoom(board.camera.z * 1.3);
$('zoom').onclick = () => board.zoom(1);
$('undo').onclick = () => board.history(false);
$('redo').onclick = () => board.history(true);
window.addEventListener('resize', () => board.draw());
matchMedia('(prefers-color-scheme:dark)').addEventListener('change', () => board.theme());
