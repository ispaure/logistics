"""Shared browser-worker runtime. Only structured messages reach native code.

The worker runs ``dataviewjs`` blocks against a read-only ``dv`` object (pages
as data arrays, links, display helpers) and renders ``dataview`` query results
that the host evaluates. Desktop and mobile load the same script.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json

from .blocks import MAX_OUTPUT

SCRIPT = r'''
(() => {
    window.logisticsDataView?.stop();
    const scripts = DATAVIEW_SCRIPTS;
    const state = {requests: [], results: [], done: false};
    function workerMain() {
        let serial = 0, pending = new Map(), emitted = 0;
        const text = value => value == null ? '' : typeof value === 'object' ? JSON.stringify(value) : String(value);
        const literal = value => text(value).replace(/\\/g, '\\\\').replace(/[\x00-\x1f]/g, ' ')
            .replace(/[|`*_{}\[\]<>()#!+\-.]/g, '\\$&');
        function read(kind, path, origin, metadata = false, query = undefined) {
            if (pending.size >= 128) throw Error('Too many pending data view reads.');
            return new Promise((resolve, reject) => {
                const id = ++serial;
                pending.set(id, {resolve, reject});
                postMessage({type: 'read', id, kind, path, origin, metadata, query});
            });
        }
        const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor;
        async function execute(code, dv, app, input) {
            return await new AsyncFunction('dv', 'dataview', 'app', 'input', code)(dv, dv, app, input);
        }

        // Values ---------------------------------------------------------------------------
        class Link {
            constructor(path, display, embed = false, subpath) {
                this.path = path;
                this.display = display == null ? undefined : String(display);
                this.embed = !!embed;
                this.subpath = subpath == null ? undefined : String(subpath);
                this.type = this.subpath ? 'header' : 'file';
            }
            fileName() { return this.path.split('/').pop().replace(/\.(md|markdown)$/i, ''); }
            withDisplay(display) { return new Link(this.path, display, this.embed, this.subpath); }
            withPath(path) { return new Link(path, this.display, this.embed, this.subpath); }
            withHeader(header) { return new Link(this.path, this.display, this.embed, header); }
            toEmbed() { return new Link(this.path, this.display, true, this.subpath); }
            fromEmbed() { return new Link(this.path, this.display, false, this.subpath); }
            equals(other) { return other instanceof Link && linkKey(this) === linkKey(other); }
            markdown() {
                return (this.embed ? '!' : '') + '[[' + this.path + (this.subpath ? '#' + this.subpath : '')
                    + (this.display ? '|' + this.display : '') + ']]';
            }
            obsidianLink() { return this.markdown(); }
            toString() { return this.markdown(); }
            toObject() { return {path: this.path, display: this.display, embed: this.embed, subpath: this.subpath, type: this.type}; }
            toJSON() { return this.toObject(); }
        }
        const linkKey = link => link.path.replace(/\.(md|markdown)$/i, '').toLowerCase() + '#' + (link.subpath || '');
        const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September',
            'October', 'November', 'December'];
        function formatDate(date) {
            const day = MONTHS[date.getMonth()] + ' ' + String(date.getDate()).padStart(2, '0') + ', ' + date.getFullYear();
            if (!date.getHours() && !date.getMinutes() && !date.getSeconds()) return day;
            const hour = date.getHours() % 12 || 12;
            return hour + ':' + String(date.getMinutes()).padStart(2, '0') + ' ' + (date.getHours() < 12 ? 'AM' : 'PM') + ' - ' + day;
        }
        function decode(value, depth = 0) {
            if (depth > 32 || value == null || typeof value !== 'object') return value;
            if (Array.isArray(value)) return value.map(item => decode(item, depth + 1));
            if (typeof value.$link === 'string') return new Link(value.$link, value.display, value.embed, value.subpath);
            if (typeof value.$date === 'string')
                return new Date(value.$date.length === 10 ? value.$date + 'T00:00:00' : value.$date);
            const result = {};
            for (const [key, item] of Object.entries(value)) result[key] = decode(item, depth + 1);
            return result;
        }
        const TYPE_ORDER = ['null', 'boolean', 'number', 'string', 'date', 'duration', 'link', 'array', 'object', 'function'];
        function typeOf(value) {
            if (value == null) return 'null';
            if (typeof value === 'boolean' || typeof value === 'number' || typeof value === 'string') return typeof value;
            if (value instanceof Date) return 'date';
            if (value instanceof Link) return 'link';
            if (Array.isArray(value) || isDataArray(value)) return 'array';
            if (typeof value === 'function') return 'function';
            return 'object';
        }
        function compare(a, b) {
            const left = typeOf(a), right = typeOf(b);
            if (left !== right) return Math.sign(TYPE_ORDER.indexOf(left) - TYPE_ORDER.indexOf(right));
            switch (left) {
                case 'boolean': case 'number': return a === b ? 0 : a < b ? -1 : a > b ? 1 : 0;
                case 'string': return a.localeCompare(b);
                case 'date': return Math.sign(a.getTime() - b.getTime());
                case 'link': return linkKey(a).localeCompare(linkKey(b));
                case 'array': {
                    const x = Array.from(a), y = Array.from(b);
                    for (let i = 0; i < Math.min(x.length, y.length); i++) {
                        const result = compare(x[i], y[i]);
                        if (result) return result;
                    }
                    return x.length - y.length;
                }
                case 'object': return text(a).localeCompare(text(b));
                default: return 0;
            }
        }
        const equal = (a, b) => compare(a, b) === 0;

        // Data arrays: Dataview's chainable, swizzling array API ------------------------------
        const DATA_ARRAY = Symbol('data array');
        const isDataArray = value => !!(value && typeof value === 'object' && value[DATA_ARRAY] === true);
        function toArray(value) {
            if (isDataArray(value)) return value.array();
            if (Array.isArray(value)) return value;
            if (value == null) return [];
            if (typeof value !== 'string' && typeof value[Symbol.iterator] === 'function') return Array.from(value);
            return [value];
        }
        const INDEX = /^(?:0|[1-9]\d*)$/;
        const PASSIVE = new Set(['then', 'catch', 'finally', 'toJSON', 'constructor', 'asymmetricMatch', '$$typeof']);
        function sortValues(values, key, direction, comparator) {
            const keyOf = typeof key === 'function' ? key : value => value;
            const order = String(direction ?? 'asc').toLowerCase().startsWith('desc') ? -1 : 1;
            const compareKeys = comparator ?? compare;
            const decorated = values.map((value, index) => [keyOf(value), value, index]);
            decorated.sort((a, b) => order * compareKeys(a[0], b[0]) || a[2] - b[2]);
            values.splice(0, values.length, ...decorated.map(entry => entry[1]));
            return values;
        }
        function dataArray(raw) {
            const values = Array.isArray(raw) ? raw : toArray(raw);
            const swizzle = key => {
                const result = [];
                for (const value of values) {
                    const item = value == null ? undefined : value[key];
                    if (item == null) continue;
                    if (Array.isArray(item) || isDataArray(item)) for (const child of item) result.push(child);
                    else result.push(item);
                }
                return dataArray(result);
            };
            const methods = {
                [DATA_ARRAY]: true,
                get values() { return values; },
                get length() { return values.length; },
                where: predicate => dataArray(values.filter(predicate)),
                filter: predicate => dataArray(values.filter(predicate)),
                map: mapper => dataArray(values.map(mapper)),
                flatMap: mapper => dataArray(values.flatMap((value, index, array) => {
                    const result = mapper(value, index, array);
                    return isDataArray(result) ? result.array() : result;
                })),
                mutate: mutator => { values.forEach(mutator); return proxy; },
                limit: count => dataArray(values.slice(0, count)),
                slice: (start, end) => dataArray(values.slice(start, end)),
                concat: other => dataArray(values.concat(toArray(other))),
                indexOf: (element, from) => {
                    for (let index = from ?? 0; index < values.length; index++)
                        if (equal(values[index], element)) return index;
                    return -1;
                },
                find: predicate => values.find(predicate),
                findIndex: (predicate, from) => {
                    for (let index = from ?? 0; index < values.length; index++)
                        if (predicate(values[index], index, values)) return index;
                    return -1;
                },
                includes: element => values.some(value => equal(value, element)),
                join: separator => values.map(value => value instanceof Link ? value.markdown() : text(value)).join(separator ?? ', '),
                sort: (key, direction, comparator) => dataArray(sortValues(values.slice(), key, direction, comparator)),
                sortInPlace: (key, direction, comparator) => { sortValues(values, key, direction, comparator); return proxy; },
                groupBy: (key, comparator) => {
                    const keyOf = typeof key === 'function' ? key : value => value;
                    const compareKeys = comparator ?? compare;
                    const decorated = values.map((value, index) => [keyOf(value), value, index])
                        .sort((a, b) => compareKeys(a[0], b[0]) || a[2] - b[2]);
                    const groups = [];
                    for (const [groupKey, value] of decorated) {
                        const last = groups[groups.length - 1];
                        if (last && compareKeys(last.key, groupKey) === 0) last.rows.push(value);
                        else groups.push({key: groupKey, rows: [value]});
                    }
                    return dataArray(groups.map(group => ({key: group.key, rows: dataArray(group.rows)})));
                },
                distinct: (key, comparator) => {
                    const keyOf = typeof key === 'function' ? key : value => value;
                    const compareKeys = comparator ?? compare;
                    const simple = new Set(), others = [], result = [];
                    for (const value of values) {
                        const distinctKey = keyOf(value);
                        if (!comparator && (typeof distinctKey !== 'object' || distinctKey === null)) {
                            const token = typeof distinctKey + ':' + String(distinctKey);
                            if (simple.has(token)) continue;
                            simple.add(token);
                        } else {
                            if (others.some(seen => compareKeys(seen, distinctKey) === 0)) continue;
                            others.push(distinctKey);
                        }
                        result.push(value);
                    }
                    return dataArray(result);
                },
                every: predicate => values.every(predicate),
                some: predicate => values.some(predicate),
                none: predicate => !values.some(predicate),
                first: () => values[0],
                last: () => values[values.length - 1],
                to: key => swizzle(key),
                into: key => {
                    const result = [];
                    for (const value of values) {
                        const item = value == null ? undefined : value[key];
                        if (item == null) continue;
                        if (Array.isArray(item) || isDataArray(item)) for (const child of item) result.push(child);
                        else result.push(item);
                    }
                    return dataArray(result.flatMap(item => Array.isArray(item) || isDataArray(item) ? Array.from(item) : [item]));
                },
                forEach: callback => values.forEach(callback),
                array: () => values.slice(),
                toJSON: () => values,
                toString: () => values.map(value => value instanceof Link ? value.markdown() : text(value)).join(', '),
                [Symbol.iterator]: () => values[Symbol.iterator](),
            };
            const proxy = new Proxy(methods, {
                get(target, key, receiver) {
                    if (typeof key === 'symbol' || key in target) return Reflect.get(target, key, receiver);
                    if (INDEX.test(key)) return values[Number(key)];
                    if (PASSIVE.has(key)) return undefined;
                    return swizzle(key);
                },
                set(target, key, value) {
                    if (typeof key === 'string' && INDEX.test(key)) { values[Number(key)] = value; return true; }
                    return false;
                },
                has(target, key) {
                    return key in target || (typeof key === 'string' && INDEX.test(key) && Number(key) < values.length);
                }
            });
            return proxy;
        }

        // Pages -----------------------------------------------------------------------------
        // The first index has names, folders and sizes only. Reading a property, tag or link
        // marks the block to run again once the host has sent every page's metadata.
        const CONTENT_FILE_KEYS = ['tags', 'etags', 'inlinks', 'outlinks', 'frontmatter', 'aliases', 'day',
            'ctime', 'mtime', 'cday', 'mday', 'starred', 'tasks', 'lists'];
        let contentWanted = false;
        class ContentNeeded extends Error {}
        function needContent() {
            contentWanted = true;
            throw new ContentNeeded('Note metadata is still loading.');
        }
        function fileFields(row) {
            const path = row.file.path;
            return {path, name: row.file.name, folder: row.file.folder, ext: path.split('.').pop(),
                link: new Link(path), size: row.file.size};
        }
        function lightPage(row) {
            const file = fileFields(row);
            for (const key of CONTENT_FILE_KEYS) Object.defineProperty(file, key, {get: needContent, enumerable: true});
            return new Proxy({file}, {
                get(target, key, receiver) {
                    if (typeof key === 'symbol' || key in target || PASSIVE.has(key)) return Reflect.get(target, key, receiver);
                    needContent();
                },
                has(target, key) {
                    if (typeof key === 'symbol' || key in target) return key in target;
                    needContent();
                },
                ownKeys() { needContent(); },
                getOwnPropertyDescriptor(target, key) {
                    if (typeof key === 'symbol' || key in target) return Reflect.getOwnPropertyDescriptor(target, key);
                    needContent();
                }
            });
        }
        function fullPage(row) {
            const page = decode(row);
            page.file = Object.assign(fileFields(row), page.file, {link: new Link(row.file.path)});
            return page;
        }
        function library(index) {
            const make = index.content ? fullPage : lightPage;
            const pages = index.pages.map(make);
            const byPath = new Map(pages.map((page, position) => [index.pages[position].file.path, page]));
            const current = byPath.get(index.current.file.path) ?? make(index.current);
            const folder = index.current.file.folder;
            const names = new Map();
            for (const row of index.pages) {
                const parts = row.file.path.replace(/\.(md|markdown)$/i, '').split('/');
                for (let start = 0; start < parts.length; start++) {
                    const key = parts.slice(start).join('/').toLowerCase();
                    if (!names.has(key)) names.set(key, []);
                    names.get(key).push(row.file.path);
                }
            }
            function resolve(target) {
                if (target instanceof Link) target = target.path;
                if (target && typeof target === 'object' && typeof target.path === 'string') target = target.path;
                if (typeof target !== 'string') return undefined;
                target = target.trim();
                const wiki = /^!?\[\[([^\]|#]*)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]$/.exec(target);
                if (wiki) target = wiki[1];
                target = target.split('#')[0].trim().replace(/^\/+/, '');
                if (!target) return index.current.file.path;
                const candidates = [target, target + '.md', target + '.markdown'];
                if (folder) candidates.push(...candidates.slice(0, 3).map(name => folder + '/' + name));
                for (const candidate of candidates) if (byPath.has(candidate)) return candidate;
                const matches = names.get(target.replace(/\.(md|markdown)$/i, '').toLowerCase()) ?? [];
                return matches.slice().sort((a, b) => a.split('/').length - b.split('/').length || a.localeCompare(b))[0];
            }
            return {pages, byPath, current, folder, resolve, content: !!index.content, rows: index.pages,
                page: target => byPath.get(resolve(target))};
        }
        function selectPages(library, source) {
            if (source == null || source === '') return library.pages.slice();
            if (typeof source !== 'string') throw Error('Unsupported Dataview page source.');
            const pattern = /\s*(?:("[^"\x00-\x1f]*")|(\[\[[^\[\]]*\]\])|(#[^\s#()"\[\]]+)|(outgoing)\s*\(|\b(and|or)\b|([()\-!]))/iy;
            const tokens = [];
            pattern.lastIndex = 0;
            while (pattern.lastIndex < source.length) {
                const start = pattern.lastIndex;
                const match = pattern.exec(source);
                if (!match) {
                    if (!source.slice(start).trim()) break;
                    throw Error('Unsupported Dataview page source: use "folder", #tag or [[link]].');
                }
                const [, folder, link, tag, outgoing, word, symbol] = match;
                tokens.push(folder ? {folder: folder.slice(1, -1)} : link ? {link} : tag ? {tag}
                    : outgoing ? {outgoing: true} : word ? {word: word.toLowerCase()} : {symbol});
            }
            let position = 0;
            const all = () => new Set(library.pages.map(page => page.file.path));
            const peek = () => tokens[position];
            function union() {
                let result = intersection();
                while (peek()?.word === 'or') { position++; for (const path of intersection()) result.add(path); }
                return result;
            }
            function intersection() {
                let result = negation();
                while (peek()?.word === 'and') {
                    position++;
                    const other = negation();
                    result = new Set([...result].filter(path => other.has(path)));
                }
                return result;
            }
            function negation() {
                if (peek()?.symbol === '-' || peek()?.symbol === '!') {
                    position++;
                    const excluded = negation();
                    return new Set([...all()].filter(path => !excluded.has(path)));
                }
                return atom();
            }
            function linked(token, outgoing) {
                if (!library.content) needContent();
                const page = library.page(token.link);
                if (!page) return new Set();
                const links = toArray(outgoing ? page.file.outlinks : page.file.inlinks);
                const known = all();
                return new Set(links.map(link => link.path).filter(path => known.has(path)));
            }
            function atom() {
                const token = tokens[position++];
                if (!token) throw Error('Unsupported Dataview page source: incomplete source.');
                if (token.symbol === '(') {
                    const result = union();
                    if (tokens[position++]?.symbol !== ')') throw Error('Unsupported Dataview page source: missing ")".');
                    return result;
                }
                if (token.folder !== undefined) {
                    const folder = token.folder.trim().replace(/\/+$/, '');
                    if (folder.startsWith('/') || folder.includes('\\') || folder.split('/').some(part => part.startsWith('.')))
                        throw Error('Data view page sources require library folder paths.');
                    // A folder selects its tree; otherwise the path names one note.
                    const paths = library.pages.map(page => page.file.path);
                    const tree = paths.filter(path => !folder || path.startsWith(folder + '/'));
                    return new Set(tree.length ? tree : paths.filter(path =>
                        [folder, folder + '.md', folder + '.markdown'].includes(path)));
                }
                if (token.tag) {
                    if (!library.content) needContent();
                    const wanted = token.tag.toLowerCase();
                    return new Set(library.pages.filter(page => toArray(page.file.tags)
                        .some(tag => String(tag).toLowerCase() === wanted)).map(page => page.file.path));
                }
                if (token.link) return linked(token, false);
                if (token.outgoing) {
                    const target = tokens[position++];
                    if (!target?.link || tokens[position++]?.symbol !== ')')
                        throw Error('Unsupported Dataview page source: use outgoing([[link]]).');
                    return linked(target, true);
                }
                throw Error('Unsupported Dataview page source: use "folder", #tag or [[link]].');
            }
            const selected = union();
            if (position < tokens.length) throw Error('Unsupported Dataview page source: unexpected text.');
            return library.pages.filter(page => selected.has(page.file.path));
        }
        function toDate(library, value) {
            if (value instanceof Date) return value;
            if (value instanceof Link) return library.page(value)?.file?.day ?? null;
            if (typeof value !== 'string') return null;
            const word = value.trim().toLowerCase();
            const now = new Date();
            const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
            if (word === 'now') return now;
            if (word === 'today') return today;
            if (word === 'tomorrow') return new Date(today.getFullYear(), today.getMonth(), today.getDate() + 1);
            if (word === 'yesterday') return new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1);
            const match = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?)?/.exec(value.trim());
            if (!match) return null;
            const date = new Date(value.trim().length === 10 ? value.trim() + 'T00:00:00' : value.trim());
            return Number.isNaN(date.getTime()) ? null : date;
        }

        function vaultView(index) {
            const root = {path: '/', name: '/', children: []};
            Object.defineProperty(root, 'parent', {value: null});
            const folders = new Map([['', root]]), files = [], markdown = [];
            const notes = new Set(index.pages.map(page => page.file.path));
            for (const entry of index.entries) {
                const slash = entry.path.lastIndexOf('/');
                const name = entry.path.slice(slash + 1);
                const parent = folders.get(entry.path.slice(0, Math.max(0, slash)));
                const item = {path: entry.path, name};
                Object.defineProperty(item, 'parent', {value: parent});
                if (entry.directory) {
                    item.children = [];
                    folders.set(item.path, item);
                } else {
                    const dot = name.lastIndexOf('.');
                    item.basename = dot > 0 ? name.slice(0, dot) : name;
                    item.extension = dot > 0 ? name.slice(dot + 1) : '';
                    item.stat = Object.freeze({size: entry.size});
                    files.push(item);
                    if (notes.has(item.path)) markdown.push(item);
                }
                Object.freeze(item);
                parent.children.push(item);
            }
            for (const folder of folders.values()) Object.freeze(folder.children);
            Object.freeze(root);
            return Object.freeze({getFiles: () => files.slice(), getMarkdownFiles: () => markdown.slice(),
                                  getRoot: () => root});
        }

        async function run(scripts) {
            const results = [];
            let index;
            try { index = await read('vault'); }
            catch (error) {
                postMessage({type: 'done', results: scripts.map(() => 'Data view error: ' + literal(error.message))});
                return;
            }
            let pages = library(index);
            const app = {vault: vaultView(index)};
            async function block(source, language) {
                let output = [], depth = 0, nodes = 0, written = 0;
                const cell = value => {
                    if (value instanceof Link)
                        return anchor(value.path, literal(value.display ?? value.fileName()), value.subpath);
                    if (Array.isArray(value) || isDataArray(value)) return Array.from(value, cell).join(', ');
                    if (value instanceof Date) return literal(formatDate(value));
                    if (typeof value === 'string') return linkedText(value);
                    return literal(value);
                };
                function linkedText(value) {
                    // Concatenating a Link with text produces [[path|label]].
                    // Resolve those references and escape every surrounding character normally.
                    let result = '', offset = 0;
                    for (const match of value.matchAll(/(?<![\\!])\[\[([^\[\]|#]*)(?:#([^\[\]|]+))?(?:\|([^\[\]]*))?\]\]/g)) {
                        const [, name, section, label] = match;
                        if (!name.trim() && !section) continue;
                        const path = pages.resolve(name);
                        if (!path) continue;
                        result += literal(value.slice(offset, match.index));
                        result += anchor(path, literal(label || new Link(path).fileName()), section);
                        offset = match.index + match[0].length;
                    }
                    return result + literal(value.slice(offset));
                }
                function anchor(path, content, section) {
                    // Only library paths become links. Authored HTML remains literal.
                    if (!path || /[\\\x00-\x1f]/.test(path) || /^(?:\/|[a-z][a-z0-9+.-]*:)/i.test(path)
                            || path.split('/').some(part => part.startsWith('.')))
                        throw Error('Data view links require paths inside this Notes Library.');
                    const base = index.current.file.folder.split('/').filter(Boolean);
                    const parts = path.split('/');
                    while (base.length && parts.length && base[0] === parts[0]) { base.shift(); parts.shift(); }
                    const target = [...base.map(() => '..'), ...parts].map(encodeURIComponent).join('/');
                    return '[' + content + '](<' + target + (section ? '#' + encodeURIComponent(section) : '') + '>)';
                }
                function emit(value) {
                    written += value.length;
                    if (emitted + written > 524288) throw Error('Data view output exceeds its limit.');
                    api.container.children.push(value);
                }
                const TAGS = ['ul', 'ol', 'li', 'a', 'p', 'span', 'div', 'strong', 'b', 'em', 'i',
                    'h1', 'h2', 'h3', 'h4', 'h5', 'h6'];
                // A small detached element tree: scripts never receive the browser DOM.
                function element(tag, options = {}, parent = null) {
                    if (!TAGS.includes(tag)) throw Error('Unsupported data view element: ' + tag);
                    if (++nodes > 10000) throw Error('Data view elements exceed 10,000.');
                    const node = {tag, children: [], dataset: {},
                        _text: text(options.text), className: text(options.cls), href: text(options.href),
                        get textContent() { return this._text + this.children.map(child =>
                            typeof child === 'string' ? child : child.textContent).join(''); },
                        set textContent(value) { this._text = text(value); this.children.length = 0; },
                        createEl: (name, opts) => element(name, opts, node),
                        remove: () => {
                            const siblings = parent ? parent.children : output;
                            const position = siblings.indexOf(node);
                            if (position >= 0) siblings.splice(position, 1);
                        }};
                    if (parent) parent.children.push(node);
                    else output.push(node);
                    return node;
                }
                function render(node, indent = 0, marker = '- ') {
                    if (typeof node === 'string') return node;
                    const content = literal(node._text);
                    if (node.tag === 'ul' || node.tag === 'ol')
                        return node.children.map((child, index) => render(child, indent,
                            node.tag === 'ol' ? (index + 1) + '. ' : '- ')).join('') + (indent ? '' : '\n');
                    if (node.tag === 'li') {
                        const inline = node.children.filter(child => !['ul', 'ol'].includes(child.tag));
                        const nested = node.children.filter(child => ['ul', 'ol'].includes(child.tag));
                        return ' '.repeat(indent) + marker + content + inline.map(child => render(child, indent)).join('')
                            + '\n' + nested.map(child => render(child, indent + 4)).join('');
                    }
                    const children = node.children.map(child => render(child, indent)).join('');
                    if (node.tag === 'a')
                        return anchor(node.dataset.href || node.href, content + children);
                    if (/^h[1-6]$/.test(node.tag)) return '#'.repeat(Number(node.tag[1])) + ' ' + content + children + '\n\n';
                    if (node.tag === 'strong' || node.tag === 'b') return content || children ? '**' + content + children + '**' : '';
                    if (node.tag === 'em' || node.tag === 'i') return content || children ? '*' + content + children + '*' : '';
                    return content + children + (['p', 'div'].includes(node.tag) ? '\n\n' : '');
                }
                function list(values) {
                    return Array.from(values, value => '- ' + cell(value)).join('\n') + '\n\n';
                }
                function table(headers, rows) {
                    const head = Array.from(headers);
                    if (!head.length) throw Error('A table needs at least one column.');
                    const line = cells => '| ' + cells.map(cell).join(' | ') + ' |';
                    return [line(head), '| ' + head.map(() => '---').join(' | ') + ' |',
                        ...Array.from(rows, row => line(Array.from(row)))].join('\n') + '\n\n';
                }
                function queryItems(items, indent) {
                    return items.map(item => {
                        const identity = 'id' in item ? cell(decode(item.id)) : '';
                        const value = 'value' in item ? cell(decode(item.value)) : '';
                        return ' '.repeat(indent) + '- ' + (identity && 'value' in item ? identity + ': ' + value : identity || value)
                            + '\n' + (Array.isArray(item.children) ? queryItems(item.children, indent + 4) : '');
                    }).join('');
                }
                function queryMarkdown(result) {
                    if (result?.type === 'list')
                        return result.items.length ? queryItems(result.items, 0) + '\n' : literal('No results to show.') + '\n\n';
                    if (result?.type === 'table')
                        return result.rows.length ? table(result.headers, result.rows.map(row => row.map(value => decode(value))))
                            : literal('No results to show.') + '\n\n';
                    throw Error('Invalid data view query result.');
                }
                const query = source => {
                    if (typeof source !== 'string') throw Error('Data view queries must be text.');
                    return read('query', undefined, undefined, false, source);
                };
                const api = {
                    app,
                    fileLink: (path, embed = false, display) => {
                        if (path instanceof Link) path = path.path;
                        if (typeof path !== 'string') throw Error('dv.fileLink expects a library path.');
                        return new Link(path, display == null ? undefined : text(display), embed);
                    },
                    sectionLink: (path, section, embed = false, display) =>
                        new Link(String(path), display == null ? undefined : text(display), embed, text(section)),
                    blockLink: (path, block, embed = false, display) =>
                        new Link(String(path), display == null ? undefined : text(display), embed, '^' + text(block)),
                    current: () => pages.current,
                    page: path => pages.page(path),
                    pages: source => dataArray(selectPages(pages, source)),
                    pagePaths: source => dataArray(selectPages(pages, source).map(page => page.file.path)),
                    array: value => isDataArray(value) ? value : dataArray(toArray(value)),
                    isArray: value => Array.isArray(value) || isDataArray(value),
                    compare,
                    equal,
                    date: value => toDate(pages, value),
                    container: element('div'),
                    io: {load: async (path, origin) => (await read('load', path, origin)) ?? undefined},
                    paragraph: value => emit(cell(value) + '\n\n'),
                    span: value => emit(cell(value)),
                    el: (tag, value, options = {}) => {
                        const node = element(tag, {cls: options?.cls}, api.container);
                        if (value instanceof Link) node.createEl('a', {text: value.display ?? value.fileName(), href: value.path});
                        else node._text = Array.isArray(value) || isDataArray(value) || value instanceof Date ? '' : text(value);
                        if (Array.isArray(value) || isDataArray(value) || value instanceof Date)
                            node.children.push(cell(value));
                        return node;
                    },
                    header: (level, value) => {
                        if (!Number.isInteger(level) || level < 1 || level > 6) throw Error('Heading level must be 1–6.');
                        emit('#'.repeat(level) + ' ' + cell(value) + '\n\n');
                    },
                    list: values => emit(list(values)),
                    table: (headers, rows) => emit(table(headers, rows)),
                    execute: async source => emit(queryMarkdown(await query(source))),
                    query: async source => {
                        try { return {successful: true, value: decode(await query(source))}; }
                        catch (error) { return {successful: false, error: String(error?.message || error)}; }
                    },
                    tryQuery: async source => decode(await query(source)),
                    view: async (path, input) => {
                        if (++depth > 16) { --depth; throw Error('Custom view nesting exceeds 16.'); }
                        try { const file = await read('view', path); await execute(file.code, dv, app, input); }
                        finally { --depth; }
                    }
                };
                // Unknown API calls fail visibly rather than silently producing empty data.
                const dv = new Proxy(api, {get(target, key) {
                    if (!(key in target)) throw Error('Unsupported Dataview API: dv.' + String(key));
                    return target[key];
                }});
                try {
                    if (language === 'dataview') emit(queryMarkdown(await query(source)));
                    else await execute(source, dv, app);
                    output = output.map(value => render(value));
                }
                catch (error) {
                    output = ['Data view error: ' + literal(error?.message || error) + '\n'];
                }
                return output.join('');
            }
            for (const {language, source} of scripts) {
                let result;
                for (;;) {
                    contentWanted = false;
                    result = await block(source, language);
                    if (contentWanted && !pages.content) {
                        try { index = await read('pages'); pages = library(index); continue; }
                        catch (error) { result = 'Data view error: ' + literal(error?.message || error) + '\n'; }
                    }
                    break;
                }
                emitted += result.length;
                if (emitted > 524288) result = 'Data view error: Data view output exceeds its limit.\n';
                results.push(result);
            }
            postMessage({type: 'done', results});
        }
        onmessage = event => {
            const message = event.data;
            if (message.type === 'start') { run(message.scripts); return; }
            const request = pending.get(message.id);
            if (!request) return;
            pending.delete(message.id);
            if (message.error) request.reject(Error(message.error));
            else request.resolve(message.value);
        };
    }
    const url = URL.createObjectURL(new Blob(['(' + workerMain.toString() + ')()'], {type: 'text/javascript'}));
    let worker;
    try { worker = new Worker(url); }
    catch (error) {
        URL.revokeObjectURL(url);
        window.logisticsDataView = {
            poll: () => JSON.stringify({requests: [], done: true,
                results: scripts.map(() => 'Data view error: JavaScript workers are unavailable.')}),
            stop: () => {}, reply: () => {}
        };
        return;
    }
    URL.revokeObjectURL(url);
    let timer;
    function finish(results) {
        if (state.done) return;
        clearTimeout(timer);
        worker.terminate();
        state.results = results;
        state.requests = [];
        state.done = true;
    }
    worker.onmessage = event => {
        const message = event.data;
        if (message.type === 'read') state.requests.push(message);
        else if (message.type === 'done') finish(message.results);
    };
    worker.onerror = () => finish(scripts.map(() => 'Data view error: JavaScript worker failed.'));
    timer = setTimeout(() => finish(scripts.map(() => 'Data view error: execution exceeded 30 seconds.')), 30000);
    window.logisticsDataView = {
        poll: () => {
            const requests = state.requests.splice(0);
            return JSON.stringify({requests, done: state.done, results: state.results});
        },
        reply: message => { if (!state.done) worker.postMessage(message); },
        stop: () => { clearTimeout(timer); worker.terminate(); state.requests = []; state.results = []; }
    };
    worker.postMessage({type: 'start', scripts});
})();
'''

POLL = 'window.logisticsDataView?.poll() || null'
STOP = 'window.logisticsDataView?.stop(); delete window.logisticsDataView;'


def worker_policy(html):
    """Permit only the disposable worker; network and authored HTML stay inert."""
    return html.replace("default-src 'none';", "default-src 'none'; worker-src blob:; script-src 'unsafe-eval';", 1)


def javascript(value):
    return json.dumps(value, ensure_ascii=True).replace('<', '\\u003c')


def runtime_script(plan):
    return SCRIPT.replace('DATAVIEW_SCRIPTS', javascript(plan.blocks))


def completed_results(state, count):
    results = state.get('results')
    if not isinstance(results, list) or len(results) != count or not all(isinstance(row, str) for row in results):
        raise ValueError('Invalid data view results.')
    if sum(len(row.encode('utf-8')) for row in results) > MAX_OUTPUT:
        raise ValueError('Data view output exceeds 1 MiB.')
    return results
