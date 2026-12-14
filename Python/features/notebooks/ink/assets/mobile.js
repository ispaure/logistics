// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

renderEraserChoices();
(function() {

  continuousInk = true;
  frameBatchedInk = !!state.frame_batched_ink;
  pageSwipe = true;
  const svg = icon,
    brushNib = value => nibs[Object.keys(state.tools).find(name => String(state.tools[name]) === String(value))] || glyphs.pen;
  const icons = {
    ...glyphs,
    back: glyphs.prev,
    pages: glyphs.panel,
    close: '<path d="m6 6 12 12M18 6 6 18"/>',
    hide: '<path d="m7 10 5 5 5-5M5 20h14"/>',
    scissors: '<circle cx="6" cy="7" r="3"/><circle cx="6" cy="17" r="3"/><path d="M8.6 8.8 20 18M8.6 15.2 20 6"/>',
    camera: '<path d="M4 8h3.5l2-3h5l2 3H20v11H4Z"/><circle cx="12" cy="13" r="3.5"/>',
    appearance: '<path d="M3 17l4-10 4 10M4.5 14h5m10.5 3v-4a2.5 2.5 0 0 0-4.5-1.5m4.5 2h-2.5a1.75 1.75 0 0 0 0 3.5h2.5"/>'
  };

  function iconButton(button, key, label, caption) {
    button.className = 'icon';
    button.style.touchAction = 'manipulation';
    button.innerHTML = svg(icons[key] || brushNib(key)) + (caption ? '<small>' + caption + '</small>' : '');
    button.setAttribute('aria-label', label);
    button.title = label;
    return button
  }

  function makeButton(key, label, handler, caption) {
    let b = document.createElement('button');
    b.type = 'button';
    b.onclick = handler;
    return iconButton(b, key, label, caption)
  }
  let header = document.querySelector('header'),
    old = document.createElement('div');
  while (header.firstChild) old.append(header.firstChild);
  let buttons = [...old.querySelectorAll('button')];
  const command = op => buttons.find(b => b.dataset.action === op);
  // Cache controls while detached so each original handler and input value survives.
  const ids = {};
  for (let el of old.querySelectorAll('[id]')) ids[el.id] = el;
  // The tool in use and the one before, for Apple Pencil's switch actions (notebookPencilAction).
  const pencilTools = {current: 'ink', previous: 'erase'};
  // Lasso and Images popups (toolMenu), closed with the other tool panels.
  const toolMenus = [];

  function control(id) {
    return ids[id] || $(id)
  }
  header.className = 'mobile-head';
  let railLeft = 0, railRight = 0;
  window.notebookViewportInsets = ([left, right, home] = [0, 0, 0]) => {
    const railChanged = left !== railLeft || right !== railRight;
    railLeft = left;
    railRight = right;
    document.body.style.setProperty('--notebook-rail-left', left + 'px');
    document.body.style.setProperty('--notebook-rail-right', right + 'px');
    document.body.style.setProperty('--notebook-home-bottom', home + 'px');
    if (railChanged) scheduleViewportResize();
    repositionToolPanels();
    if (presetMenu.open) presetMenu.close();
    if (!swipeAddPage.hidden) showSwipePage();
    selectionRender();
    return true;
  };
  window.notebookPortraitBand = enabled => {
    const usable = enabled === true && !!state.native_close && !!state.native_actions &&
      !document.body.classList.contains('native-drawing-tools');
    document.body.classList.toggle('notebook-portrait-band', usable);
    return usable
  };
  window.notebookPortraitBand(!!state.native_top_band);
  if (state.native_close) command('library').hidden = true;
  let more = makeButton('more', 'Notebook actions', e => sheet.hidden ? openSheet('document', e.currentTarget) : closeSheet());
  more.hidden = !!state.native_actions;
  header.append(iconButton(command('library'), 'close', 'Close document'), more);
  const identity = document.createElement('button');
  identity.id = 'notebookIdentity';
  identity.type = 'button';
  identity.innerHTML = '<span class="notebook-filename"></span><span class="notebook-storage"></span>';
  identity.setAttribute('aria-label', 'Document location');
  identity.onclick = () => send({op: 'document-location'});
  window.notebookTitleLayout = layout => {
    const canvasTitle = !!state.canvas_header && layout !== 'native';
    identity.hidden = !canvasTitle;
    header.classList.toggle('canvas-document-header', canvasTitle);
    header.dataset.titleLayout = layout;
    return true;
  };
  window.notebookTitleLayout(state.notebook_title_layout ?? 'auto');
  header.insertBefore(identity, more);
  let dock = document.createElement('nav');
  dock.className = 'mobile-dock';
  dock.setAttribute('aria-label', 'Drawing and page tools');
  header.insertBefore(dock, more);
  let tools = document.createElement('div');
  tools.className = 'mobile-tools';
  dock.append(tools);
  function toolGroup(label, ...controls) {
    const group = document.createElement('div');
    group.className = 'mobile-tool-group';
    group.setAttribute('role', 'group');
    group.setAttribute('aria-label', label);
    group.append(...controls);
    return group
  }
  let workingPreset, activePreset = null;
  let brushToggle = makeButton(17, 'Brush, color and width', () => {
    if (active === null) tapBrushSlot(brushToggle, workingPreset);
  }, 'Pen');
  brushToggle.id = 'brushToggle';
  brushToggle.setAttribute('aria-haspopup', 'dialog');
  brushToggle.setAttribute('aria-expanded', 'false');
  const presetButtons = document.createElement('div');
  presetButtons.className = 'preset-buttons';
  presetButtons.setAttribute('role', 'group');
  presetButtons.setAttribute('aria-label', 'Brush presets');
  const presetLimit = state.brush_preset_limit ?? 2;
  const presetMenu = document.createElement('dialog');
  presetMenu.id = 'brushPresetMenu';
  presetMenu.setAttribute('aria-label', 'Brush preset actions');
  const removePreset = document.createElement('button');
  removePreset.type = 'button';
  removePreset.textContent = 'Delete preset';
  presetMenu.append(removePreset);
  document.body.append(presetMenu);
  let presetMenuOpener = null;
  const addPreset = makeButton('plus', 'Add current brush preset', pinBrush);
  addPreset.id = 'addBrushPreset';
  addPreset.title = 'Add current brush preset';
  // Images only adds pictures, so it never shows as the tool in use; cutouts
  // belong to the lasso. The shared capture toggle stays as a hidden target.
  const imagesButton = makeButton('image', 'Add image', null, 'Images');
  imagesButton.id = 'imagesMenuButton';
  const captureHolder = document.createElement('div');
  captureHolder.hidden = true;
  captureHolder.append(control('capture'));
  document.body.append(captureHolder);
  tools.append(
    toolGroup('Brushes', brushToggle, presetButtons, addPreset),
    toolGroup('Editing tools', iconButton(control('erase'), 'erase', 'Erase', 'Erase'),
      iconButton(control('select'), 'select', 'Lasso', 'Lasso'), imagesButton),
    toolGroup('Edit history', iconButton(control('undo'), 'undo', 'Undo', 'Undo'),
      iconButton(control('redo'), 'redo', 'Redo', 'Redo'))
  );
  let hideTools = makeButton('hide', 'Hide tools', () => setToolsHidden(true));
  hideTools.id = 'hideTools';

  let restore = makeButton('pen', 'Show tools', () => setToolsHidden(false));
  restore.id = 'restoreTools';
  restore.hidden = true;
  document.body.append(restore);

  function setToolsHidden(hidden) {
    if (active !== null) return;
    if (presetMenu.open) presetMenu.close();
    document.body.classList.toggle('tools-hidden', hidden);
    restore.hidden = !hidden;
    (hidden ? restore : more.hidden ? brushToggle : more).focus({preventScroll: true})
  }
  let pages = document.createElement('div');
  pages.className = 'mobile-pages';
  pages.append(iconButton(control('prev'), 'back', 'Previous page'), control('pageinfo'), iconButton(control('next'), 'next', 'Next page'));
  let pagesToggle = makeButton('pages', 'Pages Overview', e => openSheet('pages', e.currentTarget), 'Pages Overview');
  pagesToggle.id = 'pagesToggle';
  let layersToggle = makeButton('layers', 'Page template and layers', e => openSheet('layers', e.currentTarget), 'Layers');
  layersToggle.id = 'layersToggle';
  if (state.pressure_stylus_only) {
    const actions = document.createElement('nav');
    actions.className = 'notebook-header-actions';
    actions.setAttribute('aria-label', 'Notebook page and view controls');
    for (const [key, label, panel] of [
      ['pages', 'Pages Overview', 'pages'],
      ['layers', 'Page template and layers', 'layers'],
      ['appearance', 'View and input', 'view']
    ]) {
      actions.append(makeButton(key, label, e => openSheet(panel, e.currentTarget)));
    }
    header.classList.add('notebook-combined-header');
    header.insertBefore(actions, more);
  }
  let backdrop = document.createElement('div');
  backdrop.id = 'mobileBackdrop';
  backdrop.hidden = true;
  document.body.append(backdrop);
  let sheet = document.createElement('section');
  sheet.id = 'mobileSheet';
  sheet.hidden = true;
  sheet.setAttribute('role', 'dialog');
  sheet.setAttribute('aria-modal', 'true');
  sheet.setAttribute('aria-labelledby', 'sheetTitle');
  sheet.innerHTML = '<div class="sheet-heading"><h2 id="sheetTitle"></h2></div><div class="sheet-scroll"></div>';
  document.body.append(sheet);
  let closer = makeButton('close', 'Close panel', closeSheet);
  sheet.firstChild.append(closer);
  let panels = {},
    returnFocus = null;
  const names = {
    brush: 'Writing tools',
    layers: 'Page template and layers',
    pages: 'Pages Overview',
    document: 'Notebook',
    view: 'View and input'
  };
  for (let key of Object.keys(names)) {
    let panel = document.createElement('div');
    panel.className = 'sheet-panel';
    panel.hidden = true;
    sheet.lastChild.append(panel);
    panels[key] = panel
  }

  function heading(panel, text) {
    let h = document.createElement('h3');
    h.textContent = text;
    panel.append(h)
  }

  function field(panel, text, el) {
    let label = document.createElement('label');
    label.className = 'field';
    label.append(document.createTextNode(text), el);
    panel.append(label)
  }

  function actions(panel, ops) {
    let row = document.createElement('div');
    row.className = 'sheet-actions';
    for (let op of ops) {
      let b = command(op);
      if (b) {
        row.append(b);
        if (op === 'delete-page') b.classList.add('danger')
      }
    }
    panel.append(row)
  }
  let bp = panels.brush;
  heading(bp, 'Brush');
  let grid = document.createElement('div');
  grid.className = 'brush-grid';
  bp.append(grid);
  heading(bp, 'Ink color');
  let swatches = document.createElement('div');
  swatches.className = 'swatches';
  bp.append(swatches);
  heading(bp, 'Stroke width');
  let widths = document.createElement('div');
  widths.className = 'widths';
  bp.append(widths);
  const strokeSample = document.createElement('span');
  strokeSample.className = 'stroke-sample';
  strokeSample.setAttribute('aria-hidden', 'true');
  strokeSample.innerHTML = svg('<path d="M1 15c6 4 13-8 22-5"/>');
  const graphiteSample = document.createElement('canvas');
  graphiteSample.width = 128;
  graphiteSample.height = 60;
  strokeSample.append(graphiteSample);
  widths.append(strokeSample);
  for (let [label, value] of Object.entries(state.widths)) {
    let b = document.createElement('button');
    b.title = label;
    b.setAttribute('aria-label', label + ' stroke');
    b.dataset.width = value;
    b.innerHTML = '<svg viewBox="0 0 60 32" aria-hidden="true"><path d="M16 16h28" fill="none" stroke="currentColor" stroke-linecap="round"/></svg><small></small>';
    b.lastChild.textContent = label;
    b.onclick = () => {
      control('width').value = value;
      saveBrushSlot()
    };
    widths.append(b)
  }
  const intensityLabel = document.createElement('label');
  intensityLabel.className = 'brush-intensity';
  const intensity = document.createElement('input');
  intensity.type = 'range';
  intensity.min = '1';
  intensity.max = '100';
  intensity.id = 'brushIntensity';
  const intensityValue = document.createElement('span');
  intensity.setAttribute('aria-label', 'Stroke intensity');
  intensityLabel.append(document.createTextNode('Intensity'), intensity, intensityValue);
  const snapToText = snapToTextControl();
  bp.append(intensityLabel, snapToText.label);
  intensity.oninput = () => {
    const {tool, color, width} = chosenInk();
    const pressure = Number(intensity.value) / 100;
    showIntensity(pressure);
    paintPressureSample(tool, color, width, pressure);
  };
  intensity.onchange = () => {
    const {tool} = chosenInk(), value = Number(intensity.value);
    if (active !== null) { sync(); return; }
    if (intensityByBrush.get(tool) === value) return;
    intensityByBrush.set(tool, value);
    if (state.brush_intensities) send({op: 'brush-intensity', tool, intensity: value});
    sync();
  };

  function showIntensity(pressure) {
    intensityValue.textContent = Math.round(pressure * 100) + '%';
    intensity.setAttribute('aria-valuetext', intensityValue.textContent);
  }

  function paintPressureSample(tool, color, width, pressure) {
    const target = graphiteSample.getContext('2d');
    const samples = [[16, 38, pressure], [40, 36, pressure], [66, 23, pressure], [90, 20, pressure], [112, 24, pressure]];
    const dark = darkNotebookPaper();
    target.fillStyle = dark ? 'black' : 'white';
    target.fillRect(0, 0, graphiteSample.width, graphiteSample.height);
    line({...nativeColor(tool, color), points: strokePoints(samples, tool, width)}, target, false, dark);
  }
  control('width').hidden = true;
  bp.append(control('width'));
  // Native-select backing values remain available to the common pointer engine.
  for (let id of ['tool', 'color']) {
    control(id).hidden = true;
    bp.append(control(id))
  }
  let lp = panels.layers;
  const layerRows = document.createElement('div');
  layerRows.id = 'layerRows';
  layerRows.className = 'layer-rows';
  layerRows.setAttribute('role', 'group');
  layerRows.setAttribute('aria-label', 'Layers');
  lp.append(control('layer'), layerRows);
  renderLayerRows();
  field(lp, 'New layer name', control('layerName'));
  lp.append(control('addLayer'), control('templateControls'));
  command('delete-page').setAttribute('onclick', "send({op:'delete-page'})");
  let pp = panels.pages;
  pp.append(pages);
  let go = document.createElement('form');
  go.className = 'page-jump';
  let pageNumber = document.createElement('input');
  pageNumber.type = 'number';
  pageNumber.min = '1';
  pageNumber.required = true;
  pageNumber.setAttribute('aria-label', 'Page number');
  let goButton = document.createElement('button');
  goButton.type = 'submit';
  goButton.textContent = 'Go to page';
  go.append(pageNumber, goButton);
  go.onsubmit = e => {
    e.preventDefault();
    let index = Number(pageNumber.value) - 1;
    if (Number.isInteger(index) && index >= 0 && index < state.count && !busy) {
      closeSheet();
      send({op: 'page', index})
    }
  };
  pp.append(go);
  const pageTemplateButton = document.createElement('button');
  pageTemplateButton.textContent = 'Change Template…';
  pageTemplateButton.id = 'pageTemplateButton';
  pageTemplateButton.onclick = openTemplatePicker;
  pp.append(pageTemplateButton);
  let previews = document.createElement('div');
  previews.className = 'page-previews';
  previews.setAttribute('aria-label', 'Page thumbnails');
  pp.append(previews);
  let morePages = document.createElement('button'), previewStart = 0;
  morePages.textContent = 'More pages';
  morePages.onclick = () => {
    morePages.disabled = true;
    send({op: 'page-previews', start: previewStart})
  };
  pp.append(morePages);
  let previewHint = document.createElement('p');
  previewHint.textContent = 'Previews include available page backgrounds and ink.';
  pp.append(previewHint);
  window.notebookPagePreviews = rows => {
    if (sheet.hidden || sheet.dataset.panel !== 'pages') return;
    for (let row of rows) {
      if (previews.querySelector('[data-page="' + row.index + '"]')) continue;
      let card = document.createElement('button'), image = document.createElement('img'), caption = document.createElement('span');
      card.dataset.page = row.index;
      card.setAttribute('aria-label', 'Page ' + (row.index + 1) + (row.warning ? ': preview unavailable' : ''));
      card.setAttribute('aria-current', String(row.index === state.index));
      paintPagePreview(row, image);
      image.alt = '';
      caption.textContent = String(row.index + 1);
      card.append(image, caption);
      card.onclick = () => {
        if (busy) return;
        closeSheet();
        send({op: 'page', index: row.index})
      };
      previews.append(card)
    }
    previewStart = rows.length ? rows[rows.length - 1].index + 1 : previewStart;
    morePages.hidden = previewStart >= state.count;
    morePages.disabled = false
  };
  heading(pp, 'Current page');
  actions(pp, ['add-page', 'duplicate-page', 'transfer']);
  heading(pp, 'Page order');
  actions(pp, ['move-page-earlier']);
  let later = command('move-page-later');
  if (later) pp.lastChild.append(later);
  heading(pp, 'Remove page');
  actions(pp, ['delete-page']);
  let dp = panels.document;
  const notebookTitle = control('title');
  dp.append(notebookTitle);
  let titleHold, titleTouch;
  function cancelTitleHold() {
    clearTimeout(titleHold);
    titleTouch = null;
  }
  notebookTitle.addEventListener('pointerdown', e => {
    cancelTitleHold();
    if (!e.isPrimary || e.button !== 0) return;
    titleTouch = {id: e.pointerId, x: e.clientX, y: e.clientY};
    titleHold = setTimeout(() => {
      cancelTitleHold();
      if (!sheet.hidden && sheet.dataset.panel === 'document') send({op: 'document-location'});
    }, 500);
  });
  notebookTitle.addEventListener('pointermove', e => {
    if (titleTouch && e.pointerId === titleTouch.id &&
        Math.hypot(e.clientX - titleTouch.x, e.clientY - titleTouch.y) > 8) cancelTitleHold();
  });
  for (const event of ['pointerup', 'pointercancel', 'pointerleave', 'lostpointercapture']) {
    notebookTitle.addEventListener(event, cancelTitleHold);
  }
  window.addEventListener('blur', cancelTitleHold);
  let shortcuts = document.createElement('div');
  shortcuts.className = 'sheet-actions sheet-shortcuts';
  for (let [button, label] of [
      [pagesToggle, 'Pages Overview'],
      [layersToggle, 'Layers']
    ]) {
    button.className = '';
    button.lastChild.textContent = label;
    shortcuts.append(button)
  }
  dp.append(shortcuts);
  heading(dp, 'File');
  actions(dp, ['save', 'save-as', 'export']);
  let files = document.createElement('div');
  files.className = 'sheet-actions';
  for (let [op, label] of [
      ['show-in-folder', 'Show in folder'],
      ['library', 'Close document'],
      ['delete-file', 'Delete document…']
    ]) {
    let b = document.createElement('button');
    b.textContent = label;
    b.dataset.fileAction = op;
    b.onclick = () => {
      closeSheet();
      send({
        op
      })
    };
    if (op === 'delete-file') b.className = 'danger';
    files.append(b)
  }
  dp.append(files);
  let viewToggle = document.createElement('button');
  viewToggle.textContent = 'View and input…';
  viewToggle.onclick = () => openSheet('view', more);
  viewToggle.className = 'view-options';
  dp.append(viewToggle);
  hideTools.onclick = () => {
    closeSheet();
    setToolsHidden(true)
  };
  hideTools.className = '';
  hideTools.append(document.createTextNode('Hide tools'));
  dp.append(hideTools);
  // The model still supports notebook metadata names for desktop/legacy files.
  // Mobile file renames belong to the file browser and retain the live binding.
  let legacyName = document.createElement('div');
  legacyName.hidden = true;
  legacyName.append(control('notebookName'));
  dp.append(legacyName);
  let vp = panels.view;
  const selectButton = control('select'), selectLasso = selectButton.onclick;
  const captureButton = control('capture'), toggleCapture = captureButton.onclick;
  // Small popups under the Lasso and Images buttons. A tap anywhere outside
  // closes them (dismissToolPanels) and is otherwise left untouched.
  function toolMenu(id, title, opener) {
    const dialog = document.createElement('dialog');
    dialog.id = id;
    dialog.className = 'tool-menu';
    dialog.setAttribute('aria-label', title);
    dialog.innerHTML = '<div class="tool-menu-body"><h2></h2><div class="eraser-types" role="group"></div></div>';
    dialog.querySelector('h2').textContent = title;
    dialog.querySelector('[role=group]').setAttribute('aria-label', title);
    dialog.opener = opener;
    opener.setAttribute('aria-haspopup', 'dialog');
    opener.setAttribute('aria-expanded', 'false');
    // The close event comes a task later; the opener's state follows at once.
    const retire = () => {
      dialog.anchor = null;
      opener.setAttribute('aria-expanded', 'false');
    };
    const close = dialog.close.bind(dialog);
    dialog.close = () => { close(); retire(); };
    dialog.addEventListener('close', retire);
    document.body.append(dialog);
    toolMenus.push(dialog);
    return dialog;
  }
  function menuChoice(menu, key, glyph, label, handler) {
    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.choice = key;
    button.innerHTML = svg(glyph) + '<span></span>';
    button.lastChild.textContent = label;
    button.onclick = () => {
      if (active !== null || busy) return;
      menu.close();
      handler();
      sync();
    };
    menu.querySelector('[role=group]').append(button);
    return button;
  }
  function openToolMenu(menu) {
    closeSheet(false);
    if (eraserDialog.open) eraserDialog.close();
    menu.anchor = nativeToolAnchor;
    menu.show();
    positionPanel(menu, menu.opener);
    menu.opener.setAttribute('aria-expanded', 'true');
    (menu.querySelector('[aria-pressed=true]') || menu.querySelector('button')).focus({preventScroll: true});
  }

  // The lasso remembers whether it last selected strokes or cut out images.
  // Tapping it picks that lasso; tapping it again while in use offers both.
  let lassoKind = 'select';
  const lassoMenu = toolMenu('lassoMenu', 'Lasso', selectButton);
  function useLasso(kind) {
    lassoKind = kind;
    if (kind === 'select' && mode !== 'select') selectLasso();
    else if (kind === 'capture' && mode !== 'capture') toggleCapture();
  }
  menuChoice(lassoMenu, 'select', icons.select, 'Select and move', () => useLasso('select'));
  menuChoice(lassoMenu, 'capture', icons.scissors, 'Cut out image', () => useLasso('capture'));
  selectButton.onclick = () => {
    if (active !== null || busy) return;
    if (lassoMenu.open) lassoMenu.close();
    else if (mode === 'select' || mode === 'capture') openToolMenu(lassoMenu);
    else {
      closeSheet(false);
      useLasso(lassoKind);
    }
    sync();
  };
  captureButton.onclick = event => {
    if (active !== null || busy) return;
    closeSheet(false);
    toggleCapture(event);
    sync();
  };

  // Images adds a picture from Photos or the camera (a file where neither is
  // offered), then switches to the cut-out lasso so the new image can be moved.
  const imagesMenu = toolMenu('imagesMenu', 'Add image', imagesButton);
  function arrangeImages() {
    if (mode !== 'capture') useLasso('capture');
  }
  const photoSources = (state.photo_sources || []).filter(source => ['photos', 'camera'].includes(source));
  for (const [source, glyph, label] of [['photos', icons.image, 'From Photos'], ['camera', icons.camera, 'Take photo']]) {
    if (!photoSources.includes(source)) continue;
    menuChoice(imagesMenu, source, glyph, label, () => {
      if (state.read_only || state.warning || state.password_required) return;
      arrangeImages();
      const {x, y, width, height} = paperBounds();
      send({op:'insert-photo', source, layer:$('layer').value, page_id:state.page_id, bounds:[x,y,width,height]});
    });
  }
  if (!photoSources.length) menuChoice(imagesMenu, 'file', icons.image, 'Choose image', () => {
    arrangeImages();
    $('imageFile').click();
  });
  imagesButton.onclick = () => {
    if (active !== null || busy) return;
    if (imagesMenu.open) imagesMenu.close();
    else openToolMenu(imagesMenu);
  };
  control('zoom').add(new Option('Fit page', 'page'));
  field(vp, 'Zoom', control('zoom'));
  const zoomControls = document.createElement('div');
  document.body.append(zoomControls);
  createZoomControls(zoomControls);
  let fingerLabel = document.createElement('label');
  fingerLabel.append(control('finger'), document.createTextNode('Draw with finger'));
  control('finger').addEventListener('change', sync);
  vp.append(fingerLabel);
  const constantPressure = document.createElement('input');
  constantPressure.type = 'checkbox';
  constantPressure.id = 'constantPenPressure';
  constantPressure.checked = constantPenPressure;
  constantPressure.onchange = () => {
    if (active !== null || busy) {
      constantPressure.checked = constantPenPressure;
      return
    }
    constantPenPressure = constantPressure.checked;
    sync()
  };
  const constantPressureLabel = document.createElement('label');
  constantPressureLabel.append(constantPressure, document.createTextNode('Constant stylus pressure (this open document)'));
  constantPressureLabel.hidden = !!(state.iphone_duo || state.pressure_stylus_only);
  vp.append(constantPressureLabel);
  const constantPressureHint = document.createElement('p');
  constantPressureHint.textContent = 'For pens without pressure sensitivity, including Apple Pencil (USB-C). Pressure stays fixed while enabled.';
  constantPressureHint.hidden = constantPressureLabel.hidden;
  vp.append(constantPressureHint);
  let grayLabel = document.createElement('label');
  grayLabel.append(control('grayscale'), document.createTextNode('Grayscale preview'));
  vp.append(grayLabel);
  const paperAppearance = document.createElement('select');
  paperAppearance.id = 'paperAppearance';
  for (const [value, label] of [['system', 'Follow system'], ['light', 'Light'], ['dark', 'Dark']])
    paperAppearance.add(new Option(label, value));
  field(vp, 'Paper appearance', paperAppearance);
  const systemPaper = matchMedia('(prefers-color-scheme: dark)');
  let appearance = state.paper_appearance ?? 'system';
  function refreshPaperAppearance() {
    const dark = appearance === 'dark' || (appearance === 'system' && systemPaper.matches);
    if (dark === darkNotebookPaper()) return;
    document.body.classList.toggle('dark-notebook-paper', dark);
    requestAnimationFrame(() => {
      warmSelectedGraphite();
      refreshPagePreviews(previews);
      sync();
      draw();
    });
  }
  function showPaperAppearance(value) {
    appearance = paperAppearance.value = value;
    refreshPaperAppearance();
  }
  showPaperAppearance(appearance);
  systemPaper.addEventListener('change', refreshPaperAppearance);
  paperAppearance.onchange = () => {
    if (active !== null || busy) {
      paperAppearance.value = appearance;
      return;
    }
    send({op: 'paper-appearance', appearance: paperAppearance.value});
  };
  window.notebookRefreshPaperAppearance = value => {
    if (busy) return false;
    showPaperAppearance(value);
    return true;
  };
  window.notebookPaperAppearanceUpdate = (value, error) => {
    showPaperAppearance(value);
    window.notebookBrushColorUpdate('');
    if (error) showNotice(error);
  };
  const paperPreview = document.createElement('select');
  paperPreview.id = 'paperPreview';
  paperPreview.add(new Option('Muted (default)', 'muted'));
  paperPreview.add(new Option('Vivid', 'vivid'));
  field(vp, 'Notebook colors', paperPreview);
  const paperPreviewHint = document.createElement('p');
  paperPreviewHint.className = 'helper';
  paperPreviewHint.textContent = 'Applies to all notebooks, including PDF backgrounds and page thumbnails.';
  vp.append(paperPreviewHint);
  const mutedPaper = () => document.body.classList.contains('muted-paper-preview');
  const showPaperPreview = muted => {
    document.body.classList.toggle('muted-paper-preview', muted);
    paperPreview.value = muted ? 'muted' : 'vivid';
  };
  showPaperPreview(mutedPaper());
  paperPreview.onchange = () => {
    const muted = paperPreview.value === 'muted';
    if (active !== null || busy) {
      showPaperPreview(mutedPaper());
      return;
    }
    send({op: 'paper-preview', muted});
  };
  window.notebookRefreshPaperPreview = muted => {
    if (busy) return false;
    showPaperPreview(muted);
    return true;
  };
  window.notebookPaperPreviewUpdate = (muted, error) => {
    showPaperPreview(muted);
    window.notebookBrushColorUpdate('');
    if (error) showNotice(error);
  };
  let hint = document.createElement('p');
  hint.textContent = 'Swipe left or right with a finger to change pages. Drag with two fingers to pan; pinch with two fingers to zoom. Swipe past the last page for the + Page button. On supported pens, pressure adjusts Ballpoint, Pencil, Mechanical Pencil, Marker, Paintbrush, Calligraphy and Shader. Grayscale changes the preview only.';
  vp.append(hint);
  dp.append(control('status'));
  let addPage = document.createElement('button');
  addPage.textContent = 'Add page';
  addPage.className = 'menu-add-page';
  addPage.title = 'Add a page after the current page';
  addPage.onclick = () => {
    closeSheet();
    send({op: 'add-page'})
  };
  const menuFooter = document.createElement('div');
  menuFooter.className = 'menu-footer';
  menuFooter.append(addPage);
  dp.append(menuFooter);

  const documentDropdown = new WebDropdown(sheet, more, {items: dp, close: () => closeSheet()});

  const laptopTools = document.createElement('section');
  laptopTools.id = 'laptopTools';
  laptopTools.setAttribute('aria-label', 'Notebook drawing settings');
  laptopTools.hidden = true;
  document.body.append(laptopTools);
  function measureToolbar() {
    document.body.style.setProperty('--notebook-toolbar-bottom',
      header.getBoundingClientRect().bottom + 'px')
  }
  const toolbarObserver = new ResizeObserver(measureToolbar);
  toolbarObserver.observe(header);
  window.addEventListener('resize', measureToolbar);
  measureToolbar();
  let fold = null, foldFrame = null;
  function applyFold() {
    foldFrame = null;
    // Never move the paper underneath a live pen contact.
    if (active !== null) { foldFrame = requestAnimationFrame(applyFold); return; }
    const enabled = !!fold;
    const zoomSnapshot = captureViewportZoom();
    closeSheet(false);
    if (eraserDialog.open) eraserDialog.close();
    document.body.classList.toggle('notebook-laptop', enabled);
    document.body.classList.remove('tools-hidden');
    restore.hidden = true;
    hideTools.hidden = enabled;
    laptopTools.hidden = !enabled;
    for (let key of ['brush', 'view', 'layers']) {
      (enabled ? laptopTools : sheet.lastChild).append(panels[key]);
      panels[key].hidden = !enabled;
    }
    if (enabled) {
      document.body.style.setProperty('--fold-top', (fold[0] * innerHeight) + 'px');
      document.body.style.setProperty('--fold-bottom', (fold[1] * innerHeight) + 'px');
    }
    restoreViewportZoom(zoomSnapshot);
  }
  window.notebookFold = geometry => {
    const nextFold = Array.isArray(geometry) && geometry.length === 2 &&
      geometry.every(Number.isFinite) && geometry[0] > 0 && geometry[1] >= geometry[0] && geometry[1] < 1 ? geometry : null;
    // Initial host geometry can arrive after the user opens a tool picker.
    // An already-flat canvas needs no reparenting or panel dismissal.
    if (fold === null && nextFold === null) return;
    fold = nextFold;
    if (foldFrame === null) foldFrame = requestAnimationFrame(applyFold);
  };

  function openSheet(key, opener) {
    if (active !== null) return;
    if (presetMenu.open) presetMenu.close();
    cancelTitleHold();
    cancelTouchZoom();
    if (fold && ['brush', 'layers', 'view'].includes(key)) {
      closeSheet(false);
      panels[key].scrollIntoView({block: 'nearest'});
      panels[key].querySelector('button,select,input')?.focus({preventScroll: true});
      return;
    }
    if (eraserDialog.open) eraserDialog.close();
    for (const menu of toolMenus) if (menu.open) menu.close();
    if (toolPanelOpener) closeSheet(false);
    returnFocus = opener || document.activeElement;
    for (let k of Object.keys(panels)) panels[k].hidden = k !== key && !(fold && panels[k].parentElement === laptopTools);
    $('sheetTitle').textContent = names[key];
    sheet.dataset.panel = key;
    const menu = key === 'document', floating = key === 'brush', nonmodal = menu || floating;
    sheet.setAttribute('role', menu ? 'menu' : 'dialog');
    sheet.setAttribute('aria-modal', String(!nonmodal));
    documentDropdown.deactivate();
    sheet.hidden = false;
    backdrop.hidden = nonmodal;
    closer.hidden = nonmodal;
    if (floating) {
      toolPanelOpener = opener?.matches('[data-preset]') ? opener : brushToggle;
      toolPanelOpener.setAttribute('aria-expanded', 'true');
      toolPanelAnchor = nativeToolAnchor;
      positionPanel(sheet, toolPanelOpener);
    }
    else {
      sheet.style.removeProperty('top');
      sheet.style.removeProperty('left')
    }
    sheet.lastChild.scrollTop = 0;
    if (key === 'pages') {
      pageNumber.max = String(state.count);
      pageNumber.value = String(state.index + 1);
      previews.replaceChildren();
      previewStart = 0;
      morePages.hidden = false;
      morePages.disabled = true;
      send({op: 'page-previews', start: 0})
    }
    header.inert = !nonmodal;
    dock.inert = !nonmodal;
    restore.inert = !nonmodal;
    zoomControls.inert = pageFeedback.inert = !nonmodal;
    $('viewport').inert = !nonmodal;
    if (menu) documentDropdown.activate();
    else (floating ? grid.querySelector('[aria-pressed=true]') || grid.firstElementChild : closer).focus({preventScroll: true})
  }

  // Native toolbar actions enter the same queue as canvas controls, preserving
  // pending ink and the normal save/delete/close guards.
  window.notebookNativeAction = name => {
    if (active !== null) return;
    if (Object.hasOwn(panels, name)) {
      openSheet(name, more);
    } else if (name === 'hide-tools') {
      closeSheet(false);
      setToolsHidden(true);
    } else if (['save', 'save-as', 'export', 'show-in-folder', 'document-location',
                'add-page', 'library', 'delete-file'].includes(name)) {
      closeSheet(false);
      send({op: name});
    }
  };

  // Apple Pencil double-tap or Pencil Pro squeeze, as chosen in Settings › Apple
  // Pencil (features/notebooks/mobile/pencil_actions.py reads UIKit's preferred action).
  // Switching tools moves between the pen, eraser and lasso the toolbar offers;
  // palettes open Writing tools. Capture counts as the lasso's Select tools.
  function notePencilTool() {
    const now = mode === 'capture' ? 'select' : mode;
    if (now !== pencilTools.current) {
      pencilTools.previous = pencilTools.current;
      pencilTools.current = now;
    }
  }
  function usePencilTool(next) {
    if (next === 'erase') selectEraser();
    else {
      mode = next;
      control('erase').classList.remove('active');
      control('select').classList.toggle('active', next === 'select');
      selected.clear();
      draw();
    }
    sync();
  }
  window.notebookPencilAction = action => {
    if (active !== null || busy || state.read_only || state.warning || state.password_required) return;
    notePencilTool();
    const {current, previous} = pencilTools;
    if (action === 'switchEraser')
      usePencilTool(current === 'erase' ? (previous === 'erase' ? 'ink' : previous) : 'erase');
    else if (action === 'switchPrevious')
      usePencilTool(previous === current ? (current === 'ink' ? 'erase' : 'ink') : previous);
    else if (['showColorPalette', 'showInkAttributes', 'showContextualPalette'].includes(action)) {
      if (mode !== 'ink') usePencilTool('ink');
      openSheet('brush', brushToggle);
    }
  };

  // Native drawing controls invoke these original DOM handlers and read
  // their real state. A short lease restores the DOM toolbar if the host stalls.
  let nativeToolsLease = null, nativeToolAnchor = null, toolPanelAnchor = null, toolPanelOpener = null, eraserPanelAnchor = null;
  window.notebookNativeTools = action => {
    // A retained/older host must never replace the unified canvas header.
    if (state.canvas_header) return JSON.stringify(null);
    clearTimeout(nativeToolsLease);
    const restoreTools = () => {
      // Keep paper geometry stable until every current contact/queued edit retires.
      if (active !== null || busy || queue.length) {
        nativeToolsLease = setTimeout(restoreTools, 100);
        return;
      }
      const changed = document.body.classList.contains('native-drawing-tools');
      document.body.classList.remove('native-drawing-tools');
      if (changed) resize();
    };
    if (action === false) { restoreTools(); return null; }
    const hidden = document.body.classList.contains('tools-hidden');
    const controls = {pen:brushToggle, ...window.notebookPresetTargets?.(), erase:control('erase'),
                      select:control('select'), images:imagesButton, undo:control('undo'), redo:control('redo')};
    const snapshot = () => JSON.stringify(Object.fromEntries(Object.entries(controls).map(([name, button]) => {
      const unavailable = active !== null || busy;
      const row = {disabled:!button || !!(button.disabled || header.inert || dock.inert || unavailable),
                   active:!unavailable && button?.getAttribute('aria-pressed') === 'true'};
      if (name === 'add-preset') row.visible = !button.hidden;
      if (name.startsWith('preset-')) {
        row.visible = !!button;
        if (button) {
          row.label = button.title;
          row.preset = button.dataset.brush.split(',').map(Number);
          row.preset_id = button.dataset.preset;
          row.rgb = button.dataset.nativeColor.match(/\d+/g).map(Number);
        }
      }
      return [name, row];
    })));
    if (hidden || active !== null || busy) {
      nativeToolsLease = setTimeout(restoreTools, 1500);
      return hidden || !document.body.classList.contains('native-drawing-tools')
        ? JSON.stringify(null) : snapshot();
    }
    if (action !== null) {
      if (!action || !Object.hasOwn(controls, action.name) || !Array.isArray(action.anchor)
          || action.anchor.length !== 4 || !action.anchor.every(Number.isFinite)
          || action.anchor[2] < 44 || action.anchor[3] < 44) throw new Error('Unknown native drawing tool');
      const target = controls[action.name], [x,y,width,height] = action.anchor;
      nativeToolAnchor = {left:x, top:y, right:x+width, bottom:y+height, width, height};
      try {
        if (target && !target.hidden && !target.disabled && !header.inert && !dock.inert &&
            (!action.preset || action.preset === target.dataset?.preset)) {
          dismissToolPanels(target);
          if (action.hold && target.dataset?.preset) showPresetActions(target);
          else if (!action.hold) target.click();
        }
      } finally { nativeToolAnchor = null; }
    }
    const changed = !document.body.classList.contains('native-drawing-tools');
    document.body.classList.add('native-drawing-tools');
    if (changed) resize();
    nativeToolsLease = setTimeout(restoreTools, 1500);
    return snapshot();
  };

  function closeSheet(restoreFocus = true) {
    cancelTitleHold();
    for (const menu of toolMenus) if (menu.open) menu.close();
    sheet.hidden = backdrop.hidden = true;
    documentDropdown.deactivate();
    toolPanelOpener?.setAttribute('aria-expanded', 'false');
    toolPanelOpener = null;
    toolPanelAnchor = null;
    header.inert = false;
    dock.inert = false;
    restore.inert = false;
    zoomControls.inert = pageFeedback.inert = false;
    $('viewport').inert = false;
    if (!restoreFocus) return;
    const fallback = more.hidden ? brushToggle : more;
    const target = returnFocus?.getClientRects().length ? returnFocus : fallback;
    if (target.getClientRects().length && getComputedStyle(target).visibility !== 'hidden') {
      target.focus({preventScroll: true});
    } else if (sheet.contains(document.activeElement)) {
      // Native controls live outside WebKit. Retire focus on the closed panel.
      document.activeElement.blur();
    }
  }
  backdrop.onclick = () => closeSheet();

  // Floating tool panels leave the initiating outside pointer event untouched.
  function positionPanel(panel, opener) {
    const nativeAnchor = panel === sheet ? toolPanelAnchor : panel === eraserDialog ? eraserPanelAnchor :
      toolMenus.includes(panel) ? panel.anchor : nativeToolAnchor;
    const anchor = nativeAnchor || opener.getBoundingClientRect();
    const width = panel.getBoundingClientRect().width;
    const top = Math.max(8, Math.min(anchor.bottom + 8, innerHeight - 64));
    const left = Math.max(railLeft + 8, Math.min(anchor.left, innerWidth - railRight - width - 8));
    panel.style.top = top + 'px';
    panel.style.left = left + 'px';
    panel.style.setProperty('--drawer-top', top + 'px');
    panel.style.setProperty('--drawer-notch', Math.max(14, Math.min(width - 14, anchor.left + anchor.width / 2 - left)) + 'px');
  }
  $('closeEraser').hidden = true;
  onEraserKindChanged = kind => {
    if (state.eraser_kind !== undefined) send({op: 'eraser-kind', kind});
  };
  showEraserSettings = () => {
    if (!sheet.hidden) closeSheet(false);
    for (const menu of toolMenus) if (menu.open) menu.close();
    eraserPanelAnchor = nativeToolAnchor;
    eraserDialog.show();
    positionPanel(eraserDialog, control('erase'));
    control('erase').setAttribute('aria-expanded', 'true')
  };
  eraserDialog.addEventListener('close', () => {
    if (eraserDialog.open) return;
    eraserPanelAnchor = null;
    control('erase').setAttribute('aria-expanded', 'false')
  });
  control('erase').setAttribute('aria-expanded', 'false');
  control('erase').onclick = () => {
    if (active !== null) return;
    if (eraserDialog.open) eraserDialog.close();
    else if (mode === 'erase') showEraserSettings();
    else selectEraser();
  };
  function dismissToolPanels(target) {
    if (presetMenu.open && !presetMenu.contains(target)) presetMenu.close();
    if (!sheet.hidden && sheet.dataset.panel === 'document' &&
        !sheet.contains(target) && !more.contains(target)) closeSheet(false);
    if (toolPanelOpener && !sheet.contains(target) && !toolPanelOpener.contains(target)) closeSheet(false);
    if (eraserDialog.open && !eraserDialog.contains(target) &&
        !control('erase').contains(target)) eraserDialog.close();
    for (const menu of toolMenus)
      if (menu.open && !menu.contains(target) && !menu.opener.contains(target)) menu.close();
  }
  function inSideRail(x) {
    return (railLeft > 0 && x < railLeft) || (railRight > 0 && x >= innerWidth - railRight);
  }
  window.clipNotebookControls = target => {
    if (!railLeft && !railRight) return;
    const box = canvas.getBoundingClientRect();
    if (!box.width) return;
    const scale = state.width / box.width;
    target.beginPath();
    target.rect((railLeft - box.left) * scale, 0, (innerWidth - railLeft - railRight) * scale, state.height);
    target.clip();
  };
  document.addEventListener('pointerdown', e => {
    if ($('templatePicker').open || $('deleteLayerDialog')?.open) return;
    if (inSideRail(e.clientX) && $('viewport').contains(e.target)) {
      cancelPageTouch();
      e.preventDefault();
      e.stopImmediatePropagation();
      return;
    }
    dismissToolPanels(e.target);
  }, true);
  const paper = control('paperWrap');
  paper.addEventListener('selectstart', e => e.preventDefault());
  paper.addEventListener('contextmenu', e => e.preventDefault());
  function clearPaperSelection() {
    const selection = window.getSelection();
    if (!selection || selection.isCollapsed) return;
    for (let i = 0; i < selection.rangeCount; i++) {
      const range = selection.getRangeAt(i);
      const node = range.commonAncestorContainer;
      const element = node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement;
      if (element?.closest('input,textarea,[contenteditable=true]')) continue;
      if (range.intersectsNode(paper)) {
        selection.removeAllRanges();
        break
      }
    }
  }
  document.addEventListener('selectionchange', clearPaperSelection);
  const startPointer = canvas.onpointerdown;
  canvas.onpointerdown = e => {
    if ($('templatePicker').open || $('deleteLayerDialog')?.open || inSideRail(e.clientX)) return;
    // The Android native pen bridge calls this handler directly.
    dismissToolPanels(canvas);
    // WebKit need not emit selectionchange for a programmatic/nonselectable
    // range. A drawing or palm contact also clears any stale paper selection.
    clearPaperSelection();
    startPointer(e)
  };
  window.addEventListener('resize', () => {
    if (presetMenu.open) presetMenu.close();
    if (fold) window.notebookFold(fold);
    repositionToolPanels();
  });
  function repositionToolPanels() {
    if (toolPanelOpener) positionPanel(sheet, toolPanelOpener);
    if (eraserDialog.open) positionPanel(eraserDialog, control('erase'));
    for (const menu of toolMenus) if (menu.open) positionPanel(menu, menu.opener);
  }
  dock.addEventListener('scroll', repositionToolPanels);
  document.addEventListener('keydown', e => {
    if ($('templatePicker').open || $('deleteLayerDialog')?.open) return;
    if (e.key === 'Escape' && presetMenu.open) {
      e.preventDefault();
      presetMenu.close();
      if (presetMenuOpener?.getClientRects().length) presetMenuOpener.focus({preventScroll: true});
      return;
    }
    if (e.key === 'Escape' && eraserDialog.open) {
      e.preventDefault();
      eraserDialog.close();
      control('erase').focus()
    }
    const openMenu = toolMenus.find(menu => menu.open);
    if (e.key === 'Escape' && openMenu) {
      e.preventDefault();
      openMenu.close();
      openMenu.opener.focus({preventScroll: true});
      return;
    }
    if (sheet.hidden) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      closeSheet()
    }
    if (e.key === 'Tab' && !toolPanelOpener) {
      let focus = [...sheet.querySelectorAll('button,input,select')].filter(el => !el.disabled && el.getClientRects().length);
      let first = focus[0],
        last = focus[focus.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus()
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus()
      }
    }
  });
  // Close the sheet before structural/native actions; keep ink choices open for
  // combining brush, color and width without repeated menu trips.
  sheet.addEventListener('click', e => {
    let b = e.target.closest('button');
    if (b && b.dataset.action && b.dataset.action !== 'add-layer') closeSheet()
  });

  // Previews show ink as the page draws it (black reads white on dark paper);
  // the chosen native colour, and what is saved, stay the same.
  function paletteColor(tool, color) {
    let native = nativeColor(tool, color),
      rgba = native.color_rgba || (tool === 18 ? state.native_highlights[native.color] : null);
    let rgb = rgba ? rgba.slice(0, 3) : [1, 3, 5].map(i => parseInt((palette[native.color] || '#000000').slice(i, i + 2), 16));
    rgb = displayedInkRgb(rgb, tool, darkNotebookPaper());
    let alpha = rgba ? rgba[3] / 255 : 1;
    return colorCss(rgb.map(v => Math.round(v * alpha + 255 * (1 - alpha))))
  }

  function colorDisc(color, extra = '') {
    const disc = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    disc.setAttribute('viewBox', '0 0 28 28');
    disc.setAttribute('aria-hidden', 'true');
    disc.setAttribute('class', 'color-disc ' + extra);
    disc.style.forcedColorAdjust = 'none';
    const circle = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
    circle.setAttribute('cx', '14');
    circle.setAttribute('cy', '14');
    circle.setAttribute('r', '12');
    circle.style.setProperty('fill', color, 'important');
    disc.append(circle);
    return disc
  }

  function currentPreset() {
    const {tool, color, width} = chosenInk();
    return [tool, color, width];
  }

  function pinBrush() {
    if (active !== null || addPreset.hidden || queue.some(action => action.op === 'add-brush-preset')) return;
    if (toolPanelOpener) closeSheet(false);
    send({op: 'add-brush-preset', preset: currentPreset()});
  }

  function showPresetActions(button) {
    if (active !== null || !button.isConnected || (presetMenu.open && presetMenuOpener === button)) return;
    if (!sheet.hidden) closeSheet(false);
    if (eraserDialog.open) eraserDialog.close();
    presetMenuOpener = button;
    if (!presetMenu.open) presetMenu.show();
    positionPanel(presetMenu, button);
    removePreset.setAttribute('aria-label', 'Delete preset ' + button.title);
    removePreset.onclick = () => {
      presetMenu.close();
      if (active === null) send({op: 'remove-brush-preset', id: button.dataset.preset});
    };
    removePreset.focus({preventScroll: true});
  }

  function bindPresetHold(button) {
    button.style.touchAction = 'pan-x';
    let timer, start, held = false;
    const cancel = () => {
      clearTimeout(timer);
      start = null;
    };
    button.addEventListener('pointerdown', event => {
      if (!event.isPrimary || event.button !== 0) return;
      held = false;
      start = [event.clientX, event.clientY];
      timer = setTimeout(() => {
        held = true;
        showPresetActions(button);
      }, 500);
    });
    button.addEventListener('pointermove', event => {
      if (start && Math.hypot(event.clientX - start[0], event.clientY - start[1]) > 10) cancel();
    });
    for (const event of ['pointerup', 'pointercancel', 'pointerleave']) button.addEventListener(event, cancel);
    button.addEventListener('contextmenu', event => {
      event.preventDefault();
      cancel();
      held = true;
      showPresetActions(button);
    });
    button.addEventListener('keydown', event => {
      if (event.key === 'Delete' || event.key === 'ContextMenu' || (event.shiftKey && event.key === 'F10')) {
        event.preventDefault();
        showPresetActions(button);
      }
    });
    button.onclick = event => {
      if (held && event.detail !== 0) return;
      if (active === null) tapBrushSlot(button, presetFor(button.dataset.preset));
    };
  }

  function tapBrushSlot(button, preset) {
    if (toolPanelOpener === button) {
      closeSheet();
      return;
    }
    if (!sheet.hidden) closeSheet(false);
    const key = button.dataset.preset || null;
    if (mode === 'ink' && activePreset === key) {
      openSheet('brush', button);
      return;
    }
    if (eraserDialog.open) eraserDialog.close();
    for (const menu of toolMenus) if (menu.open) menu.close();
    if (!preset) return;
    activePreset = key;
    applyBrushSlot(preset, true);
    selected.clear();
    draw();
    sync();
  }

  function applyBrushSlot([tool, color, width], activate = false) {
    rememberBrushOptions = false;
    control('tool').value = tool;
    if (activate) control('tool').onchange();
    else brushOptions();
    control('color').value = color;
    control('width').value = width;
    rememberBrushOptions = activePreset === null;
  }

  function visiblePresets() {
    const updates = new Map(queue.filter(action => action.op === 'update-brush-preset')
      .map(action => [action.id, action.preset]));
    return (state.brush_presets || []).map(entry => ({
      id: entry.id, brush: updates.get(entry.id) || entry.brush
    }));
  }

  function presetFor(id) {
    return visiblePresets().find(entry => entry.id === id)?.brush;
  }

  function saveBrushSlot() {
    const brush = currentPreset();
    if (activePreset === null) saveWorkingBrush();
    else if (presetFor(activePreset)?.join(',') !== brush.join(',')) {
      send({op: 'update-brush-preset', id: activePreset, preset: brush});
    }
    sync();
  }

  function restoreBrushSlot() {
    if (activePreset === null) return;
    const brush = presetFor(activePreset);
    if (brush) applyBrushSlot(brush);
    else {
      activePreset = null;
      applyBrushSlot(workingPreset);
    }
  }

  if (state.brush_preset_limit) {
    window.notebookPresetTargets = () => ({
      'preset-0': presetButtons.children[0],
      'preset-1': presetButtons.children[1],
      'add-preset': addPreset
    });
  }

  function syncPresets() {
    const presets = visiblePresets();
    const ids = new Set(presets.map(entry => entry.id));
    for (const button of [...presetButtons.children]) {
      if (ids.has(button.dataset.preset)) continue;
      if (toolPanelOpener === button) closeSheet(false);
      if (presetMenuOpener === button && presetMenu.open) presetMenu.close();
      button.remove();
    }
    for (const [index, {id, brush}] of presets.entries()) {
      let button = [...presetButtons.children].find(b => b.dataset.preset === id);
      if (!button) {
        button = makeButton(brush[0], 'Brush preset', null);
        button.dataset.preset = id;
        bindPresetHold(button);
        button.setAttribute('aria-haspopup', 'dialog');
        button.setAttribute('aria-keyshortcuts', 'Delete Shift+F10');
        button.setAttribute('aria-expanded', 'false');
      }
      if (presetButtons.children[index] !== button) {
        presetButtons.insertBefore(button, presetButtons.children[index] || null);
      }
      const paper = darkNotebookPaper() ? 'dark' : 'light';
      if (button.dataset.brush !== brush.join(',') || button.dataset.paper !== paper) {
        const [tool, color, width] = brush;
        const brushName = Object.keys(state.tools).find(name => state.tools[name] === tool);
        const colorName = Object.keys(state.colors).find(name => state.colors[name] === color);
        const fixed = brushFor(tool).fixed_width;
        const widthName = fixed ? 'Fixed' : Object.keys(state.widths)[width - 1];
        button.dataset.brush = brush.join(',');
        button.dataset.paper = paper;
        button.dataset.nativeColor = paletteColor(tool, color);
        button.title = [brushName, colorName, widthName].join(' · ');
        button.setAttribute('aria-label', 'Use preset ' + button.title);
        button.innerHTML = svg(brushNib(tool));
        button.append(colorDisc(button.dataset.nativeColor, 'current-ink'));
        if (!fixed) {
          const marks = document.createElement('span');
          marks.className = 'preset-width';
          marks.setAttribute('aria-hidden', 'true');
          marks.textContent = '•'.repeat(width);
          button.append(marks);
        }
      }
      button.setAttribute('aria-pressed', String(mode === 'ink' && id === activePreset));
    }
    addPreset.hidden = presets.length >= presetLimit;
  }

  window.notebookBrushPresetUpdate = (presets, error) => {
    if (active !== null) {
      deferredUpdate = () => window.notebookBrushPresetUpdate(presets, error);
      return;
    }
    const action = queue[0];
    const removing = action?.op === 'remove-brush-preset';
    const restorePresetFocus = removing && (presetButtons.contains(document.activeElement) ||
      document.activeElement === removePreset || !document.activeElement?.getClientRects().length);
    state.brush_presets = presets;
    if (!error && action?.op === 'add-brush-preset' && action.preset.join(',') === currentPreset().join(',')) {
      activePreset = presets.at(-1)?.id ?? null;
    }
    window.notebookBrushColorUpdate('');
    restoreBrushSlot();
    sync();
    if (restorePresetFocus && !error) {
      (addPreset.hidden ? brushToggle : addPreset).focus({preventScroll: true});
    }
    if (error) showNotice(error);
  };
  window.notebookRefreshBrushPresets = presets => {
    if (active !== null || busy) return false;
    state.brush_presets = presets;
    restoreBrushSlot();
    sync();
    return true;
  };

  let toolSignature = '',
    colorSignature = '',
    storageSignature = '';

  function sync() {
    identity.firstChild.textContent = state.display_name ?? state.name;
    const storage = [state.storage_status || '', state.storage_icons || []];
    const signature = JSON.stringify(storage);
    if (signature !== storageSignature) {
      storageSignature = signature;
      const [label, icons] = storage;
      const glyphs = icons.map(paths => {
        const ns = 'http://www.w3.org/2000/svg';
        const glyph = document.createElementNS(ns, 'svg');
        glyph.setAttribute('viewBox', '0 0 24 24');
        glyph.setAttribute('aria-hidden', 'true');
        for (const path of paths) {
          const line = document.createElementNS(ns, 'polyline');
          line.setAttribute('points', path.map(point => point.join(',')).join(' '));
          glyph.append(line);
        }
        return glyph;
      });
      const caption = document.createElement('span');
      caption.textContent = label;
      identity.lastChild.replaceChildren(...glyphs, caption);
    }
    identity.title = [state.display_name ?? state.name, state.storage_status].filter(Boolean).join(' · ');
    pageNumber.max = String(state.count);
    if (document.activeElement !== pageNumber) pageNumber.value = String(state.index + 1);
    for (let card of previews.querySelectorAll('[data-page]')) card.setAttribute('aria-current', String(Number(card.dataset.page) === state.index));
    for (let b of document.querySelectorAll('[data-file-action]')) b.hidden = b.dataset.fileAction === 'show-in-folder' ? !state.has_source : b.dataset.fileAction === 'delete-file' ? !state.can_delete : false;
    command('save-as').textContent = state.notes_library ? 'Save a copy…' : 'Save As…';
    let t = control('tool'),
      c = control('color');
    const next = JSON.stringify(state.tools);
    if (toolSignature !== next) {
      toolSignature = next;
      grid.replaceChildren();
      for (let [name, value] of Object.entries(state.tools)) {
        let b = document.createElement('button');
        b.className = 'brush-card';
        b.dataset.tool = value;
        b.innerHTML = svg(brushNib(value));
        let label = document.createElement('span');
        label.textContent = name;
        b.append(label);
        b.setAttribute('aria-label', name);
        b.onclick = () => {
          t.value = value;
          t.onchange();
          selected.clear();
          draw();
          saveBrushSlot()
        };
        grid.append(b);

      }
    }
    const colors = t.value + ':' + darkNotebookPaper() + ':' + JSON.stringify([...c.options].map(o => [o.textContent, o.value]));
    if (colorSignature !== colors) {
      colorSignature = colors;
      swatches.replaceChildren();
      for (let option of c.options) {
        let b = document.createElement('button');
        b.className = 'swatch';
        b.dataset.color = option.value;
        b.title = option.textContent;
        b.setAttribute('aria-label', option.textContent + ' ink');
        b.append(colorDisc(paletteColor(Number(t.value), Number(option.value))));
        b.onclick = () => {
          c.value = option.value;
          c.dispatchEvent(new Event('change'));
          saveBrushSlot()
        };
        swatches.append(b);

      }
    }
    for (let b of grid.children) b.setAttribute('aria-pressed', String(b.dataset.tool === t.value));
    for (let b of swatches.children) b.setAttribute('aria-pressed', String(b.dataset.color === c.value));
    const ink = chosenInk();
    snapToText.update();
    const adjustPressure = brushFor(ink.tool).default_intensity !== undefined
      && !state.pressure_stylus_only && (state.iphone_duo || constantPenPressure || control('finger').checked);
    const pressure = fixedBrushPressure(ink.tool);
    intensityLabel.hidden = !adjustPressure;
    graphiteSample.hidden = !adjustPressure;
    strokeSample.querySelector('svg').toggleAttribute('hidden', adjustPressure);
    if (adjustPressure) {
      intensity.value = String(Math.round(pressure * 100));
      showIntensity(pressure);
      paintPressureSample(ink.tool, ink.color, ink.width, pressure);
    }
    const sample = strokeSample.querySelector('path');
    sample.style.stroke = paletteColor(ink.tool, ink.color);
    sample.style.strokeWidth = String(Math.min(7, Math.max(.9, brushFor(ink.tool).widths[ink.width - 1] * .4)));
    const fixed = brushFor(ink.tool).fixed_width;
    // A horizontal finger stroke also gives directional brushes a defined angle.
    const fingerSample = [[16, 16, pressure], [44, 16, pressure]];
    for (const button of widths.querySelectorAll('button')) {
      const width = Number(button.dataset.width);
      button.hidden = fixed && width !== 1;
      button.querySelector('path').setAttribute('stroke-width', strokePoint(fingerSample, 1, ink.tool, width)[3]);
      const label = fixed ? 'Fixed' : Object.keys(state.widths)[width - 1];
      button.title = label;
      button.lastChild.textContent = label;
      button.setAttribute('aria-label', label + ' stroke');
      button.setAttribute('aria-pressed', String(width === ink.width));
    }
    const current = [ink.tool, ink.color, ink.width];
    if (activePreset === null) workingPreset = current;
    // The unsaved brush slot retains its settings while a saved slot is in use.
    const [workingTool, workingColor, workingWidth] = workingPreset || current;
    const name = Object.keys(state.tools).find(label => state.tools[label] === workingTool);
    const colorName = Object.keys(state.colors).find(label => state.colors[label] === workingColor);
    const widthName = brushFor(workingTool).fixed_width ? 'Fixed' : Object.keys(state.widths)[workingWidth - 1];
    brushToggle.innerHTML = svg(brushNib(workingTool)) + '<small></small>';
    brushToggle.lastChild.textContent = name;
    brushToggle.append(colorDisc(paletteColor(workingTool, workingColor), 'current-ink'));
    brushToggle.title = [name, colorName, widthName].join(' · ');
    brushToggle.setAttribute('aria-label', 'Working brush ' + brushToggle.title);
    brushToggle.setAttribute('aria-pressed', String(mode === 'ink' && activePreset === null));
    // Exactly one tool reads as in use; commands such as Images, Undo and Redo never do.
    const lassoInUse = mode === 'select' || mode === 'capture';
    if (lassoInUse) lassoKind = mode;
    control('erase').setAttribute('aria-pressed', String(mode === 'erase'));
    control('erase').classList.toggle('active', mode === 'erase');
    selectButton.setAttribute('aria-pressed', String(lassoInUse));
    selectButton.classList.toggle('active', lassoInUse);
    const lassoName = lassoKind === 'capture' ? 'Lasso: cut out image' : 'Lasso: select and move';
    selectButton.title = lassoName;
    selectButton.setAttribute('aria-label', lassoName);
    for (const choice of lassoMenu.querySelectorAll('[data-choice]'))
      choice.setAttribute('aria-pressed', String(choice.dataset.choice === mode));
    notePencilTool();
    syncPresets();
  }
  for (let id of ['erase', 'select']) control(id).addEventListener('click', sync);
  control('grayscale').addEventListener('change', sync);
  let notice = document.createElement('div');
  notice.id = 'mobileNotice';
  notice.hidden = true;
  notice.setAttribute('role', 'alert');
  let noticeText = document.createElement('span');
  notice.append(noticeText, makeButton('close', 'Dismiss message', () => {
    notice.hidden = true
  }));
  document.body.append(notice);

  function showNotice(message) {
    noticeText.textContent = message;
    notice.hidden = false
  }
  const baseUpdate = window.notebookUpdate;
  window.notebookUpdate = function(next, error) {
    baseUpdate(next, error);
    if (error) showNotice(error)
  };
  const baseSend = send;
  send = function(action) {
    baseSend(action);
    if (!busy && control('status').textContent.includes('too large')) showNotice(control('status').textContent)
  };
  const baseRender = render;
  render = function() {
    baseRender();
    restoreBrushSlot();
    sync()
  };
  const refreshCutout = window.notebookRefreshCutout;
  window.notebookRefreshCutout = clipboard => {
    const updated = refreshCutout(clipboard);
    if (updated) sync();
    return updated;
  };
  restoreWorkingBrush();
  sync();
  window.notebookViewportInsets(state.notebook_viewport_insets);
  resize();
})();

