// Smooth zoom shared by the web editors: rmdoc pages, canvas boards and the
// Notes graph. The curve comes from services/smooth_zoom.py, so the desktop
// PDF viewer zooms the same way. A mouse-wheel notch or a zoom button eases
// to the next level over a short animation instead of jumping; a trackpad
// pinch follows the fingers directly.
//
// An editor gives get() (its zoom now), set(zoom, anchor) (applies a zoom
// keeping anchor, in its own coordinates, fixed) and min/max (numbers or
// functions). Any zoom the editor makes itself should call stop() first, so
// a running animation never undoes a fit or a pinch.
//
// gestures(element, at, busy) adds WebKit's trackpad pinch: Safari and the
// iPad report it as gesturestart/gesturechange/gestureend with a cumulative
// scale instead of Ctrl+wheel. iOS also reports finger pinches that way, so an
// editor that follows fingers itself passes busy() to keep those.
const SMOOTH_ZOOM = /*SMOOTH_ZOOM_CONSTANTS*/{"notch": 1.1, "button": 1.2, "pinch": 0.01, "duration": 140, "notchPixels": 100, "maxNotches": 3};
// macOS sends a trackpad pinch as Ctrl+wheel without the Control key down;
// a held key means a real Ctrl+wheel from a mouse.
let smoothZoomControlHeld = false;
addEventListener('keydown', event => { if (event.key === 'Control') smoothZoomControlHeld = true }, true);
addEventListener('keyup', event => { if (event.key === 'Control') smoothZoomControlHeld = false }, true);
addEventListener('blur', () => { smoothZoomControlHeld = false });
function createSmoothZoom(options) {
  const read = value => typeof value === 'function' ? value() : value;
  const clamp = zoom => Math.min(read(options.max), Math.max(read(options.min), zoom));
  let target = null, anchor = null, frame = 0, last = 0, applying = false, pinchBase = null;
  function apply(zoom, at) {
    applying = true;
    try { options.set(zoom, at) } finally { applying = false }
  }
  function stop() {
    if (frame) cancelAnimationFrame(frame);
    frame = 0; target = null; last = 0
  }
  function tick(now) {
    frame = 0;
    const current = options.get();
    if (target === null || !(current > 0)) return stop();
    const elapsed = last ? Math.min(50, now - last) : 16;
    last = now;
    const remaining = Math.log(target / current);
    if (Math.abs(remaining) < .002) {
      const end = target;
      stop();
      apply(end, anchor);
      return
    }
    apply(current * Math.exp(remaining * (1 - Math.exp(-elapsed * 4.6 / SMOOTH_ZOOM.duration))), anchor);
    frame = requestAnimationFrame(tick)
  }
  function to(zoom, at = null) {
    if (globalThis.document?.documentElement?.hasAttribute?.('data-logistics-eink')) return now(zoom, at);
    target = clamp(zoom);
    anchor = at;
    // The first step lands at once, so the view answers without a frame of delay.
    if (!frame) { last = 0; tick(performance.now()) }
  }
  function by(factor, at = null) { to((target ?? options.get()) * factor, at) }
  function now(zoom, at = null) { stop(); apply(clamp(zoom), at) }
  function wheel(event, at = null) {
    // Safari may echo a gesture pinch as Ctrl+wheel; the gesture owns it.
    if (pinchBase !== null) return;
    const pixels = event.deltaY * (event.deltaMode === 1 ? 33 : event.deltaMode === 2 ? 800 : 1);
    if (!pixels) return;
    // A trackpad pinch arrives as Ctrl+wheel with small pixel steps and no key held.
    if (event.ctrlKey && !smoothZoomControlHeld && event.deltaMode === 0 && Math.abs(event.deltaY) < 50) {
      now(options.get() * Math.exp(-pixels * SMOOTH_ZOOM.pinch), at);
      return
    }
    // A mouse wheel eases by notches; each event moves at least a third of one,
    // since macOS mice can report only a few pixels per notch.
    const size = Math.max(1 / 3, Math.min(SMOOTH_ZOOM.maxNotches, Math.abs(pixels) / SMOOTH_ZOOM.notchPixels));
    by(Math.pow(SMOOTH_ZOOM.notch, -Math.sign(pixels) * size), at)
  }
  function gestures(element, at, busy = () => false) {
    const listen = (type, handler) => element.addEventListener(type, event => {
      event.preventDefault();
      handler(event)
    }, {passive: false});
    listen('gesturestart', () => {
      stop();
      pinchBase = busy() ? null : options.get()
    });
    listen('gesturechange', event => {
      if (pinchBase !== null && !busy() && event.scale > 0) now(pinchBase * event.scale, at(event))
    });
    listen('gestureend', () => { pinchBase = null });
  }
  return {
    to, by, now, wheel, stop, gestures,
    zoomIn: at => by(SMOOTH_ZOOM.button, at),
    zoomOut: at => by(1 / SMOOTH_ZOOM.button, at),
    // True while the animation itself is applying a zoom.
    get applying() { return applying },
    get animating() { return frame !== 0 },
    get pinching() { return pinchBase !== null },
  };
}
