"""Native paper texture and coalesced scroll refresh with transient ink masks."""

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
    else:
        old.recolor()
        if not profile.refresh and not profile.ghost:
            old.clear_pulse()


def scrolled(widget):
    if not (media.current().profile.refresh or media.current().profile.ghost):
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
        effect.schedule(capture=True)


def shifted(app):
    effect = getattr(app, '_paper_effect', None)
    if effect is not None:
        effect.schedule(capture=True)


def conceal(app):
    effect = getattr(app, '_paper_effect', None)
    if effect is not None:
        effect.clear_pulse()


class PaperEffect:
    def __init__(self, app):
        self.app = app
        self.last = -1.0
        self.pending = self.retire = None
        self.residue = None
        self.dark = None
        self.disposed = False
        self.apple = type(app._impl).__module__.startswith('toga_iOS.')
        if self.apple:
            self.install_ios()
        else:
            self.install_android()
        self.recolor()

    def install_ios(self):
        from rubicon.objc import ObjCClass

        window = self.root = self.app.main_window._impl.native
        _apple[window.ptr.value] = self
        view = ObjCClass('UIView')
        self.overlay = view.alloc().initWithFrame(window.bounds)
        self.overlay.autoresizingMask = 18  # flexible width and height
        self.overlay.userInteractionEnabled = False
        self.overlay.isAccessibilityElement = False
        self.overlay.clipsToBounds = True
        self.imprint_layer = ObjCClass('UIImageView').alloc().initWithFrame(self.overlay.bounds)
        self.imprint_layer.autoresizingMask = 18
        self.pulse_layer = view.alloc().init()
        self.pulse_layer.layer.opacity = 0
        self.overlay.addSubview(self.imprint_layer)
        self.overlay.addSubview(self.pulse_layer)
        window.addSubview(self.overlay)

    def install_android(self):
        from android.view import View
        from android.widget import FrameLayout, ImageView

        activity = self.app._impl.native
        self.root = activity.getWindow().getDecorView()
        _android[id(self.app)] = self
        self.overlay = FrameLayout(activity)
        self.overlay.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS)
        self.imprint_layer = ImageView(activity)
        self.imprint_layer.setScaleType(ImageView.ScaleType.FIT_XY)
        self.pulse_layer = View(activity)
        self.pulse_layer.setAlpha(0)
        self.overlay.addView(self.imprint_layer, FrameLayout.LayoutParams(-1, -1))
        self.overlay.addView(self.pulse_layer, FrameLayout.LayoutParams(-1, 1))
        self.root.addView(self.overlay, FrameLayout.LayoutParams(-1, -1))

    def recolor(self):
        if self.apple:
            dark = int(self.root.traitCollection.userInterfaceStyle) == 2
        else:
            dark = self.root.getResources().getConfiguration().uiMode & 0x30 == 0x20
        if dark == self.dark:
            return
        self.clear_pulse()
        self.dark = dark
        raw = paper.texture_png(dark)
        if self.apple:
            from rubicon.objc import ObjCClass
            from toga import Image

            native = Image(src=raw)._impl.native
            texture = ObjCClass('UIImage').imageWithCGImage(native.CGImage, scale=2., orientation=0)
            color = ObjCClass('UIColor')
            self.overlay.backgroundColor = color.colorWithPatternImage(texture)
            self.pulse_layer.backgroundColor = color.whiteColor if dark else color.blackColor
        else:
            from android.graphics import BitmapFactory, Shader
            from android.graphics.drawable import BitmapDrawable

            bitmap = BitmapFactory.decodeByteArray(raw, 0, len(raw))
            bitmap.setDensity(max(1, self.root.getResources().getDisplayMetrics().densityDpi * 2))
            texture = BitmapDrawable(self.root.getResources(), bitmap)
            texture.setTileModeXY(Shader.TileMode.REPEAT, Shader.TileMode.REPEAT)
            self.overlay.setBackground(texture)
            self.pulse_layer.setBackgroundColor(-1 if dark else -16777216)

    def visible(self):
        privacy = getattr(self.app, 'screen_privacy', None)
        return (not self.disposed and getattr(self.app, 'scene_active', True)
                and not any(getattr(privacy, flag, False) for flag in
                            ('inactive', 'interrupted', 'shield', 'lock_gates', 'scene_shielded')))

    def motion_allowed(self):
        if self.apple:
            from ctypes import CDLL, c_bool

            reduced = CDLL(None).UIAccessibilityIsReduceMotionEnabled
            reduced.restype = c_bool
            return not reduced()
        from android.provider import Settings
        resolver = self.app._impl.native.getContentResolver()
        return Settings.Global.getFloat(resolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1.0) != 0

    def sample(self):
        from .ink_imprint import android_residue, apple_residue

        privacy = getattr(self.app, 'screen_privacy', None)
        if (getattr(self.app, '_startup_in_progress', False) or not self.motion_allowed()
                or privacy is None or privacy.sensitive() or getattr(privacy, 'captured', False)):
            return
        if self.apple:
            self.overlay.setHidden(True)
        else:
            self.overlay.setVisibility(4)
        try:
            return (apple_residue if self.apple else android_residue)(self.root, self.dark)
        except (RuntimeError, TypeError, ValueError):
            return None
        finally:
            if self.apple:
                self.overlay.setHidden(False)
            else:
                self.overlay.setVisibility(0)

    def schedule(self, *, capture=False):
        profile = media.current().profile
        if not self.visible() or not (profile.refresh or profile.ghost):
            return
        if self.pending is None and monotonic() - self.last < paper.REFRESH_COOLDOWN_MS / 1000:
            return
        if self.pending is not None:
            self.pending.cancel()
        elif capture and profile.ghost:
            self.clear_imprint()
            self.residue = self.sample()
        self.pending = self.app.loop.call_later(paper.REFRESH_IDLE_MS / 1000, self.pulse)

    def pulse(self):
        self.pending = None
        if not self.visible() or not self.motion_allowed():
            self.clear_pulse()
            return
        profile = media.current().profile
        self.last = monotonic()
        if profile.ghost and self.residue is not None:
            self.fade_outgoing_ink()
        if profile.refresh:
            self.show_sweep()

    def fade_outgoing_ink(self):
        from .ink_imprint import android_outgoing, apple_outgoing

        after = self.sample()
        if after is None:
            self.clear_imprint()
            return
        erase_current = apple_outgoing if self.apple else android_outgoing
        try:
            self.residue = erase_current(self.residue, after)
        except (RuntimeError, TypeError, ValueError):
            self.residue = None
        finally:
            if not self.apple:
                after.recycle()
        if self.residue is not None:
            self.show_imprint()

    def show_imprint(self):
        if self.apple:
            from rubicon.objc import ObjCClass

            self.imprint_layer.image = self.residue
            self.imprint_layer.layer.opacity = 0
            animation = ObjCClass('CAKeyframeAnimation').animationWithKeyPath('opacity')
            animation.values = [paper.IMPRINT_ALPHA, paper.IMPRINT_ALPHA, .10, 0.]
            animation.keyTimes = [0., .12, .46, 1.]
            animation.duration = paper.IMPRINT_CLEAR_MS / 1000
            self.imprint_layer.layer.addAnimation(animation, forKey='paperImprint')
        else:
            self.imprint_layer.setImageBitmap(self.residue)
            self.imprint_layer.setAlpha(paper.IMPRINT_ALPHA)
            self.imprint_layer.animate().alpha(0).setStartDelay(paper.IMPRINT_HOLD_MS).setDuration(
                paper.IMPRINT_CLEAR_MS - paper.IMPRINT_HOLD_MS).start()
        self.retire = self.app.loop.call_later(paper.IMPRINT_CLEAR_MS / 1000, self.clear_imprint)

    def show_sweep(self):
        if self.apple:
            from rubicon.objc import CGRect, ObjCClass

            size = self.overlay.bounds.size
            band = max(2., size.height / 38)
            self.pulse_layer.frame = CGRect((0, size.height), (size.width, band))
            move = ObjCClass('CABasicAnimation').animationWithKeyPath('position.y')
            move.fromValue, move.toValue = -band, float(size.height) + band
            fade = ObjCClass('CABasicAnimation').animationWithKeyPath('opacity')
            fade.fromValue, fade.toValue = .10, 0.
            animation = ObjCClass('CAAnimationGroup').animation()
            duration = paper.REFRESH_DURATION_MS / 1000
            move.duration = fade.duration = animation.duration = duration
            animation.animations = [move, fade]
            self.pulse_layer.layer.addAnimation(animation, forKey='paperRefresh')
        else:
            self.pulse_layer.animate().cancel()
            params = self.pulse_layer.getLayoutParams()
            params.height = max(2, self.root.getHeight() // 38)
            self.pulse_layer.setLayoutParams(params)
            self.pulse_layer.setTranslationY(-params.height)
            self.pulse_layer.setAlpha(.10)
            self.pulse_layer.animate().translationY(self.root.getHeight()).alpha(0).setDuration(
                paper.REFRESH_DURATION_MS).start()

    def clear_imprint(self):
        if self.retire is not None:
            self.retire.cancel()
            self.retire = None
        if self.apple:
            self.imprint_layer.layer.removeAnimationForKey('paperImprint')
            self.imprint_layer.image = None
        else:
            self.imprint_layer.animate().cancel()
            self.imprint_layer.setImageDrawable(None)
            self.imprint_layer.setAlpha(0)
        self.residue = None

    def clear_pulse(self):
        if self.pending is not None:
            self.pending.cancel()
            self.pending = None
        self.clear_imprint()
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
