// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

renderEraserChoices();
restoreWorkingBrush();
onEraserKindChanged = kind => send({op:'eraser-kind', kind});
// Keep eraser settings beside the toolbar without blocking the document.
function positionEraserSettings() {
  const anchor = $('erase').getBoundingClientRect();
  const panel = eraserDialog.getBoundingClientRect();
  eraserDialog.style.left = Math.max(8, Math.min(anchor.left, innerWidth - panel.width - 8)) + 'px';
  eraserDialog.style.top = Math.max(8, Math.min(anchor.bottom + 6, innerHeight - panel.height - 8)) + 'px'
}
function closeEraserSettings(restoreFocus = false) {
  eraserDialog.close();
  $('erase').setAttribute('aria-expanded', 'false');
  if (restoreFocus) $('erase').focus()
}
$('erase').setAttribute('aria-controls', eraserDialog.id);
$('erase').setAttribute('aria-expanded', 'false');
showEraserSettings = () => {
  eraserDialog.show();
  positionEraserSettings();
  $('erase').setAttribute('aria-expanded', 'true')
};
const selectDesktopEraser = $('erase').onclick;
$('erase').onclick = () => {
  if (active !== null) return;
  if (eraserDialog.open) closeEraserSettings(true);
  else selectDesktopEraser()
};
$('closeEraser').onclick = () => closeEraserSettings(true);
eraserDialog.addEventListener('close', () => $('erase').setAttribute('aria-expanded', String(eraserDialog.open)));
document.addEventListener('pointerdown', event => {
  if (eraserDialog.open && !eraserDialog.contains(event.target) && !$('erase').contains(event.target))
    closeEraserSettings()
});
window.addEventListener('resize', () => {if (eraserDialog.open) positionEraserSettings()});
window.addEventListener('scroll', () => {if (eraserDialog.open) positionEraserSettings()}, true);
continuousInk = true;
// Desktop bounds work to display frames; mobile paints delivered pen batches immediately.
frameBatchedInk = true;
document.querySelectorAll('[data-icon]').forEach(el => el.insertAdjacentHTML('afterbegin', icon(glyphs[el.dataset.icon])));

function choice(parent, label, value, content, callback) {
  let b = document.createElement('button');
  b.type = 'button';
  b.title = label;
  b.setAttribute('aria-label', label);
  b.dataset.value = value;
  b.innerHTML = content;
  b.onclick = callback;
  $(parent).append(b);
  return b
}
for (let [name, value] of Object.entries(state.tools)) {
  let b = choice('brushes', name, value, icon(nibs[name] || glyphs.pen) + '<span></span>', () => {
    $('tool').value = value;
    $('tool').onchange();
    syncChrome()
  });
  b.className = 'brush';
  b.querySelector('span').textContent = name;
  b.title = name + ' (' + ($('brushes').children.length) + ')';
}
let swatchKey = '';
const snapToText = snapToTextControl();
$('swatches').after(snapToText.label);

function syncSwatches() {
  let key = $('tool').value + ':' + $('grayscale').checked;
  if (key === swatchKey) return;
  swatchKey = key;
  $('swatches').replaceChildren();
  for (let option of $('color').options) {
    let name = option.textContent,
      value = Number(option.value),
      tool = Number($('tool').value);
    let rgb = swatchColor(tool, value);
    let b = choice('swatches', name, value, '', () => {
      $('color').value = value;
      $('color').dispatchEvent(new Event('change'))
    });
    b.className = 'swatch';
    b.style.setProperty('--swatch', colorCss(rgb));
    b.style.setProperty('--check', rgb.reduce((a, b) => a + b, 0) < 350 ? '#fff' : '#203529');
  }
}
for (let [label, value] of Object.entries(state.widths)) {
  let b = choice('widths', label, value, '<i style="--weight:' + value + 'px"></i>', () => {
    $('width').value = value;
    saveWorkingBrush();
    syncChrome()
  });
  b.setAttribute('aria-label', label + ' stroke width');
}

