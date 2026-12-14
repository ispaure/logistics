// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

// The shared createSmoothZoom script that the notebook page inlines before zoom.js.
// The Python tests pipe in services.web_assets.smooth_zoom_script(), the exact page
// text with the shared zoom curve. Run by hand, the packaged file is read instead;
// it carries the same script with its default curve.
const fs = require('node:fs'), path = require('node:path');
let cached = null;
function smoothZoomSource() {
  if (cached !== null) return cached;
  const piped = process.stdin.isTTY ? '' : fs.readFileSync(0, 'utf8');
  cached = piped.trim() ? piped
    : fs.readFileSync(path.resolve(__dirname, '../../../../services/web_assets/smooth_zoom.js'), 'utf8');
  return cached;
}
module.exports = {smoothZoomSource};
