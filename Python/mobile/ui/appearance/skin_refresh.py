"""Native paper texture and coalesced scroll refresh, without frame capture."""

from functools import lru_cache
from time import monotonic
from weakref import WeakValueDictionary

from services.skins import media, paper


_apple = WeakValueDictionary()
_android = WeakValueDictionary()


def configure(app):
    old = getattr(app, '_paper_effect', None)
    profile = media.current().profile
    if not profile.simulate:
        if old is not None:
            old.dispose()
            app._paper_effect = None
        return
    if old is None:
        app._paper_effect = PaperEffect(app)
    elif not profile.refresh:
        old.clear_pulse()


def scrolled(widget):
    if not media.current().profile.refresh:
        return
    native = widget._impl.native
    if type(widget._impl).__module__.startswith('toga_iOS.'):
        from commonUtils.ui.native.keyboard import native_value
        window = native_value(native.window)
        effect = _apple.get(window.ptr.value) if window is not None else None
    else:
        from toga import App
        effect = _android.get(id(App.app))
    if effect is not None:
        effect.schedule()


def shifted(app):
    effect = getattr(app, '_paper_effect', None)
    if effect is not None and media.current().profile.refresh:
        effect.schedule()


@lru_cache(maxsize=1)
def _tile_png():
    from struct import pack
    from zlib import compress, crc32

    def chunk(kind, data):
        return pack('>I', len(data)) + kind + data + pack('>I', crc32(kind + data))

    row = bytes(13)
    dotted = bytes(5) + bytes((41, 40, 32, 17)) + bytes(4)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', pack('>IIBBBBB', 3, 3, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', compress(row + dotted + row)) + chunk(b'IEND', b''))


class PaperEffect:
    def __init__(self, app):
        self.app = app
        self.last = -1.0
        self.pending = None
        self.disposed = False
        self.apple = type(app._impl).__module__.startswith('toga_iOS.')
        if self.apple:
            self.install_ios()
        else:
            self.install_android()

    def install_ios(self):
        from rubicon.objc import ObjCClass
        from toga import Image

        window = self.root = self.app.main_window._impl.native
        _apple[window.ptr.value] = self
        self.overlay = ObjCClass('UIView').alloc().initWithFrame(window.bounds)
        self.overlay.autoresizingMask = 18  # flexible width and height
        self.overlay.userInteractionEnabled = False
        self.overlay.isAccessibilityElement = False
        texture = Image(src=_tile_png())._impl.native
        color = ObjCClass('UIColor')
        self.overlay.backgroundColor = color.colorWithPatternImage(texture)
        self.pulse_layer = ObjCClass('UIView').alloc().initWithFrame(self.overlay.bounds)
        self.pulse_layer.autoresizingMask = 18
        self.pulse_layer.backgroundColor = color.blackColor
        self.pulse_layer.layer.opacity = 0
        self.overlay.addSubview(self.pulse_layer)
        window.addSubview(self.overlay)

    def install_android(self):
        from android.graphics import Bitmap, Shader
        from android.graphics.drawable import BitmapDrawable
        from android.view import View
        from android.widget import FrameLayout
        from ..palette import argb

        activity = self.app._impl.native
        self.root = activity.getWindow().getDecorView()
        _android[id(self.app)] = self
        bitmap = Bitmap.createBitmap(3, 3, Bitmap.Config.ARGB_8888)
        bitmap.setPixel(1, 1, 0x11292820)
        texture = BitmapDrawable(activity.getResources(), bitmap)
        texture.setTileModeXY(Shader.TileMode.REPEAT, Shader.TileMode.REPEAT)
        self.overlay = FrameLayout(activity)
        self.overlay.setBackground(texture)
        self.overlay.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS)
        self.pulse_layer = View(activity)
        self.pulse_layer.setBackgroundColor(argb(paper.REFRESH_INK))
        self.pulse_layer.setAlpha(0)
        self.overlay.addView(self.pulse_layer, FrameLayout.LayoutParams(-1, -1))
        self.root.addView(self.overlay, FrameLayout.LayoutParams(-1, -1))

    def schedule(self):
        if self.disposed:
            return
        if self.pending is not None:
            self.pending.cancel()
        self.pending = self.app.loop.call_later(paper.REFRESH_IDLE_MS / 1000, self.pulse)

    def pulse(self):
        self.pending = None
        now = monotonic()
        privacy = getattr(self.app, 'screen_privacy', None)
        if (not media.current().profile.refresh or not getattr(self.app, 'scene_active', True)
                or any(getattr(privacy, flag, False) for flag in ('inactive', 'interrupted', 'shield', 'lock_gates'))
                or now - self.last < paper.REFRESH_COOLDOWN_MS / 1000):
            return
        if self.apple:
            from ctypes import CDLL, c_bool
            from rubicon.objc import ObjCClass

            reduced = CDLL(None).UIAccessibilityIsReduceMotionEnabled
            reduced.restype = c_bool
            if reduced():
                return
            animation = ObjCClass('CABasicAnimation').animationWithKeyPath('opacity')
            animation.fromValue = .115
            animation.toValue = 0
            animation.duration = paper.REFRESH_DURATION_MS / 1000
            self.pulse_layer.layer.addAnimation(animation, forKey='paperRefresh')
        else:
            from android.provider import Settings
            resolver = self.app._impl.native.getContentResolver()
            if Settings.Global.getFloat(resolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1.0) == 0:
                return
            self.pulse_layer.animate().cancel()
            self.pulse_layer.setAlpha(.115)
            self.pulse_layer.animate().alpha(0).setDuration(paper.REFRESH_DURATION_MS).start()
        self.last = now

    def clear_pulse(self):
        if self.pending is not None:
            self.pending.cancel()
            self.pending = None
        if self.apple:
            self.pulse_layer.layer.removeAnimationForKey('paperRefresh')
        else:
            self.pulse_layer.animate().cancel()
            self.pulse_layer.setAlpha(0)

    def dispose(self):
        if self.disposed:
            return
        self.disposed = True
        self.clear_pulse()
        if self.apple:
            _apple.pop(self.root.ptr.value, None)
            self.overlay.removeFromSuperview()
        else:
            _android.pop(id(self.app), None)
            self.root.removeView(self.overlay)
