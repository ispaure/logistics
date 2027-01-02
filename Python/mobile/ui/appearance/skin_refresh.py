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
        old.apply_profile(profile)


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
        self.pending = None
        self.retire = {}
        self.previous = None
        self.masks = {}
        self.animators = {}
        self.dark = None
        self.texture = None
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
        self.layers = {}
        for kind in ('ghost', 'refresh'):
            image = ObjCClass('UIImageView').alloc().initWithFrame(self.overlay.bounds)
            image.autoresizingMask = 18
            image.layer.opacity = 0
            self.overlay.addSubview(image)
            self.layers[kind] = image
        window.addSubview(self.overlay)

    def install_android(self):
        from android.view import View
        from android.widget import FrameLayout, ImageView

        activity = self.app._impl.native
        self.root = activity.getWindow().getDecorView()
        _android[id(self.app)] = self
        self.overlay = FrameLayout(activity)
        self.overlay.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS)
        self.layers = {}
        for kind in ('ghost', 'refresh'):
            image = ImageView(activity)
            image.setAlpha(0)
            image.setScaleType(ImageView.ScaleType.FIT_XY)
            self.overlay.addView(image, FrameLayout.LayoutParams(-1, -1))
            self.layers[kind] = image
        self.root.addView(self.overlay, FrameLayout.LayoutParams(-1, -1))

    def recolor(self):
        if self.apple:
            dark = int(self.root.traitCollection.userInterfaceStyle) == 2
        else:
            dark = self.root.getResources().getConfiguration().uiMode & 0x30 == 0x20
        texture_level = media.current().profile.texture
        if (dark, texture_level) == (self.dark, self.texture):
            return
        if dark != self.dark:
            self.clear_pulse()
        self.dark, self.texture = dark, texture_level
        raw = paper.texture_png(dark, texture_level)
        if self.apple:
            from rubicon.objc import ObjCClass
            from toga import Image

            native = Image(src=raw)._impl.native
            texture = ObjCClass('UIImage').imageWithCGImage(native.CGImage, scale=2., orientation=0)
            color = ObjCClass('UIColor')
            self.overlay.backgroundColor = color.colorWithPatternImage(texture)
        else:
            from android.graphics import BitmapFactory, Shader
            from android.graphics.drawable import BitmapDrawable

            bitmap = BitmapFactory.decodeByteArray(raw, 0, len(raw))
            bitmap.setDensity(max(1, self.root.getResources().getDisplayMetrics().densityDpi * 2))
            texture = BitmapDrawable(self.root.getResources(), bitmap)
            texture.setTileModeXY(Shader.TileMode.REPEAT, Shader.TileMode.REPEAT)
            self.overlay.setBackground(texture)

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

    def apply_profile(self, profile):
        if not profile.refresh:
            self.clear_layer('refresh')
        if not profile.ghost:
            self.clear_layer('ghost')
        if not (profile.refresh or profile.ghost):
            self.clear_pulse()

    def schedule(self, *, capture=False):
        profile = media.current().profile
        if not self.visible() or not (profile.refresh or profile.ghost):
            return
        if self.pending is None and monotonic() - self.last < paper.REFRESH_COOLDOWN_MS / 1000:
            return
        if self.pending is not None:
            self.pending.cancel()
        elif capture:
            self.clear_pulse()
            self.previous = self.sample()
        if self.previous is not None:
            self.pending = self.app.loop.call_later(paper.REFRESH_IDLE_MS / 1000, self.pulse)

    def pulse(self):
        self.pending = None
        profile = media.current().profile
        before, self.previous = self.previous, None
        after = self.sample() if before is not None and self.visible() and (profile.refresh or profile.ghost) else None
        try:
            if after is None:
                return
            from .ink_imprint import android_outgoing, apple_outgoing

            change = apple_outgoing if self.apple else android_outgoing
            if profile.ghost:
                self.show_layer('ghost', change(before, after), paper.IMPRINT_STOPS, paper.IMPRINT_CLEAR_MS)
            if profile.refresh:
                self.show_layer('refresh', change(after, before), paper.stepped_refresh_stops(), paper.REFRESH_DURATION_MS)
            self.last = monotonic()
        except (RuntimeError, TypeError, ValueError):
            self.clear_pulse()
        finally:
            if not self.apple:
                for image in (before, after):
                    if image is not None:
                        image.recycle()

    def show_layer(self, kind, image, stops, duration):
        if image is None:
            return
        self.masks[kind] = image
        layer = self.layers[kind]
        if self.apple:
            from rubicon.objc import ObjCClass

            layer.image = image
            animation = ObjCClass('CAKeyframeAnimation').animationWithKeyPath('opacity')
            animation.keyTimes = [fraction for fraction, _ in stops]
            animation.values = [alpha for _, alpha in stops]
            animation.duration = duration / 1000
            layer.layer.addAnimation(animation, forKey='inkChange')
        else:
            from android.animation import Keyframe, ObjectAnimator, PropertyValuesHolder
            from android.view.animation import LinearInterpolator

            layer.setImageBitmap(image)
            keyframes = [Keyframe.ofFloat(fraction, alpha) for fraction, alpha in stops]
            alpha = PropertyValuesHolder.ofKeyframe('alpha', keyframes)
            animator = self.animators[kind] = ObjectAnimator.ofPropertyValuesHolder(layer, alpha)
            animator.setDuration(duration)
            animator.setInterpolator(LinearInterpolator())
            animator.start()
        self.retire[kind] = self.app.loop.call_later(duration / 1000, self.clear_layer, kind)

    def clear_layer(self, kind):
        retiring = self.retire.pop(kind, None)
        if retiring is not None:
            retiring.cancel()
        layer = self.layers[kind]
        image = self.masks.pop(kind, None)
        if self.apple:
            layer.layer.removeAnimationForKey('inkChange')
            layer.image = None
        else:
            animator = self.animators.pop(kind, None)
            if animator is not None:
                animator.cancel()
            layer.setImageDrawable(None)
            layer.setAlpha(0)
            if image is not None:
                image.recycle()

    def clear_pulse(self):
        if self.pending is not None:
            self.pending.cancel()
            self.pending = None
        previous, self.previous = self.previous, None
        if previous is not None and not self.apple:
            previous.recycle()
        for kind in self.layers:
            self.clear_layer(kind)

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