// Native Boox preview is optional. The canonical pointer/brush/save path remains
// shared, including for every unsupported brush, color and editing mode.
(function() {
  if (!window.LogisticsBooxInk) return;
  let previous = '', scheduled = false;
  function configure() {
    scheduled = false;
    const r = canvas.getBoundingClientRect(), v = $('viewport').getBoundingClientRect(), ink = chosenInk();
    const visible = el => el && !el.hidden && el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden';
    const overlay = visible($('mobileSheet')) || !!document.querySelector('dialog[open]');
    const paper = $('paperWrap').getBoundingClientRect();
    const rect = [Math.max(0, r.left, v.left, paper.left), Math.max(0, r.top, v.top, paper.top),
      Math.min(innerWidth, r.right, v.right, paper.right), Math.min(innerHeight, r.bottom, v.bottom, paper.bottom)];
    const exclude = [...document.querySelectorAll('header,nav,#restoreTools')].filter(visible).map(el => {
      const b = el.getBoundingClientRect(); return [b.left, b.top, b.right, b.bottom]
    });
    const {rgb, alpha} = inkColor(nativeColor(ink.tool, ink.color), darkNotebookPaper());
    // Use the same displayed RGB (including grayscale) as the canonical canvas;
    // keep the selected native color ID unchanged for saving.
    const argb = 0xff000000 + rgb[0] * 65536 + rgb[1] * 256 + rgb[2];
    const brush = brushFor(ink.tool), baseWidth = brush.widths[ink.width - 1];
    const config = JSON.stringify({enabled: mode === 'ink' && [15, 17].includes(ink.tool) && alpha === 1 &&
      brush.colors.includes(ink.color) &&
      !overlay && !state.read_only && !state.warning && !pan && queue.length < 64 &&
      queue.every(a => a.op === 'stroke'), tool: ink.tool, color: ink.color, argb,
      width: baseWidth * (brush.display_width ?? 1) * r.width / state.width,
      baseWidth, pressureFactor: brush.pressure, pressureExponent: brush.exponent,
      rect, exclude, viewportWidth: innerWidth, viewportHeight: innerHeight,
      // Changing scene or layer cancels any outstanding native gesture.
      scene: [state.index, state.width, state.height, ink.layer]});
    if (config !== previous) { previous = config; window.LogisticsBooxInk.configure(config) }
  }
  function schedule() { if (!scheduled) { scheduled = true; requestAnimationFrame(configure) } }
  new MutationObserver(schedule).observe(document.body, {subtree: true, attributes: true, childList: true, characterData: true});
  new ResizeObserver(schedule).observe(canvas);
  document.addEventListener('change', schedule, true);
  document.addEventListener('click', schedule, true);
  document.addEventListener('pointerup', schedule, true);
  document.addEventListener('scroll', schedule, true);
  addEventListener('resize', schedule);
  schedule();
})();
