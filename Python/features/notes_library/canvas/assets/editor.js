'use strict';
const $ = id => document.getElementById(id);
const canvas = document.querySelector('canvas'), dialog = $('panel');
// Show the board's focus ring only while the keyboard moves focus, not after a
// programmatic focus or a touch.
document.addEventListener('keydown', ev => {
    if (ev.key === 'Tab') document.documentElement.classList.add('keyboard-nav');
}, true);
document.addEventListener('pointerdown', () => document.documentElement.classList.remove('keyboard-nav'), true);
const board = window.board = {
    surface: canvas,
    model: null,
    camera: {x: 0, y: 0, z: 1},
    selected: new Set(),
    edge: null,
    pending: new Map(),
    pictures: new Map(),
    lastPictures: new Map(),  // newest picture per page, whatever its size
    pages: new Map(),         // card id -> page shown (view only, not saved)
    scrolls: new Map(),       // card id -> text lines scrolled (view only)
    textEnds: new Map(),      // card id -> whether its text ended inside the card
    outstanding: new Map(),   // preview key -> when it was asked for
    pageCounts: new Map(),    // file -> number of pages, once known
    requests: [],
    selectionMode: false,
    palette: {},
    gesture: null,
    connection: null,
    connectionSide: null,
    hover: null,              // card under the mouse (shows connection dots)
    gripHover: null,          // card under the mouse (shows its resize grip)
    // Touch and pens show the grip on the selected card; a mouse on the card it is over.
    touchInput: matchMedia('(hover: none)').matches,
    link: null,               // connection being dragged from a side dot
    draft: null,
    start(data, writable, token, mobile, options = {}) {
        this.model = new CanvasModel(data, writable);
        this.token = token;
        this.mobile = mobile;
        // A desktop host draws Jump, zoom and Fit in its own status row.
        this.hostView = !mobile && !!options.hostView;
        this.shownZoom = null;
        this.shownNotice = '';
        $('viewbar').hidden = $('notice').hidden = this.hostView;
        // Better Canvas boards store notes and uploaded files in their package.
        this.container = !!options.container;
        this.reveals = !!options.reveals;
        ink.presets = Array.isArray(options.pens) ? options.pens.slice(0, INK_PRESETS) : [];
        this.pensChanged = false;
        this.folder = options.folder || '';
        this.backgroundImageTypes = options.backgroundImageTypes || 'image/*';
        this.notes = new Map(Object.entries(options.notes || {}));
        this.trail = options.trail || [];
        // Fingers never draw when Settings › Apple Pencil asks for Pencil-only drawing (iPad, iPhone Duo).
        ink.pencilOnly = !!options.pencilOnly;
        ink.penPoints = !!options.penPoints;
        ink.constantPressure = !!options.constantPenPressure;
        // Notebook and PDF cards follow the app-wide paper choice for their type.
        this.paper = {notebook: 'system', pdf: 'system', ...(options.paper || {})};
        // E-ink screens (and reduced motion) get a still loading placeholder.
        this.stillHost = !!options.still;
        this.still = this.stillHost || REDUCED_MOTION.matches;
        document.documentElement.classList.toggle('still', this.still);
        document.body.classList.toggle('board-mobile', mobile);
        this.setControlInsets(...(options.controlInsets || [0, 0, 0]));
        $('boardLoading').hidden = true;
        if (mobile) {
            // Mobile editors finish with a checkmark; desktop keeps the save icon.
            $('save').querySelector('svg').innerHTML = '<path d="M4 10.5l4 4 8-9"/>';
            const view = $('viewbar');
            view.classList.remove('ec-footer');
            view.classList.add('ec-view', 'ec-float', 'ec-wrap');
            $('jump').textContent = 'Jump';
            $('fit').textContent = 'Fit';
            $('jump').after($('fit'));
            $('stage').append(view);
            this.viewControls ??= createIdleViewControls(view);
        }
        showTrail(this.trail);
        this.changedNotes = new Map();
        this.theme();
        // Keep history beside the drawing tools when the mobile toolbar wraps.
        const editing = $('mobileEditingTools');
        if (mobile) {
            editing.append($('draw'), $('history'), $('save'));
        } else if ($('draw').parentElement === editing) {
            $('tools').prepend($('history'));
            $('tools').querySelector(':scope > .spacer').before($('draw'));
            editing.before($('save'));
        }
        editing.hidden = !mobile || !writable;
        $('add').hidden = !writable;
        document.querySelectorAll('.editTool').forEach(el => el.hidden = !writable);
        // After the edit tools, which Save is one of. The host decides with the shared
        // save rule (hidden where the library saves the board itself); Ctrl+S still saves.
        $('save').hidden = !(options.showSave ?? writable);
        document.querySelectorAll('.boardTool').forEach(el => el.hidden = !writable || !this.container);
        if (mobile)
            $('addUpload').hidden = !writable;
        if (writable && this.container)
            renderInkTools();
        fitTools();
        this.fit();
        this.controls();
        canvas.focus({preventScroll: true});
        if (mobile)
            this.viewControls.show();
        return true;
    },
    dark: false,
    clipLeft: 0,
    paintLeft: 0,
    setControlInsets(left, right, bottom, opaque = false, clipLeft = 0, paintLeft = 0) {
        const usableWidthChanged = this.toolInsets?.[0] !== left + clipLeft || this.toolInsets?.[1] !== right;
        this.toolInsets = [left + clipLeft, right];
        this.clipLeft = clipLeft;
        this.paintLeft = paintLeft;
        const style = document.documentElement.style;
        style.setProperty('--edge-left', (left + clipLeft) + 'px');
        style.setProperty('--rail-left', left + 'px');
        style.setProperty('--canvas-clip-left', clipLeft + 'px');
        style.setProperty('--edge-right', right + 'px');
        style.setProperty('--edge-bottom', bottom + 'px');
        document.documentElement.classList.toggle('board-opaque-rail', opaque);
        // Fit the buttons with the new insets before WebKit paints a wrapped row.
        if (usableWidthChanged && this.mobile)
            fitMobileCardActions();
        placeInkPanel();
        placeCardBar();
        placeCardMenu();
        this.draw();
        return true;
    },
    paper: {notebook: 'system', pdf: 'system'},
    setPaper(paper) {
        this.paper = {...this.paper, ...(paper || {})};
        this.draw();
    },
    // Whether a notebook or PDF page is drawn on dark paper. System follows
    // the board's own light or dark theme; other files follow the theme.
    darkPaper(name) {
        const kind = /\.rmdoc$/i.test(name || '') ? 'notebook' : /\.pdf$/i.test(name || '') ? 'pdf' : '';
        const choice = kind ? this.paper[kind] : 'system';
        return choice === 'dark' || (choice !== 'light' && this.dark);
    },
    theme() {
        const style = getComputedStyle(document.documentElement);
        for (const key of ['paper', 'surface', 'ink', 'line', 'grid', 'muted', 'accent', 'selection'])
            this.palette[key] = style.getPropertyValue('--' + key).trim();
        this.dark = isDark(this.palette.paper);
        // Open drawing controls show black and white swapped on dark boards.
        this.inkTheme?.();
        this.draw();
    },
    draw() {
        if (this.frame)
            return;
        this.frame = requestAnimationFrame(() => {
            this.frame = 0;
            if (window.logisticsRefresh) {
                const viewport = `${this.camera.x},${this.camera.y},${this.camera.z}`;
                if (this.paperViewport && this.paperViewport !== viewport) {
                    window.logisticsRefresh.imprint?.(canvas);
                    window.dispatchEvent(new Event('logistics-screen-shift'));
                }
                this.paperViewport = viewport;
            }
            this.previewBudget = 24;
            paint(this);
            placePlayers();
            placeCardBar();
            placeInPlace();
            // A resize grip still fading in or out asks for the next frame.
            if (gripsFading)
                this.draw();
            // Cards still waiting for a picture keep their placeholder moving.
            if (this.loadingInView && !this.still && !this.loadingTick)
                this.loadingTick = setTimeout(() => {
                    this.loadingTick = 0;
                    this.draw();
                }, LOADING_FRAME);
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
        return CardGraph.route(a, b, {fromSide: e.fromSide, toSide: e.toSide, self: a.id === b.id});
    },
    world(p) {
        const c = this.camera;
        return {x: (p.x - c.x) / c.z, y: (p.y - c.y) / c.z};
    },
    viewportCenter() {
        return {x: (this.clipLeft + canvas.clientWidth) / 2, y: canvas.clientHeight / 2};
    },
    center() {
        return this.world(this.viewportCenter());
    },
    zoom(z, p = this.viewportCenter()) {
        // A fit, pinch or reset replaces any eased zoom still running.
        if (this.smooth && !this.smooth.applying)
            this.smooth.stop();
        const w = this.world(p);
        const scale = Math.max(1e-14, Math.min(12, z));
        if (this.mobile && scale !== this.camera.z)
            this.viewControls?.show();
        this.camera.z = scale;
        this.camera.x = p.x - w.x * this.camera.z;
        this.camera.y = p.y - w.y * this.camera.z;
        this.showZoom();
        this.draw();
    },
    // The zoom readout, in the page's view bar or, on desktop, in the host's status row.
    showZoom(z = this.camera.z) {
        const percent = Math.round(100 * z);
        $('zoom').textContent = percent + '%';
        if (this.hostView && percent !== this.shownZoom) {
            this.shownZoom = percent;
            this.send({op: 'view', zoom: percent});
        }
    },
    fit(ids) {
        if (!this.model)
            return;
        let b = bounds(
            ids ? [...ids].map(id => this.model.nodes.get(id)).filter(Boolean) : this.model.rows.nodes);
        b = b || {left: -180, top: -100, width: 360, height: 200};
        this.zoom(Math.min(
            ids ? 2 : 1.25, Math.max(32, canvas.clientWidth - this.clipLeft - 70) / Math.max(1, b.width),
            Math.max(32, canvas.clientHeight - 70) / Math.max(1, b.height)));
        this.camera.x = this.viewportCenter().x - (b.left + b.width / 2) * this.camera.z;
        this.camera.y = canvas.clientHeight / 2 - (b.top + b.height / 2) * this.camera.z;
        this.draw();
    },
    send(action) {
        if (!this.token)
            return;
        // Unchanged state is not sent again: on phones each message costs a
        // round trip through the app.
        if (action.op === 'state') {
            const state = JSON.stringify(action);
            if (state === this.lastState)
                return;
            this.lastState = state;
        }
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
        if (isEmbeddedNote(n))
            return {text: this.notes.get(n.file) ?? 'This note is missing from the board.'};
        if (--this.previewBudget < 0)
            return PREVIEW_QUEUED;
        const background = n.type === 'group';
        const embedded = background ? n.backgroundSource === 'board' && this.container : isEmbedded(n);
        const name = background ? n.background : n.file;
        const subpath = background ? '' : (n.subpath || '');
        // Notebooks and PDFs show their current page, drawn about as large as
        // the card appears, so zooming in sharpens it.
        const paged = isPaged(n), page = paged ? cardPage(n) : 0;
        // Phones stop at 1600 pixels to keep memory down.
        const edge = paged ? Math.min(this.mobile ? 1600 : 2400,
            pageEdge(Math.max(n.width, n.height) * this.camera.z * (window.devicePixelRatio || 1))) : 0;
        const dark = this.darkPaper(name);
        const previewTarget = background ? 'background' : subpath;
        const base = JSON.stringify([embedded, name, previewTarget, dark, page]);
        const key = JSON.stringify([embedded, name, previewTarget, dark, page, edge]);
        if (this.pictures.has(key))
            return this.pictures.get(key);
        // A request the host never answered (cancelled when the board
        // reloaded, say) must not block every later picture.
        const now = Date.now();
        for (const [waiting, since] of this.outstanding)
            if (now - since > 15000)
                this.outstanding.delete(waiting);
        if (!this.outstanding.has(key) && this.outstanding.size < 2) {
            this.outstanding.set(key, now);
            const request = embedded ? {op: 'embeddedPreview', name, key, dark} :
                {op: 'preview', name, subpath, key, dark};
            this.send(background ? {...request, background: true} : paged ? {...request, page, edge} : request);
        }
        // Until then, the same page at another size, or the loading placeholder.
        return this.lastPictures.get(base) || PREVIEW_LOADING;
    },
    // An embedded file changed outside the board (an edited notebook): drop its pictures.
    refreshEmbedded(name) {
        for (const cache of [this.pictures, this.lastPictures])
            for (const key of [...cache.keys()])
                if (JSON.parse(key)[1] === name)
                    cache.delete(key);
        this.draw();
    },
    // A note stored in the board was saved from another editor (a tab or the
    // in-place editor of another window). Unsaved edits made here win.
    refreshNote(name, text) {
        if (this.changedNotes.has(name))
            return this.tell('This note was also changed elsewhere. Saving this board keeps the version here.');
        this.notes.set(name, text);
        this.draw();
    },
    receivePreview(key, value) {
        this.outstanding.delete(key);
        this.pictures.set(key, value);
        const parts = JSON.parse(key);
        if (parts.length > 5)
            this.lastPictures.set(JSON.stringify(parts.slice(0, 5)), value);
        if (value.pages)
            this.pageCounts.set(parts[1], value.pages);
        if (this.pictures.size > 56)
            this.pictures.delete(this.pictures.keys().next().value);
        if (value.image) {
            const img = new Image();
            // PDF pages can arrive with a transparent background: lay them on
            // white paper, inverted on dark paper as notebooks invert a PDF
            // behind their ink. Notebooks arrive already drawn for it.
            const pdf = /\.pdf$/i.test(parts[1] || '');
            // The card keeps its loading placeholder until the picture decodes.
            value.loading = true;
            img.onload = () => {
                value.bitmap = pdf ? paperPage(img, parts[3] === true) : img;
                delete value.loading;
                this.draw();
            };
            img.onerror = () => {
                delete value.loading;
                value.text = 'No preview for this file.';
                this.draw();
            };
            img.src = value.image;
            delete value.image;
        }
        this.draw();
    },
    tell(message) {
        this.message = String(message || '');
        this.showStatus();
    },
    showStatus() {
        const text = this.message || (!this.mobile && this.model && this.dirty() ? 'Unsaved changes' : '');
        $('notice').textContent = this.hostView ? '' : text;
        // A desktop host shows the notice in its status row, beside the zoom controls.
        if (this.hostView && text !== this.shownNotice) {
            this.shownNotice = text;
            this.send({op: 'notice', text});
        }
    },
    snapshot() {
        if (this.draft?.modified && !this.applyDraft())
            throw Error('Finish editing this card before saving.');
        const value = {version: this.model.version, data: this.model.rows};
        if (this.changedNotes.size)
            value.notes = Object.fromEntries(this.changedNotes);
        if (this.container) {
            value.thumbnail = boardThumbnail();
            value.pens = ink.presets;
        }
        return JSON.stringify(value);
    },
    dirty() {
        return this.model.version !== this.model.saved || !!this.draft?.modified || this.changedNotes.size > 0 ||
               !!this.pensChanged;
    },
    // Unsaved changes are only page turns: hosts save these without asking.
    quiet() {
        // Saved pens alike: a board whose only change is its pens saves quietly.
        return this.dirty() && !this.draft?.modified && this.changedNotes.size === 0 &&
               (!!this.pageOnly || this.model.version === this.model.saved);
    },
    state() {
        return JSON.stringify({dirty: this.dirty(), quiet: this.quiet(), version: this.model.version});
    },
    didSave(version) {
        this.model.saved = version;
        this.pageOnly = false;
        this.pensChanged = false;
        this.changedNotes.clear();
        this.changed();
    },
    changed({inkStroke = false} = {}) {
        if (inkStroke) {
            // Adding ink keeps the selection and tool layout intact. Avoid
            // rebuilding and measuring the toolbar on every pencil lift.
            this.historyControls();
            this.syncState();
        } else {
            this.selected = new Set([...this.selected].filter(id => this.model.nodes.has(id)));
            if (!this.model.edges.has(this.edge))
                this.edge = null;
            this.controls();
        }
        this.draw();
        this.showStatus();
    },
    // What the host's menus need to enable their items.
    commandState() {
        const one = this.selected.size === 1 ? this.model.nodes.get([...this.selected][0]) : null;
        return {op: 'state', dirty: this.dirty(), quiet: this.quiet(), undo: this.model.past.length > 0, redo: this.model.future.length > 0,
                selected: this.selected.size + (this.edge ? 1 : 0), embedded: !!one && isEmbedded(one),
                drawing: ink.active};
    },
    // Menu and shortcut commands from the host. Text fields keep their own editing keys.
    command(name, value) {
        const typing = ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName);
        const editing = inPlace.input?.command && inPlace.box.contains(document.activeElement);
        if (editing && ['undo', 'redo', 'selectAll', 'delete'].includes(name))
            return inPlace.input.command(name);
        if (typing && ['undo', 'redo', 'selectAll', 'delete'].includes(name))
            return document.execCommand(name === 'delete' ? 'delete' : name);
        if (!this.model)
            return;
        const commands = {
            undo: () => this.history(false), redo: () => this.history(true),
            selectAll: () => {
                this.selected = new Set(this.model.nodes.keys());
                this.edge = null;
                this.controls();
                this.draw();
            },
            delete: () => this.model.writable && this.remove(),
            edit: () => this.selected.size === 1 || this.edge ? this.edit() : null,
            add: () => value ? addCard(value) : add(), draw: toggleDrawing,
            import: () => addCard('upload'),
            promote: () => {
                const n = this.model.nodes.get([...this.selected][0]);
                if (n && isEmbedded(n))
                    promoteDialog(n);
            },
            penPoints: () => board.setPenPoints(value),
            fit: () => this.fit(), fitSelection: () => this.fit(this.selected),
            zoomIn: () => this.smooth.zoomIn(), zoomOut: () => this.smooth.zoomOut(),
            actualSize: () => this.zoom(1), jump: () => jump(),
        };
        commands[name]?.();
        this.syncState();
    },
    editRows(nodes = [], edges = [], {page = false, inkStroke = false} = {}) {
        const clean = this.model.version === this.model.saved;
        if (this.model.commit({nodes: new Map(nodes), edges: new Map(edges)})) {
            // A page turn on a clean board, or after other page turns, stays quiet.
            this.pageOnly = page && (clean || !!this.pageOnly);
            this.changed({inkStroke});
        }
    },
    history(redo) {
        if (this.model.history(redo)) {
            if (this.model.version !== this.model.saved)
                this.pageOnly = false;
            this.changed();
        }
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
        const groups = [...ids].map(id => this.model.nodes.get(id)).filter(n => n?.type === 'group' || n?.type === 'column');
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
        const size = RICH_CARDS[type]?.size || (type === 'group' ? [520, 320] : [250, 145]);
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
        const start = this.connection, side = this.connectionSide;
        this.connection = this.connectionSide = null;
        this.tell('');
        this.connectSides(start, side, id, null);
    },
    // Files lists a board's stored notes and files; choosing one selects its
    // card, brings it into view and opens it for editing where it can be.
    focusMember(name) {
        const n = this.model?.rows.nodes.find(row => row.type === 'file' && row.file === name);
        if (!n)
            return this.tell('No card on this board shows that file.');
        this.pick(n.id);
        this.fit(this.selected);
        if (isEmbeddedNote(n) || editsInPlace(n))
            setTimeout(() => editInPlace(n), 0);
        else if (isEmbeddedNotebook(n) && this.model.writable)
            this.send({op: 'editEmbedded', name: n.file});
    },
    // A new line between two cards, then selected so its ends and style can
    // be chosen from the card toolbar.
    connectSides(from, fromSide, to, toSide) {
        if (!this.model.nodes.has(from) || !this.model.nodes.has(to))
            return;
        const edge = this.model.freshId(), row = {id: edge, fromNode: from, toNode: to};
        if (fromSide)
            row.fromSide = fromSide;
        if (toSide)
            row.toSide = toSide;
        this.editRows([], [[edge, row]]);
        this.pick(edge, true);
    },
    historyControls() {
        $('undo').disabled = !this.model.past.length;
        $('redo').disabled = !this.model.future.length;
    },
    controls() {
        if (!this.model)
            return;
        this.historyControls();
        fitTools();
        renderCardBar();
        this.syncState();
    },
    // The host's menus and keys (Delete, Edit Card…) follow the selection, so
    // they hear about every change of it, not only about edits.
    syncState() {
        const state = this.commandState(), key = JSON.stringify(state);
        if (key !== this.sentState) {
            this.sentState = key;
            this.send(state);
        }
    },
    open(n) {
        if (isEmbeddedNote(n))
            return noteEditor(n);
        if (isVideo(n))
            return playVideo(n);
        if (isEmbedded(n))
            return this.tell('Embedded files open from the library. Use Move to library… first.');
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
        if (n && editsInPlace(n))
            return editInPlace(n);
        if (n && isEmbeddedNotebook(n))
            return this.send({op: 'editEmbedded', name: n.file});
        if (n?.type === 'drawing') {
            // Editing a drawing means adding ink to it.
            if (this.model.writable && this.container) {
                setDrawing(true);
                ink.lastDrawing = n.id;
            }
            return;
        }
        if (n && this.model.writable)
            editFields('Edit ' + (n.type === 'link' ? 'web link' : n.type + ' card'), n, false);
    },
    applyDraft() {
        const draft = this.draft;
        if (!draft)
            return true;
        if (vaultPicker || nativeVaultPicker || draft.pendingFile || !draft.inputs.every(([, control]) => control.reportValidity()))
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
        if (!draft.edge && value.type === 'file' && (value.file !== draft.original.file || value.source !== draft.original.source))
            delete value.page;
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
    dialog.classList.remove('jump-picker');
    vaultPicker = null;
    board.draft = null;
    $('fields').replaceChildren();
    $('buttons').replaceChildren();
    dialog.querySelector('h2').textContent = title;
    const close = button('Close', () => dialog.close());
    close.autofocus = true;
    $('buttons').append(close);
    placeDialog();
    dialog.showModal();
}
function placeDialog() {
    if (!board.mobile)
        return;
    const height = fitEditorDialog(dialog, $('fields'));
    dialog.classList.toggle('compact-dialog', height < 200);
}
window.addEventListener('resize', placeDialog);
window.visualViewport?.addEventListener('resize', placeDialog);
window.visualViewport?.addEventListener('scroll', placeDialog);

function editFields(title, original, edge, {settings = false} = {}) {
    menu(title);
    const inputs = [], optional = new Set();
    const field = (key, label, options = null, required = false, names = null) => {
        const box = document.createElement('label');
        box.textContent = label;
        const input = document.createElement(options ? 'select' : ['text', 'items', 'table'].includes(key) ? 'textarea' : 'input');
        if (options)
            for (const opt of options) {
                const o = document.createElement('option');
                o.value = opt;
                o.textContent = names?.[opt] ?? (opt || 'Automatic');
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
        if (!required && !['text', 'items', 'table'].includes(key))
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
        return input;
    };
    const attachmentField = (key, label, sourceKey, imagesOnly) => {
        const input = field(key, label, null, !imagesOnly);
        input.readOnly = true;
        const source = document.createElement('input');
        source.type = 'hidden';
        source.value = original[sourceKey] || '';
        inputs.push([sourceKey, source, source.value]);
        optional.add(sourceKey);
        const controls = document.createElement('div');
        controls.className = 'attachment-buttons';
        input.parentElement.after(controls);
        const status = document.createElement('small');
        status.setAttribute('role', 'status');
        controls.after(status);
        const update = (path, embedded) => {
            input.value = path;
            source.value = embedded ? 'board' : '';
            if (path && embedded && !imagesOnly) {
                const subpath = inputs.find(([name]) => name === 'subpath');
                if (subpath) subpath[1].value = '';
            }
            input.oninput();
        };
        const choose = button(imagesOnly ? 'Choose image…' : 'Choose file…', () => {
            if (!board.draft.pendingFile)
                openVaultPicker({choose: path => update(path, false), imagesOnly, opener: choose,
                    initial: source.value ? '' : input.value});
        });
        controls.append(choose, button(imagesOnly ? 'Import image…' : 'Import file…', () => {
            if (board.draft.pendingFile)
                return;
            const target = imagesOnly ? 'background' : 'file';
            if (board.mobile) {
                const serial = beginAttachmentImport(status, update, 'Choose a file to import…');
                board.send({op: 'pickAttachment', serial, target});
                return;
            }
            const upload = $('settingUpload');
            upload.accept = imagesOnly ? board.backgroundImageTypes : '';
            upload.onchange = () => {
                const [file] = upload.files;
                upload.value = '';
                if (file)
                    importSettingFile(file, target, status, update);
            };
            upload.click();
        }));
        if (imagesOnly)
            controls.append(button('Remove image', () => {
                if (!board.draft.pendingFile) update('', false);
            }));
    };
    if (edge) {
        field('label', 'Label');
        for (const [prefix, label] of [['from', 'Start'], ['to', 'End']]) {
            field(prefix + 'Side', label + ' side', ['', 'top', 'right', 'bottom', 'left'], false, {'': 'Automatic', top: 'Top', right: 'Right', bottom: 'Bottom', left: 'Left'});
            field(prefix + 'End', label + ' marker', ['', 'none', 'arrow'], false, {'': 'Automatic', none: 'None', arrow: 'Arrow'});
        }
        field('style', 'Line', ['', 'dashed', 'dotted'], false, {'': 'Solid', dashed: 'Dashed', dotted: 'Dotted'});
    } else if (original.type === 'text' && !settings)
        field('text', 'Text');
    else if (original.type === 'file') {
        attachmentField('file', 'File', 'source', false);
        if (!isEmbedded(original))
            field('subpath', 'Open at heading (optional)');
    } else if (original.type === 'link')
        field('url', 'Web address', null, true);
    else if (original.type === 'heading')
        field('text', 'Heading', null, true);
    else if (original.type === 'todo') {
        field('label', 'Title');
        if (!settings)
            field('items', 'Tasks, one per line');
    } else if (original.type === 'table' && !settings)
        field('table', 'One row per line; separate columns with |');
    else if (original.type === 'swatch' || original.type === 'column')
        field('label', original.type === 'column' ? 'Column name' : 'Name');
    else if (original.type === 'group') {
        field('label', 'Group name');
        attachmentField('background', 'Background image (optional)', 'backgroundSource', true);
        field('backgroundStyle', 'Background fit', ['', 'cover', 'ratio', 'repeat'], false, {'': 'Automatic', cover: 'Fill', ratio: 'Fit', repeat: 'Tile'});
    }
    colorField(original, inputs, optional);
    board.draft = {original, edge, inputs, optional, modified: false};
    const apply = button(title.startsWith('Add ') ? 'Add' : 'Apply', () => board.applyDraft());
    apply.className = 'primary';
    $('buttons').append(apply);
    if (!board.mobile)
        inputs[0]?.[1].focus();
}
// Color as swatches: none, the six canvas colors, or any color from the system picker.
// The value stays a JSON Canvas color ("1"–"6" or "#rrggbb").
function colorField(original, inputs, optional) {
    const box = document.createElement('div');
    box.className = 'colors';
    box.setAttribute('role', 'radiogroup');
    box.setAttribute('aria-label', 'Color');
    const label = document.createElement('span');
    label.textContent = 'Color';
    const value = document.createElement('input');
    value.type = 'hidden';
    value.value = original.color ?? '';
    const custom = document.createElement('input');
    custom.type = 'color';
    custom.setAttribute('aria-label', 'Custom color');
    custom.value = /^#[a-f\d]{6}$/i.test(value.value) ? value.value : '#888888';
    const choices = [['', 'No color'], ...presets.map((hex, i) => [String(i + 1), hex])];
    const buttons = choices.map(([key, hex]) => {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'swatch' + (key ? '' : ' none');
        if (key)
            b.style.background = hex;
        b.setAttribute('aria-label', key ? 'Color ' + key : hex);
        b.onclick = () => choose(key);
        return [key, b];
    });
    const choose = key => {
        value.value = key;
        for (const [k, b] of buttons) {
            b.classList.toggle('chosen', k === key);
            b.setAttribute('aria-checked', String(k === key));
        }
        custom.classList.toggle('chosen', key.startsWith('#'));
        if (board.draft) {
            board.draft.modified = true;
            board.send({op: 'state', dirty: true});
        }
    };
    custom.oninput = () => choose(custom.value);
    box.append(label, ...buttons.map(([, b]) => b), custom);
    $('fields').append(box);
    inputs.push(['color', value, value.value]);
    optional.add('color');
    for (const [k, b] of buttons)
        b.classList.toggle('chosen', k === value.value);
    custom.classList.toggle('chosen', value.value.startsWith('#'));
}
function isEmbedded(n) {
    return n?.type === 'file' && n.source === 'board';
}
// Notebooks stored inside the board open in the notebook editor; Save writes them back.
// (A library tab or window on desktop; on mobile it replaces the board, and Back returns.)
function isEmbeddedNotebook(n) {
    return isEmbedded(n) && n.file.toLowerCase().endsWith('.rmdoc');
}
function isEmbeddedNote(n) {
    return isEmbedded(n) && n.file.startsWith('notes/');
}
function noteHeading(text) {
    const line = String(text || '').split('\n').map(l => l.replace(/^#+\s*/, '').trim()).find(Boolean);
    return (line || 'Note').slice(0, 100);
}
function fileTitle(n) {
    if (isEmbeddedNote(n))
        return noteHeading(board.notes.get(n.file));
    if (isEmbedded(n))
        return n.file.split('/').pop().replace(/^[0-9a-f]{8}-/, '') || 'File';
    return n.file.split('/').pop() || 'File';
}
function title(n) {
    if (n.type === 'file')
        return fileTitle(n);
    return String(n.label || n.url || n.text || n.type).split('\n')[0].slice(0, 100) || n.type;
}
function jump(connect = false, choose = null) {
    menu(connect || choose ? 'Choose a card' : 'Jump to card');
    dialog.classList.add('jump-picker');
    const field = document.createElement('input');
    field.placeholder = 'Find a card or group';
    field.setAttribute('aria-label', field.placeholder);
    if (board.mobile) {
        field.enterKeyHint = 'done';
        field.onkeydown = ev => {
            if (ev.key === 'Enter' && !ev.isComposing) {
                ev.preventDefault();
                field.blur();
            }
        };
    }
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
let vaultPicker = null, nativeVaultPicker = null, listing = 0, chooseAt = null;
function openVaultPicker({choose, imagesOnly = false, opener = null, initial = ''}) {
    if (board.mobile) {
        if (!nativeVaultPicker) {
            const serial = ++listing;
            nativeVaultPicker = {serial, choose, opener, draft: board.draft};
            board.send({op: 'pickVaultFile', serial, imagesOnly, initial});
        }
        return;
    }
    const title = imagesOnly ? 'Choose a background image' : 'Choose a vault file';
    let back;
    if (opener) {
        const fields = [...$('fields').childNodes], buttons = [...$('buttons').childNodes];
        const previous = $('panelTitle').textContent, scroll = $('fields').scrollTop;
        back = () => {
            vaultPicker = null;
            $('panelTitle').textContent = previous;
            $('fields').replaceChildren(...fields);
            $('buttons').replaceChildren(...buttons);
            $('fields').scrollTop = scroll;
            opener.focus({preventScroll: true});
        };
        $('buttons').replaceChildren(button('Cancel', back));
    } else {
        menu(title);
        back = () => dialog.close();
    }
    const confirm = button(imagesOnly ? 'Use image' : 'Use file', () => {
        const path = vaultPicker?.selected;
        if (path) { back(); choose(path); }
    });
    confirm.disabled = true;
    $('buttons').append(confirm);
    vaultPicker = {title, imagesOnly, back, confirm, selected: null};
    browse('');
}
board.vaultFilePicked = (serial, path) => {
    const picker = nativeVaultPicker;
    if (!picker || picker.serial !== serial)
        return;
    nativeVaultPicker = null;
    if (board.draft !== picker.draft)
        return;
    if (path)
        picker.choose(path);
    picker.opener?.focus({preventScroll: true});
};
function browse(path) {
    const serial = ++listing;
    vaultPicker.selected = null;
    vaultPicker.confirm.disabled = true;
    $('panelTitle').textContent = path ? vaultPicker.title + ' · ' + path : vaultPicker.title;
    const fields = $('fields');
    fields.replaceChildren();
    if (path)
        fields.append(button('Parent folder', () => browse(path.split('/').slice(0, -1).join('/'))));
    const list = document.createElement('div');
    list.id = 'filesList';
    list.className = 'items';
    list.textContent = 'Loading files…';
    fields.append(list);
    board.send({op: 'list', path, serial, imagesOnly: vaultPicker.imagesOnly});
}
board.files = (serial, rows) => {
    const list = $('filesList'), picker = vaultPicker;
    if (!picker || !list || serial !== listing)
        return;
    const filter = document.createElement('input');
    filter.placeholder = 'Filter files';
    filter.setAttribute('aria-label', filter.placeholder);
    list.before(filter);
    const fill = () => {
        list.replaceChildren();
        const matches = rows.filter(r => r.name.toLowerCase().includes(filter.value.toLowerCase()));
        if (!matches.slice(0, 250).some(row => row.path === picker.selected)) {
            picker.selected = null;
            picker.confirm.disabled = true;
        }
        for (const r of matches.slice(0, 250)) {
            const row = button((r.directory ? '▸ ' : '') + r.name, () => {
                if (r.directory) {
                    browse(r.path);
                } else {
                    list.querySelector('[aria-pressed="true"]')?.setAttribute('aria-pressed', 'false');
                    picker.selected = r.path;
                    picker.confirm.disabled = false;
                    row.setAttribute('aria-pressed', 'true');
                }
            });
            if (!r.directory)
                row.setAttribute('aria-pressed', String(r.path === picker.selected));
            list.append(row);
        }
        if (matches.length > 250 || !matches.length) {
            const info = document.createElement('small');
            info.textContent = matches.length ? 'Filter to see more files.' :
                picker.imagesOnly ? 'No images here.' : 'No files here.';
            list.append(info);
        }
    };
    filter.oninput = fill;
    fill();
};
function noteEditor(n) {
    menu('Edit note');
    const box = document.createElement('label'), input = document.createElement('textarea');
    box.textContent = 'Note (Markdown)';
    input.value = board.notes.get(n.file) ?? '';
    input.readOnly = !board.model.writable;
    input.style.minHeight = '220px';
    box.append(input);
    $('fields').append(box);
    if (!board.model.writable)
        return;
    const apply = button('Apply', () => {
        board.notes.set(n.file, input.value);
        board.changedNotes.set(n.file, input.value);
        dialog.close();
        board.changed();
    });
    apply.className = 'primary';
    $('buttons').append(apply);
    input.focus();
}
function newNoteName() {
    const random = crypto.getRandomValues(new Uint8Array(6));
    return 'notes/' + [...random].map(b => b.toString(16).padStart(2, '0')).join('') + '.md';
}
function promoteDialog(n) {
    menu('Move to library');
    const note = isEmbeddedNote(n);
    const suggested = note ? noteHeading(board.notes.get(n.file)).replace(/[\\/:*?"<>|]+/g, ' ').trim() + '.md'
                           : fileTitle(n);
    const box = document.createElement('label'), input = document.createElement('input');
    box.textContent = 'Library path';
    input.value = (board.folder ? board.folder + '/' : '') + suggested;
    input.required = true;
    box.append(input);
    const info = document.createElement('small');
    info.textContent = 'The file is copied to this path and the card links to it. Save the board to remove the embedded copy.';
    $('fields').append(box, info);
    const apply = button('Move', () => {
        if (!$('form').reportValidity())
            return;
        const request = {op: 'promote', id: n.id, name: n.file, destination: input.value};
        if (note)
            request.text = board.notes.get(n.file) ?? '';
        board.send(request);
        dialog.close();
        board.tell('Copying to the library…');
    });
    apply.className = 'primary';
    $('buttons').append(apply);
    input.focus();
}
board.promoted = (id, path) => {
    const n = board.model.nodes.get(id);
    board.tell('');
    if (!n)
        return;
    const linked = {...n, file: path};
    delete linked.source;
    board.editRows([[id, linked]]);
    board.pick(id);
};
const MAX_UPLOAD = 64 * 1024 * 1024;
let uploads = 0;
function readUpload(file, loaded, failed) {
    if (file.size > MAX_UPLOAD) {
        failed(file.name + ' is larger than 64 MiB.');
        return;
    }
    const reader = new FileReader();
    reader.onload = () => loaded(String(reader.result).split(',', 2)[1] || '');
    reader.onerror = () => failed(file.name + ' could not be read.');
    reader.readAsDataURL(file);
}
function beginAttachmentImport(status, update, message) {
    const draft = board.draft;
    const serial = ++uploads;
    status.textContent = message;
    draft.pendingFile = {serial, finish(path, embedded, error) {
        draft.pendingFile = null;
        status.textContent = error || '';
        if (path)
            update(path, embedded);
    }};
    return serial;
}
function importSettingFile(file, target, status, update) {
    const draft = board.draft;
    if (!draft || draft.pendingFile)
        return;
    const serial = beginAttachmentImport(status, update, 'Importing ' + file.name + '…');
    readUpload(file, data => {
        if (board.draft === draft)
            board.send({op: 'embed', name: file.name, data, serial, target});
    }, error => board.pickedAttachment(serial, '', false, error));
}
board.pickedAttachment = (serial, path, embedded, error) => {
    const pending = board.draft?.pendingFile;
    if (pending?.serial === serial)
        pending.finish(path, embedded, error);
};
function embedFiles(files, point = board.center()) {
    // Better Canvas boards store the files in themselves; a plain canvas has
    // the host save them in the library's attachment folder ('linked').
    if (!board.model?.writable)
        return;
    let offset = 0;
    for (const file of files) {
        const at = {x: point.x + offset, y: point.y + offset};
        offset += 30;
        readUpload(file, data => board.send({op: 'embed', name: file.name || 'Pasted file',
            data, point: at, serial: ++uploads}), error => board.tell(error));
    }
}
board.embedded = (member, name, point) => {
    board.addNode('file', {file: member, source: 'board'}, point || board.center());
};
board.linked = (file, point) => {
    board.addNode('file', {file}, point || board.center());
};
// Library files dropped on the board (from Files, or copied in from outside):
// one file card each, centred where they were dropped, as one undo step.
// x and y are page coordinates; the host sends them in CSS pixels.
board.dropFiles = (files, x, y) => {
    if (!board.model?.writable || !Array.isArray(files) || !files.length)
        return [];
    const r = canvas.getBoundingClientRect();
    const point = board.world({x: x - r.left, y: y - r.top});
    const rows = files.map((file, index) => {
        const link = typeof file === 'string' ? {file} : {file: file.file, source: 'board'};
        return board.newNode('file', link, {x: point.x + index * 30, y: point.y + index * 30});
    });
    board.editRows(rows.map(n => [n.id, n]));
    board.pick(rows[rows.length - 1].id);
    return rows.map(n => ({id: n.id, x: n.x, y: n.y, width: n.width, height: n.height}));
};
function pasteText(text, point = board.center()) {
    text = text.trim();
    if (!text || !board.model?.writable)
        return;
    if (/^https?:\/\/\S+$/.test(text))
        board.addNode('link', {url: text}, point);
    else
        board.addNode('text', {text}, point);
}
function typing() {
    const el = document.activeElement;
    return dialog.open || ['INPUT', 'TEXTAREA', 'SELECT'].includes(el?.tagName) || el?.isContentEditable;
}
document.addEventListener('paste', ev => {
    if (typing() || !board.model?.writable)
        return;
    const files = [...(ev.clipboardData?.files || [])];
    ev.preventDefault();
    if (files.length)
        embedFiles(files);
    else
        pasteText(ev.clipboardData?.getData('text/plain') || '');
});
canvas.addEventListener('dragover', ev => {
    if (board.model?.writable && ev.dataTransfer?.types.includes('Files'))
        ev.preventDefault();
});
canvas.addEventListener('drop', ev => {
    if (!board.model?.writable || !ev.dataTransfer?.files.length)
        return;
    ev.preventDefault();
    const r = canvas.getBoundingClientRect();
    embedFiles([...ev.dataTransfer.files], board.world({x: ev.clientX - r.left, y: ev.clientY - r.top}));
});
const CARD_TYPES = {
    text: ['Text', {text: ''}], file: ['Library file'],
    link: ['Web link', {url: 'https://'}], group: ['Group', {label: 'Group'}]
};
function addCard(type, point = board.center()) {
    if (!board.model?.writable)
        return;
    if (dialog.open)
        dialog.close();
    if (type === 'file') {
        return openVaultPicker({choose: file => board.addNode('file', {file}, point)});
    }
    if (type === 'note') {
        const file = newNoteName();
        board.notes.set(file, '');
        board.changedNotes.set(file, '');
        return board.addNode('file', {file, source: 'board'}, point);
    }
    if (type === 'upload') {
        if (board.mobile)
            return board.send({op: 'pickAttachment', serial: ++uploads, point});
        chooseAt = point;
        return $('uploadInput').click();
    }
    if (type === 'board')
        return addBoard(point);
    const [label, fields] = CARD_TYPES[type] || [RICH_CARDS[type].label, RICH_CARDS[type].fields];
    if (type === 'link')
        return editFields('Add ' + label.toLowerCase(), board.newNode(type, fields, point), false);
    return board.addNode(type, fields, point);
}
function add(point = board.center()) {
    menu('Add to canvas');
    const types = Object.entries(CARD_TYPES);
    if (board.container)
        types.push(['note', ['Note']], ['upload', ['Upload file']], ['board', ['Board']],
                   ...Object.entries(RICH_CARDS).map(([type, kind]) => [type, [kind.label]]));
    else
        types.push(['upload', ['Upload file']]);
    for (const [type, [label]] of types)
        $('fields').append(button(label, () => addCard(type, point)));
}
$('form').onsubmit = ev => {
    ev.preventDefault();
    if (!vaultPicker)
        board.applyDraft();
};
dialog.addEventListener('cancel', ev => {
    if (vaultPicker && board.draft) {
        ev.preventDefault();
        vaultPicker.back();
    }
});
dialog.addEventListener('close', () => {
    if (dialog.open)
        return;
    board.draft = null;
    vaultPicker = null;
    if (board.model)
        board.changed();
    canvas.focus({preventScroll: true});
});
$('addText').onclick = () => addCard('text');
$('addFile').onclick = () => addCard('file');
$('addLink').onclick = () => addCard('link');
$('addGroup').onclick = () => addCard('group');
$('addNote').onclick = () => addCard('note');
$('addUpload').onclick = () => addCard('upload');
$('addBoard').onclick = () => addCard('board');
for (const type of Object.keys(RICH_CARDS))
    $('add' + type[0].toUpperCase() + type.slice(1)).onclick = () => addCard(type);
$('uploadInput').onchange = ev => {
    embedFiles([...ev.target.files], chooseAt || board.center());
    ev.target.value = '';
};
$('save').onclick = () => board.send({op: 'save'});
$('jump').onclick = () => jump();
$('fit').onclick = () => board.fit();
$('less').onclick = () => board.smooth.zoomOut();
$('more').onclick = () => board.smooth.zoomIn();
$('zoom').onclick = () => board.zoom(1);
$('undo').onclick = () => board.history(false);
$('redo').onclick = () => board.history(true);
window.addEventListener('resize', () => board.draw());
window.addEventListener('logistics-media-appearance', () => board.draw());
// On desktop, extra card types move into Add (+) when the toolbar row fills.
const ADD_PRIORITY = ['addNote', 'addText', 'addUpload', 'addTodo', 'addFile', 'addLink', 'addHeading',
                      'addTable', 'addBoard', 'addColumn', 'addGroup', 'addSwatch'];
const cardGroups = [...$('add').querySelectorAll('.tool-group')].reverse().map(group => {
    const trigger = group.querySelector('.addCategory');
    const items = [...group.querySelectorAll('button[id]:not(#addMore)')];
    const primary = items.find(button => ['addText', 'addFile'].includes(button.id));
    trigger.onclick = () => openCardMenu(items.filter(button => button.classList.contains('ec-action-overflowed'))
        .map(button => ({label: button.getAttribute('aria-label'), glyph: button.querySelector('svg'), run: () => button.click()})), trigger);
    return {items, trigger, primary};
});
// With little vertical space, leave room for the drawing and history controls
// beside the card categories. The dock can still wrap if the safe width runs out.
const shortBoardViewport = matchMedia('(max-height: 430px)');
const landscapeBoardViewport = matchMedia('(orientation: landscape)');
function fitMobileCardActions() {
    const tools = $('tools');
    const style = getComputedStyle(tools);
    const width = tools.clientWidth - parseFloat(style.paddingInlineStart) - parseFloat(style.paddingInlineEnd);
    const mobile = board.mobile && !$('add').hidden;
    const oneRow = mobile && board.container && (shortBoardViewport.matches || landscapeBoardViewport.matches);
    const editingWidth = oneRow ? $('mobileEditingTools').offsetWidth : 0;
    const gap = parseFloat(style.columnGap);
    const cardWidth = editingWidth ? width - editingWidth - gap : width;
    fitActionGroups(cardGroups, mobile ? cardWidth : Infinity, gap, {
        groupAll: oneRow && shortBoardViewport.matches,
    });
}
shortBoardViewport.addEventListener('change', fitMobileCardActions);
landscapeBoardViewport.addEventListener('change', fitMobileCardActions);
// Mobile groups cards and drawing in the dock. Desktop fits one row, with a floating
// drawing bar if the tools do not fit beside the remaining card commands.
function fitTools() {
    const tools = $('tools'), inkTools = $('inkTools'), draw = $('draw');
    const row = draw.parentElement;
    const drawable = !!(board.model?.writable && board.container) && !$('draw').hidden;
    if (drawable) {
        tools.classList.add('inline-ink');
        inkTools.hidden = false;
        if (inkTools.parentElement !== row)
            draw.after(inkTools);
    }
    collapseAddTools();
    if (inkTools.parentElement !== $('context') && (!drawable || (!board.mobile && toolsOverflow()))) {
        tools.classList.remove('inline-ink');
        $('context').append(inkTools);
        collapseAddTools();
    }
    const inline = inkTools.parentElement === row;
    if (!inline)
        inkTools.hidden = !ink.active;
    $('context').hidden = inkTools.hidden || inline;
    inkTools.classList.toggle('inline', inline);
    if (ink.inline !== inline) {
        ink.inline = inline;
        renderToolStates();
    }
    fitMobileCardActions();
}
function toolsOverflow() {
    const tools = $('tools');
    return tools.scrollWidth > tools.clientWidth;
}
function collapseAddTools() {
    const more = $('addMore'), group = $('add');
    more.hidden = true;
    group.classList.remove('compact');
    for (const id of ADD_PRIORITY)
        $(id).classList.remove('overflowed');
    if (board.mobile || group.hidden || !toolsOverflow())
        return;
    more.hidden = false;
    group.classList.add('compact');
    for (const id of [...ADD_PRIORITY].reverse()) {
        if (!toolsOverflow())
            break;
        $(id).classList.add('overflowed');
    }
}
let toolWidth;
new ResizeObserver(([entry]) => {
    if (entry.contentRect.width !== toolWidth) {
        toolWidth = entry.contentRect.width;
        fitTools();
        placeInkPanel();
        placeCardMenu();
    }
}).observe($('tools'));
$('addMore').onclick = () => add();
// Toolbar buttons show only their icon; the label stays as the accessible name.
for (const b of document.querySelectorAll('#tools button, #inkPen, #inkSelect, #inkErase')) {
    const label = b.querySelector('span')?.textContent;
    if (label && !b.hasAttribute('aria-label'))
        b.setAttribute('aria-label', label);
    if (!b.title)
        b.title = label || '';
}
matchMedia('(prefers-color-scheme:dark)').addEventListener('change', () => board.theme());
// The drawing options float over the board: turning Draw on moves neither the board
// nor the trail of parent boards. They sit under the trail only where they would
// cover it. --context-space is their lower edge, for the pen panels and notices.
function placeContext() {
    const bar = $('context'), trail = $('trail'), notice = $('notice');
    const beside = (a, b) => {
        const r = a.getBoundingClientRect(), s = b.getBoundingClientRect();
        return r.left < s.right + 6 && s.left < r.right + 6;
    };
    bar.style.top = '';
    if (!bar.hidden && !trail.hidden && beside(bar, trail))
        bar.style.top = trail.offsetTop + trail.offsetHeight + 6 + 'px';
    const below = bar.hidden ? 0 : bar.offsetTop + bar.offsetHeight;
    $('stage').style.setProperty('--context-space', below + 'px');
    placeInkPanel();
    // Notices go under the trail, and under the options where those would cover them.
    const top = trail.hidden ? 8 : trail.offsetTop + trail.offsetHeight + 6;
    notice.style.top = top + 'px';
    if (below && notice.textContent && beside(notice, bar) && top < below + 4)
        notice.style.top = below + 4 + 'px';
}
new ResizeObserver(placeContext).observe($('context'));
new ResizeObserver(placeContext).observe($('trail'));
new ResizeObserver(() => { placeContext(); board.draw(); }).observe($('stage'));
new ResizeObserver(placeContext).observe($('notice'));

// A page picture on paper; dark paper turns white black and black text white.
function paperPage(img, dark) {
    const surface = document.createElement('canvas');
    surface.width = img.naturalWidth || img.width;
    surface.height = img.naturalHeight || img.height;
    const c = surface.getContext('2d');
    c.fillStyle = 'white';
    c.fillRect(0, 0, surface.width, surface.height);
    c.drawImage(img, 0, 0, surface.width, surface.height);
    if (dark) {
        c.globalCompositeOperation = 'difference';
        c.fillRect(0, 0, surface.width, surface.height);
    }
    return surface;
}

// Whether a CSS color is dark enough that ink should switch to its dark-paper colors.
function isDark(color) {
    const probe = document.createElement('canvas').getContext('2d');
    probe.fillStyle = color || '#fff';
    const hex = probe.fillStyle;
    if (!hex.startsWith('#'))
        return false;
    const [r, g, b] = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
    return .2126 * r + .7152 * g + .0722 * b < 128;
}

// Sub-boards are separate .bettercanvas files linked from a file card.
function isBoardCard(n) {
    return n?.type === 'file' && !isEmbedded(n) && /\.bettercanvas$/i.test(n.file || '');
}
function boardTitle(n, preview) {
    const name = fileTitle(n).replace(/\.bettercanvas$/i, '');
    return preview?.caption ? name + '  ·  ' + preview.caption : name;
}
function addBoard(point) {
    board.tell('Creating a board…');
    board.send({op: 'newBoard', point: point || board.center()});
}
board.boardCreated = (point, path) => {
    const p = point || board.center(), id = board.model.freshId();
    board.tell('');
    board.editRows([[id, {id, type: 'file', file: path, x: Math.round(p.x - 130), y: Math.round(p.y - 90),
                          width: 260, height: 180}]]);
    board.pick(id);
};
// Breadcrumb: the parent boards above this one. Each opens like a card would.
function showTrail(trail) {
    const nav = $('trail');
    nav.replaceChildren();
    nav.hidden = trail.length < 2;
    trail.forEach((step, i) => {
        if (i)
            nav.append(Object.assign(document.createElement('span'), {textContent: '›', ariaHidden: 'true'}));
        if (i === trail.length - 1) {
            const here = Object.assign(document.createElement('span'), {textContent: step.title});
            here.setAttribute('aria-current', 'page');
            nav.append(here);
        } else
            nav.append(button(step.title, () => board.send({op: 'open', name: step.path, subpath: ''})));
    });
}
// A small picture of the whole board, stored in the package for parent board cards.
function boardThumbnail() {
    const surface = document.createElement('canvas');
    surface.width = 320;
    surface.height = 200;
    const b = bounds(board.model.rows.nodes) || {left: 0, top: 0, width: 320, height: 200};
    const z = Math.min(2, 296 / Math.max(1, b.width), 176 / Math.max(1, b.height));
    const camera = {z, x: 160 - (b.left + b.width / 2) * z, y: 100 - (b.top + b.height / 2) * z};
    const view = Object.create(board, {
        surface: {value: surface}, camera: {value: camera}, selected: {value: new Set()},
        marquee: {value: null}, edge: {value: null}, previewBudget: {value: 0, writable: true},
    });
    paint(view);
    return surface.toDataURL('image/png');
}
