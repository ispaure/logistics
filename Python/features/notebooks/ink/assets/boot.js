// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

$('grayscale').onchange = () => draw();
let resizeFrame = null, viewportResizePending = false;
function scheduleViewportResize() {
  if (resizeFrame !== null) return;
  resizeFrame = requestAnimationFrame(() => {
    resizeFrame = null;
    if (active === null) resize();
    else viewportResizePending = true
  })
}
new ResizeObserver(scheduleViewportResize).observe($('viewport'));
window.addEventListener('resize', scheduleViewportResize);
if (state.cutout_clipboard?.incoming) window.notebookRefreshCutout(state.cutout_clipboard, true);
if (state.background) {
  const initialPage = state, paper = $('paperWrap');
  paper.style.visibility = 'hidden';
  decodePageBackground(initialPage.background).then(image => {
    if (state.background === initialPage.background) mountPageBackground(image);
  }, () => {
    if (state.background === initialPage.background) {
      state.background = null;
      $('status').textContent = 'The PDF background could not be displayed.';
    }
  }).finally(() => {
    render();
    paper.style.visibility = '';
  });
} else render();
