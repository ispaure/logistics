// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

function send(action) {
  if (action.op === 'unlock-pdf') $('status').textContent = 'Unlocking notebook…';
  else if (!['document-location', 'paper-appearance'].includes(action.op)) {
    $('status').textContent = ['export', 'library', 'transfer', 'page'].includes(action.op) ? 'Opening…' : 'Saving…';
  }
  queue.push(action);
  pump()
}

function pump() {
  if (busy || !queue.length) return;
  let action = queue[0];
  const command = bridge + '?command=' + encodeURIComponent(JSON.stringify({
    sequence: seq + 1,
    action
  }));
  if (command.length > __MAX_COMMAND__) {
    queue = [];
    pendingInk = null;
    pendingErase = null;
    wholeErasePreview.clear();
    draw();
    $('status').textContent = 'Command too large. Draw a shorter stroke.';
    return
  }
  busy = true;
  seq++;
  __SEND_COMMAND__;
}
let notebookPageUpdate = 0;
window.notebookUpdate = function(next, error) {
  if (continuousInk && active !== null) {
    deferredUpdate = () => window.notebookUpdate(next, error);
    return
  }
  const revision = ++notebookPageUpdate;
  if (next.background && typeof decodePageBackground === 'function' &&
      (next.background !== state.background ||
       (typeof pageBackgroundMounted === 'function' && !pageBackgroundMounted(next.background)))) {
    decodePageBackground(next.background).then(image => {
      if (revision === notebookPageUpdate) applyNotebookUpdate(next, error, image);
    }, () => {
      if (revision === notebookPageUpdate) applyNotebookUpdate({...next, background: null},
        error || 'The PDF background could not be displayed.');
    });
    return
  }
  applyNotebookUpdate(next, error);
};

function applyNotebookUpdate(next, error, background) {
  const op = queue[0]?.op;
  if (next.page_id !== state.page_id) window.logisticsRefresh?.imprint?.(canvas);
  if (typeof mountPageBackground === 'function' && (background || next.background !== state.background))
    mountPageBackground(background);
  if (!error && ['undo', 'redo'].includes(op) && next.page_id === state.page_id &&
      typeof rememberHistoryCamera === 'function') rememberHistoryCamera();
  if (['paste-image', 'paste-cutout', 'insert-photo'].includes(op) && !error &&
      next.images?.length > (state.images?.length || 0)) imageSelection = next.images.at(-1).id;
  if (op === 'clear-cutout' || (op === 'copy-cutout' && error)) imageClipboard = null;
  if (op === 'clear-cutout' || op === 'copy-cutout') cutoutArmed = op === 'copy-cutout' && !error;
  state = next;
  pendingInk = null;
  pendingErase = null;
  wholeErasePreview.clear();
  busy = false;
  queue.shift();
  $('status').textContent = error || (op === 'copy-cutout' ? 'Image copied. Tap the page to place it.' :
    state.save_status || 'Saved on this device.');
  if (error) queue = [];
  render();
  if (state.password_required) $('pdfUnlockStatus').textContent = error;
  pump()
}
window.notebookBrushColorUpdate = function(error) {
  if (!error && queue[0]?.op === 'working-brush') state.working_brush = queue[0].brush;
  busy = false;
  queue.shift();
  $('status').textContent = error || (queue.length ? 'Saving…' : state.save_status);
  pump();
};
window.notebookPageAppended = function(count, undo, redo, status) {
  Object.assign(state, {count, undo, redo, save_status: status});
  if (!busy && !queue.length) $('status').textContent = status;
  render();
};
// Mobile acknowledges durable strokes without resending/replaying the whole page.
window.notebookStrokeUpdate = function(stroke, status) {
  if(typeof inputTrace==='function')inputTrace(active!==null?'stroke-ack-deferred':'stroke-ack-applied');
  if (active !== null) {
    deferredUpdate = () => window.notebookStrokeUpdate(stroke, status);
    return
  }
  state.strokes.push(stroke);
  state.undo = true;
  state.redo = false;
  state.save_status = status;
  busy = false;
  queue.shift();
  pendingInk = null;
  $('undo').disabled = false;
  $('redo').disabled = true;
  $('status').textContent = queue.length ? 'Saving…' : status;
  // Interior strokes keep the existing incremental painting path. Only an
  // actual change in visible paper extent requires replaying the saved scene.
  if (strokeExpandsPaper(stroke)) resize();
  pump();
};
window.notebookInkUpdate = function(patch) {
  if (active !== null) {
    deferredUpdate = () => window.notebookInkUpdate(patch);
    return
  }
  const strokes = new Map(state.strokes.map(s => [s.id, s]));
  for (const stroke of patch.strokes) strokes.set(stroke.id, stroke);
  state.strokes = patch.order.map(id => strokes.get(id));
  if (patch.text_highlights) state.text_highlights = patch.text_highlights;
  if (patch.scene_order) state.scene_order = patch.scene_order;
  state.undo = patch.undo;
  state.redo = patch.redo;
  state.save_status = patch.save_status;
  pendingErase = null;
  wholeErasePreview.clear();
  pendingInk = null;
  busy = false;
  queue.shift();
  $('undo').disabled = !state.undo;
  $('redo').disabled = !state.redo;
  $('status').textContent = queue.length ? 'Saving…' : patch.save_status;
  if (paperView === 'move' && JSON.stringify(paperBounds()) !== JSON.stringify(displayedPaperBounds)) resize();
  else draw();
  pump()
};

// Hosts must drain native-bound ink before navigating away from an embedded canvas.
window.notebookIdle = () => !busy && !queue.length && active === null && !cutoutPending;
