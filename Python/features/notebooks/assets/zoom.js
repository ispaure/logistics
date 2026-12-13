// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

// All zoom paths resize the paper, never the toolbar or the document geometry.
const minZoom = .1, maxZoom = 4;
// Wheel notches and zoom buttons ease to their level (services/web_assets/smooth_zoom.js).
const pageZoom = createSmoothZoom({
  get: () => canvas.getBoundingClientRect().width / state.width,
  set: (zoom, anchor) => setZoom(String(zoom), anchor),
  min: minZoom, max: maxZoom,
});
let documentPaperView = null;
let appliedZoom = $('zoom').value;
let defaultViewportZoom = true, viewportZoomMemory = null, resetViewportPosition = true;
let historyCamera = null;
function mobileViewport() {
  return document.body.classList.contains('notebook-mobile')
}
function viewportCenterX(viewport, box) {
  const style = getComputedStyle(viewport);
  return box.left + (viewport.clientWidth + parseFloat(style.paddingLeft) - parseFloat(style.paddingRight)) / 2
}
function viewportLayoutKey() {
  const viewport = $('viewport');
  const style = getComputedStyle(viewport);
  return [viewport.clientWidth, viewport.clientHeight, style.paddingLeft, style.paddingRight, innerWidth, innerHeight,
    document.body.classList.contains('notebook-laptop')].join(':')
}
function historyLayout() {
  return [innerWidth, innerHeight, document.body.classList.contains('notebook-laptop')].join(':');
}
function rememberHistoryCamera() {
  const viewport = $('viewport'), box = viewport.getBoundingClientRect(), rect = canvas.getBoundingClientRect();
  if (!displayedPaperBounds || !rect.width) return;
  historyCamera = {page: state.page_id, layout: historyLayout(), paper: displayedPaperBounds,
    scale: rect.width / state.width, anchor: [rect.left - box.left, rect.top - box.top]};
}
function currentHistoryCamera() {
  if (historyCamera && (historyCamera.page !== state.page_id || historyCamera.layout !== historyLayout()))
    historyCamera = null;
  return historyCamera;
}
function restoreHistoryCamera(camera) {
  if (camera.anchor) {
    const viewport = $('viewport'), box = viewport.getBoundingClientRect(), rect = canvas.getBoundingClientRect();
    viewport.scrollLeft += rect.left - box.left - camera.anchor[0];
    viewport.scrollTop += rect.top - box.top - camera.anchor[1];
    camera.anchor = null;
  }
  resetViewportPosition = false;
  rememberViewportZoom();
}
function compactPaper() {
  return state.compact_paper || state.move_paper || {width: 821, height: 1460}
}
function fixedTemplateSize() {
  return state.template_editable && state.template_fixed_size
}
function compactTemplate() {
  return fixedTemplateSize() && state.template_settings.format === 'move'
}
function defaultViewportChoice() {
  if (fixedTemplateSize() || state.fit_pdf_page)
    return {view: compactTemplate() ? 'move' : 'pro', zoom: 'page'};
  if (!mobileViewport()) return {view: 'pro', zoom: 'fit'};
  if (document.body.classList.contains('notebook-laptop')) return {view: 'pro', zoom: 'fit'};
  if (innerWidth > innerHeight) {
    if (state.iphone_duo && innerHeight >= 560)
      return {view: 'pro', zoom: 'compact-height'};
    return {view: 'pro', zoom: 'fit'}
  }
  const widePortrait = state.iphone_duo ? innerWidth >= 650 : innerWidth >= 700;
  if (state.tablet === true || widePortrait)
    return {view: 'pro', zoom: 'page'};
  return {view: 'move', zoom: 'fit'}
}
function assignZoomValue(value) {
  value = String(value);
  if (![...$('zoom').options].some(option => option.value === value)) {
    let custom = $('customZoom');
    if (!custom) {
      custom = document.createElement('option');
      custom.id = 'customZoom';
      $('zoom').append(custom)
    }
    custom.value = value;
    custom.textContent = Number.isFinite(Number(value)) ? Math.round(Number(value) * 100) + '%' :
      value === 'fill' ? 'Fill screen' : 'Fit page'
  }
  $('zoom').value = value
}
function rememberViewportZoom() {
  const viewport = $('viewport'), box = viewport.getBoundingClientRect(), rect = canvas.getBoundingClientRect();
  if (!rect.width || !rect.height) return;
  viewportZoomMemory = {layout: viewportLayoutKey(), scale: rect.width / state.width,
    point: [(viewportCenterX(viewport, box) - rect.left) / rect.width,
      (box.top + viewport.clientHeight / 2 - rect.top) / rect.height]}
}
function captureViewportZoom() {
  if (!viewportZoomMemory || viewportZoomMemory.layout === viewportLayoutKey()) rememberViewportZoom();
  return {manual: !defaultViewportZoom, memory: viewportZoomMemory}
}
function explicitPageFraming() {
  return !defaultViewportZoom && ['page', 'fill'].includes($('zoom').value)
}
function pageZoomScale(zoom, widthFit, heightFit) {
  return zoom === 'fill' ? Math.min(Math.max(widthFit, heightFit), maxZoom) :
    Math.min(widthFit, heightFit, defaultViewportZoom && !mobileViewport() ? 1 : maxZoom)
}
function prepareViewportZoom() {
  const changed = viewportZoomMemory && viewportZoomMemory.layout !== viewportLayoutKey();
  // Explicit fit selections remain fits. Numeric zoom is the user's magnified
  // page scale, which should survive a new window/posture without snapping out.
  const previous = changed && !defaultViewportZoom && !['page', 'fit', 'fill'].includes($('zoom').value) ? viewportZoomMemory : null;
  if (changed && explicitPageFraming()) resetViewportPosition = true;
  if (defaultViewportZoom) {
    const choice = defaultViewportChoice();
    if (documentPaperView !== null) {
      choice.view = documentPaperView;
      if (documentPaperView === 'move' || choice.zoom === 'compact-height') choice.zoom = 'fit';
    }
    if (paperView !== choice.view || changed) resetViewportPosition = true;
    paperView = choice.view;
    if ($('paperView')) $('paperView').value = paperView;
    assignZoomValue(choice.zoom)
  } else if (previous) assignZoomValue(previous.scale);
  return previous
}
function finishViewportZoom(previous) {
  const viewport = $('viewport'), rect = canvas.getBoundingClientRect(), box = viewport.getBoundingClientRect();
  if (previous) {
    viewport.scrollLeft += rect.left + previous.point[0] * rect.width - viewportCenterX(viewport, box);
    viewport.scrollTop += rect.top + previous.point[1] * rect.height - box.top - viewport.clientHeight / 2
  } else if (resetViewportPosition) {
    // Center the canonical Move strip independently of existing ink and the
    // full native page which remains reachable by panning.
    const paper = explicitPageFraming() ? $('paperWrap').getBoundingClientRect() : rect;
    viewport.scrollLeft += paper.left + paper.width / 2 - viewportCenterX(viewport, box);
    viewport.scrollTop = 0
  }
  resetViewportPosition = false;
  rememberViewportZoom()
}
function resetViewportZoom(resizeNow = true) {
  if (active !== null) return;
  defaultViewportZoom = true;
  viewportZoomMemory = null;
  historyCamera = null;
  resetViewportPosition = true;
  if (resizeNow) resize()
}
function restoreViewportZoom(snapshot) {
  defaultViewportZoom = !snapshot.manual;
  viewportZoomMemory = snapshot.memory;
  resize()
}
let zoomControlsTimer = null;
function revealZoomControls() {
  const controls = $('zoomControls');
  if (!mobileViewport() || !controls || document.body.classList.contains('tools-hidden')) return;
  controls.hidden = false;
  if (zoomControlsTimer !== null) clearTimeout(zoomControlsTimer);
  zoomControlsTimer = setTimeout(() => {
    controls.hidden = true;
    zoomControlsTimer = null
  }, 3000)
}
function updateZoomChrome(heightFitScale) {
  appliedZoom = $('zoom').value;
  const scale = canvas.getBoundingClientRect().width / state.width;
  const relative = heightFitScale ? scale / heightFitScale : 1;
  const label = mobileViewport() ? relative.toFixed(1) + '×' : Math.round(scale * 100) + '%';
  if ($('zoomLevel') && $('zoomLevel').textContent !== label) $('zoomLevel').textContent = label;
  if ($('zoomOut')) $('zoomOut').disabled = scale <= minZoom + .0001;
  if ($('zoomIn')) $('zoomIn').disabled = scale >= maxZoom - .0001;
  for (const [id, mode] of [['zoomPageFit', 'page'], ['zoomPageFill', 'fill']])
    $(id)?.setAttribute('aria-pressed', String(explicitPageFraming() && appliedZoom === mode))
}
function setPageFraming(mode) {
  if (active !== null) { $('zoom').value = appliedZoom; return }
  if (documentPaperView === null && !fixedTemplateSize()) {
    paperView = 'pro';
    if ($('paperView')) $('paperView').value = paperView
  }
  defaultViewportZoom = false;
  historyCamera = null;
  resetViewportPosition = true;
  viewportZoomMemory = null;
  assignZoomValue(mode);
  resize();
  revealZoomControls()
}
function setZoom(value, anchor = null, paperPoint = null, touch = null) {
  // A fit, pinch or typed zoom replaces any eased zoom still running.
  if (!pageZoom.applying) pageZoom.stop();
  if (active !== null) {
    $('zoom').value = appliedZoom;
    return
  }
  const numeric = Number(value);
  if (!['page', 'fit'].includes(value)) {
    if (!Number.isFinite(numeric) || numeric <= 0) return;
    value = String(Math.round(Math.min(maxZoom, Math.max(minZoom, numeric)) * 10000) / 10000);
  }
  const viewport = $('viewport'), box = viewport.getBoundingClientRect(), before = canvas.getBoundingClientRect();
  historyCamera = null;
  const x = anchor?.x ?? viewportCenterX(viewport, box),
    y = anchor?.y ?? box.top + viewport.clientHeight / 2;
  const px = paperPoint?.[0] ?? Math.max(0, Math.min(1, (x - before.left) / before.width)),
    py = paperPoint?.[1] ?? Math.max(0, Math.min(1, (y - before.top) / before.height));
  // Promote the default phone strip to the full page when the user zooms.
  // Form templates keep their selected paper bounds while zooming.
  if (documentPaperView === null && defaultViewportZoom && mobileViewport() &&
      !fixedTemplateSize() && !['page', 'fit'].includes(value)) {
    paperView = 'pro';
    if ($('paperView')) $('paperView').value = paperView
  }
  defaultViewportZoom = false;
  resetViewportPosition = false;
  if (touch) value = String(touchFitScale(Number(value), touch));
  const zoomChanged = ['page', 'fit'].includes(value) ? value !== appliedZoom :
    Math.abs(Number(value) - before.width / state.width) > .0001;
  assignZoomValue(value);
  // This explicit zoom has its own anchor; it must not restore a stale layout
  // snapshot if the user pinches just after an orientation change.
  viewportZoomMemory = null;
  resize();
  const after = canvas.getBoundingClientRect();
  viewport.scrollLeft += after.left + px * after.width - x;
  viewport.scrollTop += after.top + py * after.height - y;
  rememberViewportZoom();
  if (zoomChanged) revealZoomControls()
}
// Buttons, keys and menus step the zoom and ease there.
function zoomBy(factor, anchor = null) {
  pageZoom.by(factor, anchor)
}
// A native trackpad magnify follows the fingers directly.
window.notebookNativeZoom = (factor, x, y) => {
  if (document.elementFromPoint(x, y)?.closest('#viewport'))
    setZoom(canvas.getBoundingClientRect().width / state.width * factor, {x, y})
};
function createZoomControls(container) {
  container.id = 'zoomControls';
  container.className = 'zoom-controls';
  container.setAttribute('role', 'group');
  container.setAttribute('aria-label', 'Page zoom');
  container.innerHTML = `<button id="zoomOut" type="button" aria-label="Zoom out" title="Zoom out">−</button>
    <output id="zoomLevel" aria-label="Current zoom"></output>
    <button id="zoomIn" type="button" aria-label="Zoom in" title="Zoom in">+</button>
    <button id="zoomPageFit" class="zoom-framing" type="button" title="Fit page" aria-label="Fit page">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 4H4v4m12-4h4v4M4 16v4h4m12-4v4h-4"/><rect x="8.5" y="7" width="7" height="10" rx="1"/></svg>
    </button>
    <button id="zoomPageFill" class="zoom-framing" type="button" title="Fill screen" aria-label="Fill screen">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 4H4v4m12-4h4v4M4 16v4h4m12-4v4h-4M8 8l-4-4m12 4 4-4M8 16l-4 4m12-4 4 4"/><rect x="9" y="9" width="6" height="6" rx="1"/></svg>
    </button>
    <button id="zoomFit" type="button" title="Reset zoom" aria-label="Reset zoom">Reset</button>`;
  $('zoomOut').onclick = () => pageZoom.zoomOut();
  $('zoomIn').onclick = () => pageZoom.zoomIn();
  $('zoomPageFit').onclick = () => setPageFraming('page');
  $('zoomPageFill').onclick = () => setPageFraming('fill');
  $('zoomFit').onclick = () => {
    if (active !== null) return;
    resetViewportZoom();
    revealZoomControls()
  };
  container.hidden = mobileViewport();
  updateZoomChrome()
}
$('zoom').onchange = () => {
  const value = $('zoom').value;
  if (value === 'page' || value === 'fill') setPageFraming(value);
  else setZoom(value)
};
const zoomViewport = $('viewport');
zoomViewport.addEventListener('scroll', () => {
  if (!viewportZoomMemory || viewportZoomMemory.layout === viewportLayoutKey()) rememberViewportZoom()
}, {passive: true});
let trackpadGesture = null;
zoomViewport.addEventListener('wheel', event => {
  if (!(event.ctrlKey || event.metaKey) || !event.deltaY) return;
  event.preventDefault();
  if (trackpadGesture) return;
  pageZoom.wheel(event, {x: event.clientX, y: event.clientY})
}, {passive: false});
// Safari reports trackpad pinches as GestureEvents; Chromium uses Ctrl+wheel.
zoomViewport.addEventListener('gesturestart', event => {
  event.preventDefault();
  if (active !== null || touchContacts.size) return;
  const rect = canvas.getBoundingClientRect();
  trackpadGesture = {scale: rect.width / state.width,
    point: [(event.clientX - rect.left) / rect.width, (event.clientY - rect.top) / rect.height]}
}, {passive: false});
zoomViewport.addEventListener('gesturechange', event => {
  event.preventDefault();
  // iOS also reports finger pinches as GestureEvents; the pointer pinch owns those.
  if (trackpadGesture && !touchContacts.size) setZoom(trackpadGesture.scale * event.scale,
    {x: event.clientX, y: event.clientY}, trackpadGesture.point)
}, {passive: false});
zoomViewport.addEventListener('gestureend', event => {
  event.preventDefault();
  trackpadGesture = null
}, {passive: false});

