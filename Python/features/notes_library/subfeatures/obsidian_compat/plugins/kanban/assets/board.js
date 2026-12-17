'use strict';
(() => {
  const el = id => document.getElementById(id);
  const make = (tag, text, className) => {
    const node = document.createElement(tag);
    if (text !== undefined && text !== null) node.textContent = text;
    if (className) node.className = className;
    return node;
  };
  const bridge = 'https://logistics.invalid/kanban/BRIDGE_TOKEN/';
  const notify = event => {
    if (HOST_MOBILE) location.href = bridge + event;
    else console.info(bridge + event);
  };
  let model = {lanes: []}, pending = null, buildCommand = null, origin = null;
  let initialDraft = '', lastDirty = false, showArchive = false, suppressClick = false;
  let focusAfter = null, lastLoad = Date.now();
  const coarse = matchMedia('(pointer:coarse)').matches;
  // Touch: keep dialogs inside the visible viewport, above the on-screen keyboard.
  if (window.visualViewport) {
    const fitViewport = () => {
      const style = document.documentElement.style;
      style.setProperty('--vv-top', visualViewport.offsetTop + 'px');
      style.setProperty('--vv-height', visualViewport.height + 'px');
    };
    visualViewport.addEventListener('resize', fitViewport);
    visualViewport.addEventListener('scroll', fitViewport);
    fitViewport();
  }
  const expanded = new Set();
  const modal = el('editor');

  // Commands ---------------------------------------------------------------

  function send(action, args = {}) {
    if (pending) return false;
    pending = {action, args: Object.assign({stamp: model.stamp}, args)};
    el('apply').disabled = el('cancel').disabled = true;
    document.body.classList.add('busy');
    notify('command');
    return true;
  }
  function button(text, click, className, label) {
    const b = make('button', text, className);
    b.type = 'button';
    b.onclick = click;
    if (label) b.setAttribute('aria-label', label);
    return b;
  }

  // Inline Markdown (text only: every node is built through the DOM) --------

  const TOKEN = /(`[^`\n]+`)|(!?\[\[[^\]\n]+\]\])|(!?\[[^\]\n]*\]\([^)\s]+(?:\s+"[^"]*")?\))|(\*\*[^*\n]+\*\*|__[^_\n]+__)|(~~[^~\n]+~~)|(==[^=\n]+==)|(\*[^*\s][^*\n]*\*|\b_[^_\s][^_\n]*_\b)|(@\{[^}\n]+\})|((?:^|\s)#[\p{L}\p{N}_/-]*[\p{L}_/-][\p{L}\p{N}_/-]*)|(https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"])/gu;
  function link(text, target) {
    const a = make('a', text);
    a.href = '#';
    a.title = target;
    a.dataset.target = target;
    a.draggable = false;
    return a;
  }
  function inline(text, parent) {
    let last = 0;
    TOKEN.lastIndex = 0;
    for (const m of text.matchAll(TOKEN)) {
      if (m.index > last) parent.append(text.slice(last, m.index));
      last = m.index + m[0].length;
      const t = m[0];
      if (m[1]) parent.append(make('code', t.slice(1, -1)));
      else if (m[2]) {
        const inner = t.replace(/^!?\[\[|\]\]$/g, '');
        const bar = inner.indexOf('|');
        const target = bar < 0 ? inner : inner.slice(0, bar);
        const label = bar < 0 ? target.replace(/#\^?/, ' › ').split('/').pop() : inner.slice(bar + 1);
        parent.append(link(label, target));
      } else if (m[3]) {
        const parts = /^!?\[([^\]]*)\]\(([^)\s]+)/.exec(t);
        let target = parts[2];
        try { target = decodeURI(target); } catch (e) { /* keep the raw target */ }
        parent.append(link(parts[1] || target, target));
      } else if (m[4]) inline(t.slice(2, -2), parent.appendChild(make('strong')));
      else if (m[5]) inline(t.slice(2, -2), parent.appendChild(make('s')));
      else if (m[6]) inline(t.slice(2, -2), parent.appendChild(make('mark')));
      else if (m[7]) inline(t.slice(1, -1), parent.appendChild(make('em')));
      else if (m[8]) parent.append(make('span', t.slice(2, -1), 'date'));
      else if (m[9]) {
        const space = t.length - t.trimStart().length;
        if (space) parent.append(t.slice(0, space));
        parent.append(make('span', t.slice(space), 'tag'));
      }
      else if (m[10]) parent.append(link(t, t));
    }
    if (last < text.length) parent.append(text.slice(last));
    return parent;
  }
  function details(lines) {
    const box = make('div', null, 'details');
    let list = null;
    for (const raw of lines) {
      if (!raw.trim()) { list = null; continue; }
      const item = /^(\s*)[-*+]\s+(?:\[(.)\]\s+)?(.*)$/.exec(raw);
      if (item) {
        if (!list) list = box.appendChild(make('ul'));
        const li = list.appendChild(make('li'));
        li.style.marginLeft = Math.min(4, Math.floor(item[1].replace(/\t/g, '    ').length / 2)) * 0.6 + 'em';
        if (item[2] !== undefined) li.append(item[2] === ' ' ? '☐ ' : '☑ ');
        inline(item[3], li);
      } else {
        list = null;
        inline(raw.trim(), box.appendChild(make('p')));
      }
    }
    return box;
  }

  // Drawing ----------------------------------------------------------------

  function matches(card, query) {
    return !query || card.text.toLocaleLowerCase().includes(query);
  }
  function cardNode(card, lane, index) {
    const node = make('article', null, 'card' + (card.checked ? ' checked' : ''));
    node.tabIndex = 0;
    node.dataset.lane = lane.index;
    node.dataset.card = index;
    const key = lane.index + ':' + card.text.slice(0, 200);
    if (card.task) {
      const box = make('input');
      box.type = 'checkbox';
      box.checked = card.checked;
      box.disabled = !model.writable;
      box.setAttribute('aria-label', card.checked ? 'Mark not done' : 'Mark done');
      box.onclick = event => {
        event.stopPropagation();
        if (!send('checkCard', {lane: lane.index, card: index, checked: box.checked})) event.preventDefault();
      };
      node.append(box);
    }
    const body = node.appendChild(make('div', null, 'body'));
    const lines = card.text.split('\n');
    inline(lines[0], body.appendChild(make('div', null, 'title')));
    const rest = lines.slice(1);
    if (rest.some(line => line.trim())) {
      body.append(details(rest));
      const more = button('Show more', event => {
        event.stopPropagation();
        const open = !node.classList.contains('expanded');
        node.classList.toggle('expanded', open);
        node.classList.toggle('clamped', !open);
        more.textContent = open ? 'Show less' : 'Show more';
        if (open) expanded.add(key); else expanded.delete(key);
      }, 'more');
      body.append(more);
      if (expanded.has(key)) { node.classList.add('expanded'); more.textContent = 'Show less'; }
    }
    node.onclick = event => {
      if (suppressClick || event.target.closest('a,input,button')) return;
      cardDialog(lane, index);
    };
    node.onkeydown = event => {
      if (event.target !== node) return;
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); cardDialog(lane, index); return; }
      if (!event.altKey || !model.writable || lane.index < 0) return;
      const moves = {ArrowUp: [lane.index, index - 1], ArrowDown: [lane.index, index + 1],
        ArrowLeft: [lane.index - 1, null], ArrowRight: [lane.index + 1, null]};
      const move = moves[event.key];
      if (!move) return;
      event.preventDefault();
      let [to, position] = move;
      const target = model.lanes[to];
      if (!target) return;
      if (position === null) position = Math.min(index, target.cards.length);
      if (to === lane.index && (position < 0 || position >= lane.cards.length)) return;
      focusAfter = {lane: to, card: position};
      send('moveCard', {lane: lane.index, card: index, toLane: to, position});
    };
    node.oncontextmenu = event => event.preventDefault();
    node.setAttribute('aria-label', lines[0] + (card.checked ? ', done' : '') + '. Enter to edit' +
      (model.writable && lane.index >= 0 ? ', Alt+arrow keys to move.' : '.'));
    return node;
  }
  function laneNode(lane, query) {
    const section = make('section', null, 'lane' + (lane.index < 0 ? ' archive' : ''));
    section.dataset.lane = lane.index;
    const head = section.appendChild(make('div', null, 'lane-head'));
    if (model.writable && lane.index >= 0) head.title = 'Drag to move this list';
    head.append(make('h2', lane.title));
    if (lane.complete) {
      const mark = head.appendChild(make('span', '✓', 'done'));
      mark.title = 'Cards moved here are marked done';
    }
    const shown = lane.cards.filter(card => matches(card, query)).length;
    head.append(make('span', query ? shown + '/' + lane.cards.length : String(lane.cards.length), 'n'));
    if (model.writable && lane.index >= 0) {
      head.append(button('⋯', event => { event.stopPropagation(); laneMenu(lane, event.currentTarget); },
        'icon', 'List actions for ' + lane.title));
    }
    const list = section.appendChild(make('div', null, 'cards'));
    lane.cards.forEach((card, i) => {
      const node = cardNode(card, lane, i);
      if (!matches(card, query)) node.classList.add('hidden');
      list.append(node);
    });
    if (!lane.cards.length) list.append(make('div', lane.index < 0 ? 'No archived cards' : 'No cards', 'empty-lane'));
    if (model.writable && lane.index >= 0) section.append(button('+ Add card', () => addCard(lane), 'add'));
    return section;
  }
  function clampCards() {
    for (const node of document.querySelectorAll('.card')) {
      const box = node.querySelector('.details');
      if (box && !node.classList.contains('expanded')) node.classList.toggle('clamped', box.scrollHeight > box.clientHeight + 2);
    }
  }
  function render() {
    const board = el('board');
    const query = el('search').value.trim().toLocaleLowerCase();
    const scroll = {x: board.scrollLeft, lanes: [...board.querySelectorAll('.cards')].map(node => node.scrollTop)};
    board.replaceChildren();
    const lanes = model.lanes.slice();
    if (showArchive && model.archive) lanes.push(model.archive);
    lanes.forEach(lane => board.append(laneNode(lane, query)));
    if (!model.lanes.length && !model.error) {
      board.append(make('p', model.writable ? 'This board has no lists yet. Add one to start.' : 'This board has no lists.', 'empty'));
    }
    board.scrollLeft = scroll.x;
    board.querySelectorAll('.cards').forEach((node, i) => { node.scrollTop = scroll.lanes[i] || 0; });
    if (focusAfter) {
      const target = board.querySelector('.card[data-lane="' + focusAfter.lane + '"][data-card="' + focusAfter.card + '"]');
      focusAfter = null;
      if (target) { target.focus({preventScroll: true}); target.scrollIntoView({block: 'nearest', inline: 'nearest'}); }
    }
    const total = model.lanes.reduce((sum, lane) => sum + lane.cards.length, 0);
    el('count').textContent = model.error ? '' : model.lanes.length + (model.lanes.length === 1 ? ' list · ' : ' lists · ') + total + (total === 1 ? ' card' : ' cards');
    requestAnimationFrame(clampCards);
  }
  function archiveControl() {
    const archive = el('archive');
    archive.hidden = !model.archive;
    archive.setAttribute('aria-pressed', String(showArchive && !!model.archive));
    if (model.archive) {
      archive.title = (showArchive ? 'Hide archive' : 'Show archive') + ' (' + model.archive.cards.length + ')';
      archive.setAttribute('aria-label', archive.title);
    }
  }
  function draw(data) {
    const same = model.stamp === data.stamp && !data.notice && !data.error && model.undo === data.undo &&
      model.writable === data.writable && !modal.open;
    pending = null;
    document.body.classList.remove('busy');
    lastLoad = Date.now();
    if (same) {
      // A refresh that found the same file keeps scroll positions, expanded cards and focus.
      el('status').textContent = '';
      return true;
    }
    closeDialog();
    model = data;
    el('undo').hidden = !(data.writable && data.undo);
    el('undo').title = data.undo ? 'Undo ' + data.undo + ' (Ctrl/⌘+Z)' : '';
    el('title').textContent = data.title || '';
    const status = el('status');
    status.textContent = data.error || data.notice || '';
    status.classList.toggle('error', !!data.error);
    el('preamble').replaceChildren();
    if (data.preamble) el('preamble').append(details(data.preamble.split('\n').map(line => line.replace(/^>\s?/, ''))));
    el('addLane').hidden = !data.writable;
    const source = el('editSource');
    source.title = data.writable ? 'Edit board Markdown' : 'View board Markdown';
    source.setAttribute('aria-label', source.title);
    source.hidden = el('refresh').hidden = false;
    archiveControl();
    render();
    return true;
  }
  function failed(message) {
    pending = null;
    document.body.classList.remove('busy');
    el('apply').disabled = el('cancel').disabled = false;
    const target = modal.open ? el('error') : el('status');
    target.textContent = message || 'Could not complete the operation.';
    if (!modal.open) target.classList.add('error');
    render();
  }

  // Dialogs ----------------------------------------------------------------

  function field(label, node, hint) {
    const line = make('label', label);
    line.append(node);
    if (hint) line.append(make('p', hint, 'hint'));
    el('fields').append(line);
    return node;
  }
  function input(value, multiline = false, className = '') {
    const node = make(multiline ? 'textarea' : 'input', null, className);
    node.value = value;
    return node;
  }
  function dialog(title, build, extra = [], focus = true) {
    hideLaneMenu();
    origin = document.activeElement;
    el('fields').replaceChildren();
    el('extra').replaceChildren(...extra);
    el('dialogTitle').textContent = title;
    el('error').textContent = '';
    buildCommand = build();
    el('apply').hidden = !buildCommand;
    el('apply').disabled = el('cancel').disabled = false;
    el('cancel').textContent = buildCommand ? 'Cancel' : 'Close';
    modal.showModal();
    initialDraft = JSON.stringify(draft());
    lastDirty = false;
    const first = el('fields').querySelector('textarea,input,select');
    if (first && (focus || !coarse)) { first.focus(); if (first.setSelectionRange && first.tagName === 'TEXTAREA') first.setSelectionRange(first.value.length, first.value.length); }
  }
  function closeDialog() {
    if (modal.open) modal.close();
    buildCommand = null;
    lastDirty = false;
    if (origin && origin.isConnected) origin.focus();
  }
  function cancel() {
    if (pending) return;
    closeDialog();
    notify('clean');
  }
  modal.oncancel = event => { event.preventDefault(); cancel(); };
  el('cancel').onclick = cancel;
  function draft() { return buildCommand ? buildCommand() : null; }
  function dirty() { return !!buildCommand && JSON.stringify(draft()) !== initialDraft; }
  function draftChanged() {
    if (!modal.open) return;
    const changed = dirty();
    if (changed !== lastDirty) { lastDirty = changed; notify(changed ? 'draft' : 'clean'); }
  }
  for (const event of ['input', 'change']) modal.addEventListener(event, draftChanged);
  function save() {
    const command = draft();
    if (command) send(command.action, command.args);
  }
  el('apply').onclick = save;
  document.addEventListener('keydown', event => {
    if (modal.open && editorKey('save', event)) { event.preventDefault(); save(); }
    if (editorKey('cancel', event) && drag) { event.preventDefault(); endDrag(false); }
    const typing = event.target.closest && event.target.closest('input,textarea,select');
    if (!modal.open && !typing && model.undo && editorKey('undo', event)) {
      event.preventDefault();
      send('undo');
    }
  });

  function laneChoices(current) {
    const node = make('select');
    model.lanes.forEach(lane => {
      const option = make('option', lane.title + (lane.index === current ? ' (current)' : ''));
      option.value = lane.index;
      node.append(option);
    });
    if (current >= 0) node.value = current;
    return node;
  }
  function cardDialog(lane, index) {
    if (pending) return;
    const card = lane.cards[index];
    const archived = lane.index < 0;
    if (!model.writable) {
      dialog('Card', () => { field('Markdown', input(card.text, true)).readOnly = true; return null; });
      return;
    }
    const extra = [];
    if (archived) {
      const target = laneChoices(-1);
      extra.push(target, button('Restore', () => send('restoreCard', {card: index, toLane: Number(target.value)})));
    } else {
      extra.push(button('Archive', () => send('archiveCard', {lane: lane.index, card: index})));
    }
    const remove = button('Delete', () => {
      if (remove.dataset.armed) send('deleteCard', {lane: lane.index, card: index});
      else { remove.dataset.armed = '1'; remove.textContent = 'Confirm delete'; }
    }, 'danger');
    extra.push(remove);
    dialog(archived ? 'Archived card' : 'Edit card', () => {
      const text = field('Card', input(card.text, true), 'Markdown. The first line is the card title; Ctrl/⌘+Enter saves.');
      text.rows = Math.min(16, Math.max(5, card.text.split('\n').length + 1));
      let move = null;
      if (!archived && model.lanes.length > 1) move = field('List', laneChoices(lane.index));
      return () => {
        const to = move ? Number(move.value) : lane.index;
        if (to !== lane.index && text.value === card.text) {
          return {action: 'moveCard', args: {lane: lane.index, card: index, toLane: to, position: model.lanes[to].cards.length}};
        }
        return {action: 'editCard', args: {lane: lane.index, card: index, text: text.value, toLane: to}};
      };
    }, extra, false);
  }
  function addCard(lane) {
    if (pending) return;
    dialog('Add card to ' + lane.title, () => {
      const text = field('Card', input('', true), 'Markdown. Indented "- " lines become details; Ctrl/⌘+Enter adds.');
      const top = make('input');
      top.type = 'checkbox';
      const line = make('label', null, 'row');
      line.append(top, ' Add to the top of the list');
      el('fields').append(line);
      return () => ({action: 'addCard', args: {lane: lane.index, text: text.value, top: top.checked}});
    });
    el('apply').textContent = 'Add';
  }
  function addLane() {
    if (pending) return;
    dialog('Add list', () => {
      const title = field('Name', input(''));
      return () => ({action: 'addLane', args: {title: title.value}});
    });
    el('apply').textContent = 'Add';
  }
  function renameLane(lane) {
    dialog('Rename list', () => {
      const title = field('Name', input(lane.title));
      return () => ({action: 'renameLane', args: {lane: lane.index, title: title.value}});
    });
  }
  function deleteLane(lane) {
    dialog('Delete list', () => {
      el('fields').append(make('p', lane.cards.length
        ? 'Delete “' + lane.title + '” and its ' + lane.cards.length + (lane.cards.length === 1 ? ' card' : ' cards') + '? Archive cards first to keep them.'
        : 'Delete the empty list “' + lane.title + '”?'));
      return () => ({action: 'deleteLane', args: {lane: lane.index}});
    });
    el('apply').textContent = 'Delete';
  }
  function editSource() {
    dialog(model.writable ? 'Board Markdown' : 'Board Markdown (read-only)', () => {
      const text = field('Markdown', input(model.source || '', true, 'code'));
      text.readOnly = !model.writable;
      text.spellcheck = false;
      return model.writable ? () => ({action: 'source', args: {text: text.value}}) : null;
    });
  }
  // List menu --------------------------------------------------------------

  function hideLaneMenu() { el('laneMenu').classList.add('hidden'); }
  function laneMenu(lane, anchor) {
    const menu = el('laneMenu');
    menu.replaceChildren();
    const item = (text, fn, className) => menu.append(button(text, () => { hideLaneMenu(); fn(); }, className));
    item('Add card', () => addCard(lane));
    item('Rename', () => renameLane(lane));
    item(lane.complete ? 'Stop marking cards done' : 'Mark cards done here', () => send('completeLane', {lane: lane.index, complete: !lane.complete}));
    if (lane.index > 0) item('Move left', () => send('moveLane', {lane: lane.index, position: lane.index - 1}));
    if (lane.index < model.lanes.length - 1) item('Move right', () => send('moveLane', {lane: lane.index, position: lane.index + 1}));
    item('Delete list', () => deleteLane(lane), 'danger');
    menu.classList.remove('hidden');
    const rect = anchor.getBoundingClientRect();
    const width = menu.offsetWidth, height = menu.offsetHeight;
    menu.style.left = Math.max(6, Math.min(innerWidth - width - 6, rect.right - width)) + 'px';
    menu.style.top = Math.max(6, Math.min(innerHeight - height - 6, rect.bottom + 4)) + 'px';
    menu.style.right = 'auto';
    menu.style.position = 'fixed';
    menu.querySelector('button').focus();
  }
  document.addEventListener('pointerdown', event => {
    if (!event.target.closest('#laneMenu')) hideLaneMenu();
  });
  el('laneMenu').addEventListener('keydown', event => { if (event.key === 'Escape') hideLaneMenu(); });

  // Links ------------------------------------------------------------------

  document.addEventListener('click', event => {
    const a = event.target.closest('a[data-target]');
    if (!a) return;
    event.preventDefault();
    event.stopPropagation();
    if (!suppressClick) send('open', {target: a.dataset.target});
  }, true);

  // Dragging: mouse drags at once, touch lifts after a press and hold -----
  // Cards drag between and within lists; a list drags by its header.

  let drag = null, press = null, frame = 0;
  const HOLD_MS = 380, SLOP = 9, EDGE = 48;

  function draggable(target) {
    if (!model.writable || pending || modal.open || !target.closest) return null;
    if (target.closest('input,button,textarea,select,.more')) return null;
    const head = target.closest('.lane-head');
    if (head) {
      const lane = head.closest('.lane');
      return Number(lane.dataset.lane) >= 0 && model.lanes.length > 1 ? {kind: 'lane', node: lane} : null;
    }
    const card = target.closest('.card');
    return card ? {kind: 'card', node: card} : null;
  }
  function startDrag(item, x, y) {
    const {kind, node} = item;
    const rect = node.getBoundingClientRect();
    const ghost = node.cloneNode(true);
    ghost.classList.add('ghost');
    ghost.classList.remove('lifting');
    ghost.removeAttribute('id');
    ghost.style.width = rect.width + 'px';
    if (kind === 'lane') ghost.style.height = rect.height + 'px';
    ghost.style.left = rect.left + 'px';
    ghost.style.top = rect.top + 'px';
    document.body.append(ghost);
    const placeholder = make('div', null, kind === 'lane' ? 'placeholder lane-slot' : 'placeholder');
    placeholder.style.height = rect.height + 'px';
    if (kind === 'lane') placeholder.style.width = rect.width + 'px';
    node.after(placeholder);
    node.classList.add('hidden');
    drag = {kind, node, ghost, placeholder, dx: x - rect.left, dy: y - rect.top, x, y,
      from: Number(node.dataset.lane), index: Number(node.dataset.card)};
    document.body.classList.add('dragging');
    hideLaneMenu();
    if (navigator.vibrate) navigator.vibrate(12);
    frame = requestAnimationFrame(autoScroll);
    moveDrag(x, y);
  }
  function laneAt(x, y) {
    const hit = document.elementFromPoint(x, y);
    let lane = hit && hit.closest('.lane');
    if (!lane) {
      // Between lists or below a short list: use the nearest list horizontally.
      let best = Infinity;
      for (const node of document.querySelectorAll('.lane:not(.hidden)')) {
        const r = node.getBoundingClientRect();
        const d = x < r.left ? r.left - x : x > r.right ? x - r.right : 0;
        if (d < best) { best = d; lane = node; }
      }
    }
    return lane && Number(lane.dataset.lane) >= 0 ? lane : null;
  }
  function moveLaneSlot(x) {
    const lanes = [...document.querySelectorAll('#board > .lane:not(.hidden):not(.archive)')];
    const before = lanes.find(node => {
      const r = node.getBoundingClientRect();
      return x < r.left + r.width / 2;
    });
    if (before) { if (drag.placeholder.nextElementSibling !== before) before.before(drag.placeholder); }
    else if (lanes.length && lanes[lanes.length - 1].nextElementSibling !== drag.placeholder) lanes[lanes.length - 1].after(drag.placeholder);
  }
  function moveDrag(x, y) {
    drag.x = x; drag.y = y;
    drag.ghost.style.left = x - drag.dx + 'px';
    drag.ghost.style.top = (drag.kind === 'lane' ? drag.ghost.offsetTop : y - drag.dy) + 'px';
    if (drag.kind === 'lane') { moveLaneSlot(x); return; }
    const lane = laneAt(x, y);
    document.querySelectorAll('.lane.target').forEach(node => node !== lane && node.classList.remove('target'));
    if (!lane) return;
    lane.classList.add('target');
    const list = lane.querySelector('.cards');
    const cards = [...list.querySelectorAll('.card:not(.hidden)')];
    const before = cards.find(node => {
      const r = node.getBoundingClientRect();
      return y < r.top + r.height / 2;
    });
    document.querySelectorAll('.empty-lane').forEach(node => node.classList.toggle('hidden', node.parentElement === list));
    if (before) { if (drag.placeholder.nextElementSibling !== before) before.before(drag.placeholder); }
    else if (list.lastElementChild !== drag.placeholder) list.append(drag.placeholder);
  }
  function autoScroll() {
    if (!drag) return;
    const board = el('board').getBoundingClientRect();
    const speed = d => Math.ceil((EDGE - Math.max(0, d)) / EDGE * 18);
    if (drag.x < board.left + EDGE) el('board').scrollLeft -= speed(drag.x - board.left);
    else if (drag.x > board.right - EDGE) el('board').scrollLeft += speed(board.right - drag.x);
    if (drag.kind === 'card') {
      const lane = laneAt(drag.x, drag.y);
      const list = lane && lane.querySelector('.cards');
      if (list) {
        const r = list.getBoundingClientRect();
        if (drag.y < r.top + EDGE && drag.y > r.top - EDGE) list.scrollTop -= speed(drag.y - r.top);
        else if (drag.y > r.bottom - EDGE && drag.y < r.bottom + EDGE) list.scrollTop += speed(r.bottom - drag.y);
      }
    }
    moveDrag(drag.x, drag.y);
    frame = requestAnimationFrame(autoScroll);
  }
  function endDrag(commit) {
    if (!drag) return;
    cancelAnimationFrame(frame);
    const {kind, node, ghost, placeholder, from, index} = drag;
    drag = null;
    document.body.classList.remove('dragging');
    document.querySelectorAll('.lane.target').forEach(item => item.classList.remove('target'));
    const parent = placeholder.parentElement;
    let command = null;
    if (kind === 'lane') {
      const slot = [...el('board').children].filter(item => (item.classList.contains('lane') && item !== node && !item.classList.contains('archive')) || item === placeholder).indexOf(placeholder);
      if (commit && slot >= 0 && slot !== from) command = ['moveLane', {lane: from, position: slot}];
    } else {
      const lane = parent && parent.closest('.lane');
      const to = lane ? Number(lane.dataset.lane) : from;
      // Count every card before the slot, including ones the filter hides.
      const slot = parent ? [...parent.children].filter(item => (item.classList.contains('card') && item !== node) || item === placeholder).indexOf(placeholder) : -1;
      if (commit && model.lanes[to] && slot >= 0 && (to !== from || slot !== index)) {
        command = ['moveCard', {lane: from, card: index, toLane: to, position: slot}];
        focusAfter = {lane: to, card: slot};
      }
    }
    // Settle the ghost into the slot, then hand the order to the file.
    const r = placeholder.getBoundingClientRect();
    ghost.style.transition = 'left .14s ease-out, top .14s ease-out, transform .14s ease-out';
    ghost.style.left = r.left + 'px';
    ghost.style.top = r.top + 'px';
    ghost.style.transform = 'none';
    setTimeout(() => {
      ghost.remove();
      if (command) placeholder.replaceWith(node); else placeholder.remove();
      node.classList.remove('hidden');
      document.querySelectorAll('.empty-lane.hidden').forEach(item => item.classList.remove('hidden'));
      if (command && !send(command[0], command[1])) render();
    }, 140);
    suppressClick = true;
    setTimeout(() => { suppressClick = false; }, 60);
  }

  // Mouse and pen: drag after a small movement.
  document.addEventListener('pointerdown', event => {
    if (event.pointerType === 'touch' || event.button !== 0) return;
    const item = draggable(event.target);
    if (!item) return;
    press = {item, x: event.clientX, y: event.clientY, id: event.pointerId};
  });
  document.addEventListener('pointermove', event => {
    if (event.pointerType === 'touch') return;
    if (drag) { event.preventDefault(); moveDrag(event.clientX, event.clientY); return; }
    if (press && press.id === event.pointerId && Math.hypot(event.clientX - press.x, event.clientY - press.y) > 5) {
      const {item, x, y} = press;
      press = null;
      getSelection().removeAllRanges();
      startDrag(item, x, y);
      moveDrag(event.clientX, event.clientY);
    }
  });
  const pointerUp = event => {
    if (event.pointerType === 'touch') return;
    press = null;
    if (drag) endDrag(event.type === 'pointerup');
  };
  document.addEventListener('pointerup', pointerUp);
  document.addEventListener('pointercancel', pointerUp);
  document.addEventListener('dragstart', event => event.preventDefault());

  // Touch: a swipe pans the board; press and hold lifts the card or list under the finger.
  let hold = null;
  function release() {
    if (!hold) return;
    clearTimeout(hold.timer);
    clearTimeout(hold.feedback);
    hold.item.node.classList.remove('lifting');
    hold = null;
  }
  document.addEventListener('touchstart', event => {
    if (event.touches.length !== 1) { release(); return; }
    const item = draggable(event.target);
    if (!item) return;
    const t = event.touches[0];
    hold = {item, x: t.clientX, y: t.clientY, id: t.identifier};
    hold.feedback = setTimeout(() => item.node.classList.add('lifting'), 140);
    hold.timer = setTimeout(() => {
      if (!hold) return;
      const {x, y} = hold;
      release();
      suppressClick = true;
      startDrag(item, x, y);
    }, HOLD_MS);
  }, {passive: true});
  const touch = (event, id) => [...event.changedTouches].find(t => t.identifier === id);
  document.addEventListener('touchmove', event => {
    if (drag) {
      event.preventDefault();
      const t = event.touches[0];
      if (t) moveDrag(t.clientX, t.clientY);
      return;
    }
    if (hold) {
      const t = touch(event, hold.id);
      if (t && Math.hypot(t.clientX - hold.x, t.clientY - hold.y) > SLOP) release();
    }
  }, {passive: false});
  const touchEnd = event => {
    release();
    if (drag) { event.preventDefault(); endDrag(event.type === 'touchend'); }
  };
  document.addEventListener('touchend', touchEnd, {passive: false});
  document.addEventListener('touchcancel', touchEnd, {passive: false});

  // Desktop: a vertical wheel over list headers or empty board space scrolls sideways.
  el('board').addEventListener('wheel', event => {
    if (event.ctrlKey || Math.abs(event.deltaX) > Math.abs(event.deltaY)) return;
    const list = event.target.closest('.cards');
    if (list && list.scrollHeight > list.clientHeight) return;
    const board = el('board');
    if (board.scrollWidth <= board.clientWidth) return;
    board.scrollLeft += event.deltaY;
    event.preventDefault();
  }, {passive: false});

  // Pick up edits from other apps when the board comes back into view.
  function stale() {
    if (pending || drag || hold || modal.open || document.hidden || Date.now() - lastLoad < 4000) return;
    send('refresh');
  }
  addEventListener('focus', stale);
  document.addEventListener('visibilitychange', stale);

  el('undo').onclick = () => send('undo');
  el('preamble').onclick = event => {
    if (!event.target.closest('a') && innerWidth <= 620) el('preamble').classList.toggle('open');
  };
  el('find').onclick = () => {
    const header = document.querySelector('header');
    const open = !header.classList.contains('searching');
    header.classList.toggle('searching', open);
    el('find').setAttribute('aria-pressed', String(open));
    if (open) el('search').focus();
    else { el('search').value = ''; render(); }
  };
  el('search').addEventListener('input', render);
  el('addLane').onclick = addLane;
  el('editSource').onclick = editSource;
  el('refresh').onclick = () => send('refresh');
  el('archive').onclick = () => { showArchive = !showArchive; archiveControl(); render(); };
  addEventListener('resize', () => requestAnimationFrame(clampCards));

  window.Kanban = {token: 'BRIDGE_TOKEN', draw: data => draw(data), failed, payload: () => JSON.stringify(pending),
    draft: () => JSON.stringify(draft()), dirty, save, released: () => { pending = null; document.body.classList.remove('busy'); }};
})();
