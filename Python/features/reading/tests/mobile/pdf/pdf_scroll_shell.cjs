// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {runInNewContext} = require('node:vm');

class Element {
    constructor() {
        this.children = [];
        this.style = {};
        this.dataset = {};
        this.listeners = new Map();
        this.hidden = true;
        const classes = new Set();
        this.classList = {add: name => classes.add(name), remove: name => classes.delete(name),
            contains: name => classes.has(name)};
    }
    append(child) {
        child.parent = this;
        this.children.push(child);
    }
    remove() {
        this.parent.children = this.parent.children.filter(child => child !== this);
    }
    replaceChildren() {
        this.children = [];
    }
    addEventListener(name, callback) {
        this.listeners.set(name, callback);
    }
    emit(type, properties = {}) {
        this.listeners.get(type)({type, preventDefault() {}, stopPropagation() {}, ...properties});
    }
    setAttribute(name, value) {
        this[name] = value;
    }
    querySelector() {
        return null;
    }
}

const scroll = new Element(), pages = new Element(), lens = new Element(), zoombar = new Element();
for (let i = 0; i < 2; i++) lens.append(new Element());
Object.assign(scroll, {clientWidth: 0, clientHeight: 0, scrollTop: 0, scrollLeft: 0});
const window = {};
const classes = new Set();
const body = {classList: {toggle: (name, on) => on ? classes.add(name) : classes.delete(name)}};
const systemPaper = new Element();
systemPaper.matches = true;
const document = {
    body,
    getElementById: id => ({scroll, pages, lens, zoombar})[id],
    createElement: () => new Element(),
};
const matchMedia = () => systemPaper;
const timers = new Map();
let nextTimer = 0;
runInNewContext(readFileSync(0, 'utf8'), {window, document, matchMedia,
    setTimeout(fn, delay) { timers.set(++nextTimer, {fn, delay}); return nextTimer; },
    clearTimeout: key => timers.delete(key)});
const pdf = window.pdf;

function runTimer(delay) {
    const [key, timer] = [...timers].find(([, timer]) => timer.delay === delay);
    timers.delete(key);
    timer.fn();
}

assert.equal(zoombar.hidden, true);
pdf.zoomControls(true);
assert.equal(zoombar.hidden, false);
runTimer(3000);
assert.equal(zoombar.classList.contains('ec-view-fading'), true);
assert.equal(zoombar.hidden, false);
runTimer(180);
assert.equal(zoombar.hidden, true);
scroll.emit('click');
assert.equal(zoombar.hidden, false);
pdf.zoomControls(false);
pdf.clear(0);

// Paper: the shell starts on System, which follows the dark app here.
assert.equal(classes.has('dark-paper'), true);
assert.equal(pdf.paper('light'), true);
assert.equal(classes.has('dark-paper'), false);
pdf.paper('system');
systemPaper.matches = false;
systemPaper.emit('change');
assert.equal(classes.has('dark-paper'), false);
pdf.paper('dark');
assert.equal(classes.has('dark-paper'), true);
pdf.paper('system');
const touch = (name, points) => scroll.emit(name, {
    touches: points.map(([clientX, clientY]) => ({clientX, clientY})),
    cancelable: true,
});

assert.equal(pdf.seek(1, .3, .6, 2, 1), false);
Object.assign(scroll, {clientWidth: 390, clientHeight: 740});
assert.equal(pdf.seek(1, .3, .6, 2, 1), true);
let state = pdf.state();
assert.equal(state.page, 1);
assert.equal(state.zoom, 2);
assert.ok(Math.abs(state.offset - .3) < .002);
assert.ok(Math.abs(state.x - .6) < .002);
assert.equal(pdf.put(1, '', [{rect: [.1, .1, .2, .2], index: 4}], 1), true);
assert.equal(pages.children[0].textContent, 'Could not render page 2');
assert.equal(pdf.state().missing.includes(1), false);

scroll.emit('click');
scroll.emit('click', {pointerType: 'pen'});
pages.children[0].children[0].emit('click');
lens.children[0].emit('touchstart');
lens.children[0].emit('touchstart');
scroll.clientHeight = 350;
state = pdf.state();
assert.equal(state.actions, undefined);
assert.equal(state.page, 1);
assert.ok(Math.abs(state.offset - .3) < .002);
assert.equal(JSON.stringify(pdf.state(true).actions),
    JSON.stringify([{tap: true}, {target: 4, from: 1}, {magnification: 200}, {magnification: 210}]));
assert.equal(pdf.state(true).actions, undefined);

touch('touchstart', [[110, 100], [170, 100]]);
touch('touchmove', [[80, 105], [200, 105]]);
touch('touchend', []);
assert.equal(pdf.state(true).zoom, 4);
scroll.emit('click');
assert.equal(pdf.state(true).actions, undefined);
scroll.scrollTop = parseInt(pages.style.height, 10) - scroll.clientHeight;
scroll.emit('scroll');
state = pdf.state(true);
assert.equal(state.page, 7);
assert.equal(state.wanted.includes(1), false);
assert.equal(pages.children.length, 0);

touch('touchstart', [[110, 100]]);
touch('touchend', []);
scroll.emit('click');
assert.equal(pdf.seek(2, .45, .65, 2, 3), true);
assert.equal(pdf.put(2, '', [], 3), true);
pdf.clear(2);
assert.equal(pages.children.length, 1);
assert.equal(pdf.seek(0, 0, .5, 1, 2), false);
assert.equal(pdf.put(2, '', [], 2), false);
state = pdf.state(true);
assert.equal(state.revision, 3);
assert.equal(state.page, 2);
assert.ok(Math.abs(state.offset - .45) < .002);
assert.equal(state.actions, undefined);
pdf.clear(4);
assert.equal(pages.children.length, 0);