function syncChrome() {
  snapToText.update();
  if (mode !== 'erase' && eraserDialog.open) closeEraserSettings();
  syncSwatches();
  const tool = Number($('tool').value);
  $('fixedIntensity').hidden = mode !== 'ink' || brushFor(tool).default_intensity === undefined;
  $('brushIntensity').value = Math.round(fixedBrushPressure(tool) * 100);
  showIntensity();
  for (let b of $('widths').children) {
    let fixed = brushFor(Number($('tool').value)).fixed_width;
    b.style.display = fixed && b.dataset.value !== '1' ? 'none' : '';
    b.title = fixed ? 'Fixed highlighter width' : Object.keys(state.widths)[Number(b.dataset.value) - 1];
    b.setAttribute('aria-label', b.title + ' stroke width');
  }
  for (let [group, id] of [
      ['brushes', 'tool'],
      ['swatches', 'color'],
      ['widths', 'width']
    ])
    for (let b of $(group).children) b.setAttribute('aria-pressed', String(Number(b.dataset.value) === Number($(id).value) && (group !== 'brushes' || mode === 'ink')));
  for (let id of ['ink', 'erase', 'select']) {
    $(id).classList.toggle('active', mode === id);
    $(id).setAttribute('aria-pressed', String(mode === id))
  }
  $('toolHint').textContent = mode === 'erase' ? (eraserKind === 'whole' ? 'Erase whole strokes' : 'Erase parts of strokes') : mode === 'select' ? 'Lasso strokes or images, then drag the box or its handles' : $('tool').selectedOptions[0]?.textContent || 'Choose your instrument';
  canvas.style.cursor = mode === 'select' ? 'move' : mode === 'erase' ? 'cell' : 'crosshair';
}
function showIntensity() {
  const input = $('brushIntensity');
  const label = input.value + '%';
  $('intensityValue').value = label;
  input.setAttribute('aria-valuetext', label);
}
$('brushIntensity').oninput = showIntensity;
$('brushIntensity').onchange = () => {
  const tool = Number($('tool').value), intensity = Number($('brushIntensity').value);
  if (active !== null) { syncChrome(); return; }
  if (intensity === Math.round(fixedBrushPressure(tool) * 100)) return;
  intensityByBrush.set(tool, intensity);
  send({op: 'brush-intensity', tool, intensity});
};
$('ink').onclick = () => {
  if (active !== null) return;
  mode = 'ink';
  selected.clear();
  draw();
  syncChrome()
};
for (let id of ['erase', 'select', 'tool']) {
  let handler = $(id)[id === 'tool' ? 'onchange' : 'onclick'];
  $(id)[id === 'tool' ? 'onchange' : 'onclick'] = () => {
    handler();
    if (id === 'tool') saveWorkingBrush();
    syncChrome()
  }
}
$('color').onchange = () => { saveWorkingBrush(); syncChrome() };
$('width').onchange = () => { saveWorkingBrush(); syncChrome() };
const grayChange = $('grayscale').onchange;
$('grayscale').onchange = () => {
  grayChange();
  syncChrome()
};
$('focus').onclick = () => {
  closeEraserSettings();
  document.body.classList.toggle('hide-toolbar')
};
let previewStart = 0;
function requestPagePreviews() {
  if (busy) return;
  $('morePages').disabled = true;
  $('overviewStatus').textContent = 'Loading thumbnails…';
  send({op: 'page-previews', start: previewStart})
}
$('pagesOverview').onclick = () => {
  if (busy || active !== null || $('pagesDialog').open) return;
  cancelTouchZoom();
  previewStart = 0;
  $('pagePreviews').replaceChildren();
  $('overviewCurrent').textContent = 'Current page: ' + (state.index + 1) + ' of ' + state.count;
  $('morePages').hidden = false;
  $('pagesDialog').showModal();
  requestPagePreviews()
};
$('closePages').onclick = () => $('pagesDialog').close();
$('morePages').onclick = requestPagePreviews;
$('overviewAdd').onclick = () => {
  if (busy) return;
  $('pagesDialog').close();
  send({op: 'add-page'})
};
window.notebookPagePreviews = rows => {
  if (!$('pagesDialog').open) return;
  for (let row of rows) {
    let card = document.createElement('button'), image = document.createElement('img'), caption = document.createElement('span');
    card.type = 'button';
    card.dataset.page = row.index;
    card.setAttribute('aria-label', 'Page ' + (row.index + 1) + (row.warning ? ': preview unavailable' : ''));
    card.setAttribute('aria-current', String(row.index === state.index));
    paintPagePreview(row, image);
    image.alt = '';
    caption.textContent = 'Page ' + (row.index + 1);
    card.append(image, caption);
    card.onclick = () => {
      if (busy) return;
      $('pagesDialog').close();
      send({op: 'page', index: row.index})
    };
    $('pagePreviews').append(card)
  }
  previewStart = rows.length ? rows.at(-1).index + 1 : previewStart;
  $('morePages').hidden = previewStart >= state.count;
  $('morePages').disabled = false;
  $('overviewStatus').textContent = ''
};
createZoomControls($('zoomControls'));
window.notebookViewState = () => ({
  toolbar: !document.body.classList.contains('hide-toolbar'),
  'dark-paper': darkNotebookPaper(),
  grayscale: $('grayscale').checked,
  finger: $('finger').checked
});
window.notebookDarkPaper = dark => {
  if (darkNotebookPaper() === !!dark) return;
  document.body.classList.toggle('dark-notebook-paper', !!dark);
  draw();
};
window.notebookUI = (name, value) => {
  if (active !== null) return;
  if (name === 'template') {
    openTemplatePicker();
    return
  }
  if (name === 'toolbar') {
    $('focus').click();
    return
  }
  if (name === 'dark-paper') {
    window.notebookDarkPaper(!darkNotebookPaper());
    return;
  }
  if (name === 'zoom') {
    setZoom(value);
    return
  }
  if (name === 'zoom-in' || name === 'zoom-out') {
    name === 'zoom-in' ? pageZoom.zoomIn() : pageZoom.zoomOut();
    return
  }
  if (['grayscale', 'finger'].includes(name)) {
    $(name).checked = !$(name).checked;
    $(name).dispatchEvent(new Event('change'));
    return
  }
  $(name)?.click();
};
window.notebookCommand = action => {
  if (active !== null) return;
  if (['undo', 'redo'].includes(action.op) && document.activeElement?.matches('input,textarea,[contenteditable=true]')) {
    document.execCommand(action.op);
    return
  }
  send(action);
};
// Shared rendering updates the model controls; keep visual choices in step.
const baseUpdate = window.notebookUpdate;
window.notebookUpdate = (next, error) => {
  baseUpdate(next, error);
  $('morePages').disabled = false;
  if (error && $('pagesDialog').open) $('overviewStatus').textContent = error;
  syncChrome()
};
document.addEventListener('pointerdown', e => {
  if ($('templatePicker').open || $('deleteLayerDialog')?.open) return;
  for (let panel of document.querySelectorAll('details'))
    if (panel.open && !panel.contains(e.target)) panel.open = false
});
document.addEventListener('keydown', e => {
  if ($('templatePicker').open || $('deleteLayerDialog')?.open) return;
  if (eraserDialog.open && e.key === 'Escape') {
    e.preventDefault();
    closeEraserSettings(true);
    return
  }
  if ($('pagesDialog').open) return;
  let key = e.key.toLowerCase(),
    command = e.metaKey || e.ctrlKey;
  if (command && !e.altKey && ['+', '=', '-', '0'].includes(key)) {
    e.preventDefault();
    if (key === '0') setZoom('page');
    else key === '-' ? pageZoom.zoomOut() : pageZoom.zoomIn();
    return
  }
  if (e.target.closest?.('input,select,textarea,[contenteditable=true]')) {
    if (command && key === 's') {
      e.preventDefault();
      window.notebookCommand({
        op: e.shiftKey ? 'save-as' : 'save'
      })
    }
    return
  }
  if (key === 'escape') {
    document.querySelectorAll('details').forEach(panel => panel.open = false);
    selected.clear();
    $('ink').click();
    return
  }
  // WebEngine can retain editing shortcuts; delegate keys it receives to the
  // same queue as native menu actions. Qt-consumed shortcuts never reach here.
  if (command && !e.altKey && ['s', 'z', 'y'].includes(key)) {
    e.preventDefault();
    let op = key === 's' ? (e.shiftKey ? 'save-as' : 'save') : key === 'y' || e.shiftKey ? 'redo' : 'undo';
    window.notebookCommand({
      op
    });
    return
  }
  if (command || e.altKey || e.shiftKey || e.repeat) return;
  if (/^[1-9]$/.test(key)) {
    e.preventDefault();
    $('brushes').children[Number(key) - 1]?.click();
    return
  }
  let target = {
    b: 'ink',
    e: 'erase',
    v: 'select'
  } [key];
  if (target) {
    e.preventDefault();
    $(target).click()
  }
});
syncChrome();