const touchContacts = new Map();
let touchPinch = null, pinchFrame = null, touchZoomBlocked = false, touchFitTimer = null;
function clearTouchFit() {
  if (touchFitTimer !== null) clearTimeout(touchFitTimer);
  touchFitTimer = null;
  $('paperWrap').classList.remove('fit-snapped')
}
function touchFitScale(scale, touch) {
  const space = pageViewportSpace(), paper = paperBounds();
  const fits = {width: space.width / paper.width, height: space.height / paper.height};
  const error = axis => Math.abs(scale / fits[axis] - 1);
  const available = axis => fits[axis] >= minZoom && fits[axis] <= maxZoom;
  // A wider exit band keeps the fit from flickering as finger spacing drifts.
  if (!(touch.fit && available(touch.fit) && error(touch.fit) <= .08)) {
    touch.fit = null;
    for (const axis of ['width', 'height']) {
      if (available(axis) && error(axis) <= .05 && (!touch.fit || error(axis) < error(touch.fit)))
        touch.fit = axis;
    }
  }
  $('paperWrap').classList.toggle('fit-snapped', touch.fit !== null);
  return touch.fit ? fits[touch.fit] : scale
}
function cancelTouchZoom() {
  if (touchContacts.has(active)) finish({pointerId: active}, true);
  if (pan && touchContacts.has(pan.id)) pan = null;
  if (pinchFrame !== null) cancelAnimationFrame(pinchFrame);
  pinchFrame = null;
  touchPinch = null;
  clearTouchFit();
  touchContacts.clear();
  touchZoomBlocked = false;
  trackpadGesture = null
}
function clearStaleTouches(event) {
  // A primary touch starts a new sequence, so any remembered finger is a
  // contact whose release never reached the viewport. Pairing with it would
  // measure the pinch against a fixed ghost point and can invert the zoom.
  if (event.pointerType === 'touch' && event.isPrimary && touchContacts.size &&
      !touchContacts.has(event.pointerId)) cancelTouchZoom()
}
function touchPair() {
  const pair = touchPinch.ids.map(id => touchContacts.get(id));
  if (pair.some(point => !point)) return null;
  return {x: (pair[0].x + pair[1].x) / 2, y: (pair[0].y + pair[1].y) / 2,
    distance: Math.hypot(pair[0].x - pair[1].x, pair[0].y - pair[1].y)}
}
function applyTouchPinch() {
  pinchFrame = null;
  if (!touchPinch) return;
  const pair = touchPair(), touch = touchPinch;
  if (!pair) return;
  if (!touch.mode) {
    const spread = pair.distance - touch.start.distance;
    const travel = Math.hypot(pair.x - touch.start.x, pair.y - touch.start.y);
    const threshold = Math.max(16, touch.start.distance * .14);
    if (Math.abs(spread) > Math.max(threshold, travel * 1.25)) {
      const rect = canvas.getBoundingClientRect();
      touch.mode = 'zoom';
      // Consume the initial dead zone so crossing it doesn't jump the page.
      touch.distance = Math.max(1, touch.start.distance + Math.sign(spread) * threshold);
      touch.scale = rect.width / state.width;
      touch.point = [(touch.last.x - rect.left) / rect.width, (touch.last.y - rect.top) / rect.height]
    } else if (travel >= 12 && travel >= Math.abs(spread)) {
      touch.mode = 'pan'
    }
  }
  if (touch.mode === 'zoom') {
    setZoom(touch.scale * Math.max(1, pair.distance) / touch.distance, pair, touch.point, touch)
  } else {
    zoomViewport.scrollLeft -= pair.x - touch.last.x;
    zoomViewport.scrollTop -= pair.y - touch.last.y
  }
  touch.last = pair
}
zoomViewport.addEventListener('pointerdown', event => {
  if (event.pointerType !== 'touch') return;
  clearStaleTouches(event);
  // Ignore palms while a pen or mouse stroke owns the page.
  if (active !== null && !touchContacts.has(active)) return;
  event.preventDefault();
  touchContacts.set(event.pointerId, {x: event.clientX, y: event.clientY});
  if (touchContacts.size >= 2 && !touchPinch) {
    // A second finger takes over the gesture without saving a finger-drawn preview.
    if (active !== null) finish({pointerId: active}, true);
    pan = null;
    touchZoomBlocked = true;
    clearTouchFit();
    touchPinch = {ids: [...touchContacts.keys()].slice(0, 2), mode: null, fit: null};
    touchPinch.start = touchPinch.last = touchPair()
  }
  if (touchZoomBlocked) {
    event.preventDefault();
    event.stopImmediatePropagation();
    if (event.isTrusted) zoomViewport.setPointerCapture(event.pointerId)
  } else if (event.target !== canvas && active === null) {
    beginPan(event, zoomViewport)
  }
}, {capture: true, passive: false});
zoomViewport.addEventListener('pointermove', event => {
  if (!touchContacts.has(event.pointerId)) return;
  touchContacts.set(event.pointerId, {x: event.clientX, y: event.clientY});
  if (!touchZoomBlocked) {
    if (event.target !== canvas && pan?.id === event.pointerId) canvas.onpointermove(event);
    return
  }
  event.preventDefault();
  event.stopImmediatePropagation();
  if (touchPinch && pinchFrame === null) pinchFrame = requestAnimationFrame(applyTouchPinch)
}, {capture: true, passive: false});
function finishTouchZoom(event) {
  if (!touchContacts.has(event.pointerId)) return;
  if (touchZoomBlocked) {
    if (pinchFrame !== null) {
      cancelAnimationFrame(pinchFrame);
      applyTouchPinch()
    }
    event.preventDefault();
    event.stopImmediatePropagation();
    if (touchPinch?.ids.includes(event.pointerId)) {
      if (touchPinch.fit && event.type === 'pointerup') touchFitTimer = setTimeout(clearTouchFit, 400);
      else clearTouchFit();
      touchPinch = null
    }
  } else if (event.target !== canvas && pan?.id === event.pointerId) {
    finish(event, event.type !== 'pointerup')
  }
  touchContacts.delete(event.pointerId);
  if (!touchContacts.size) touchZoomBlocked = false
}
for (const name of ['pointerup', 'pointercancel', 'lostpointercapture'])
  zoomViewport.addEventListener(name, finishTouchZoom, {capture: true, passive: false});
window.addEventListener('blur', cancelTouchZoom);

// Native desktop palette changes recolor chrome without reloading unsaved ink.
window.notebookAppearance = stylesheet => {
  let style = $('notebookAppearance');
  if (!style) {
    style = document.createElement('style');
    style.id = 'notebookAppearance';
    document.head.append(style)
  }
  style.textContent = stylesheet
};
