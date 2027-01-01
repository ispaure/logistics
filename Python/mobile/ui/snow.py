"""Native, input-transparent seasonal snow. No document views are replaced."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from datetime import datetime
from random import Random
import time

from services.seasonal import next_snow_boundary, snow_enabled


class SeasonalSnow:
    def __init__(self, app, *, now=datetime.now):
        self.app = app
        self.now = now
        self.backend = type(app._impl).__module__
        self.view = None
        self.size = None
        self.deadline = self.boundary = None
        self.active = self.disposed = False
        self.center = self.android_signals = None
        self.observers = []
        self.trait_registration = self.trait_block = None

    def high_contrast(self):
        from services.skins.profile import Profile
        if Profile.mobile(self.app.preferences.values).high_contrast:
            return True
        if self.backend.startswith('toga_iOS.'):
            return self.app.main_window._impl.native.traitCollection.accessibilityContrast == 1
        if self.backend.startswith('toga_android.'):
            from android.provider import Settings
            return Settings.Secure.getInt(self.app._impl.native.getContentResolver(),
                                          'high_text_contrast_enabled', 0) == 1
        return False

    def reduce_motion(self):
        if self.backend.startswith('toga_iOS.'):
            from ctypes import CDLL, c_bool
            enabled = CDLL(None).UIAccessibilityIsReduceMotionEnabled
            enabled.restype = c_bool
            return enabled()
        from android.provider import Settings
        resolver = self.app._impl.native.getContentResolver()
        return Settings.Global.getFloat(resolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1.0) == 0

    def over_document(self):
        routes = getattr(self.app, 'routes', None)
        if routes is None:
            return False
        destination = self.app.native_host.state.destination
        stack = routes.screens.get(destination, ())
        adaptive = getattr(self.app, 'adaptive', None)
        detail = getattr(adaptive, 'detail_routes', ())
        if destination == 'documents' and getattr(adaptive, 'in_detail', False) and detail:
            stack = detail
        route = stack[-1][0] if stack else ''
        from ..reading.reader_lifecycle import document_route
        return document_route(route) or route in ('preview', 'documentation', 'pair-document',
                                                  'text-destination', 'document-name')

    def can_draw(self):
        privacy = getattr(self.app, 'screen_privacy', None)
        return (not self.disposed and self.backend.startswith(('toga_iOS.', 'toga_android.'))
                and getattr(self.app, 'active_host', True) and getattr(self.app, 'scene_active', True)
                and not self.over_document()
                and not any(getattr(privacy, flag, False)
                            for flag in ('inactive', 'interrupted', 'shield', 'lock_gates')))

    def sync_activity(self):
        if self.active != self.can_draw():
            self.clock_changed()

    def clock_changed(self):
        self.cancel_deadline()
        if self.can_draw() and hasattr(time, 'tzset'):
            time.tzset()
        self.refresh()

    def refresh(self):
        self.active = self.can_draw()
        if not self.active or self.app.preferences.values['seasonal_snow'] != 'true':
            self.cancel_deadline()
            try:
                self.remove()
            finally:
                self.stop_signals()
            return
        self.start_signals()
        if self.high_contrast() or self.reduce_motion():
            self.cancel_deadline()
            self.remove()
            return

        now = self.now()
        today = now.date()
        boundary = datetime.combine(next_snow_boundary(today), datetime.min.time(), now.tzinfo).timestamp()
        if self.boundary != boundary:
            self.cancel_deadline()
            # Convert both local times to timestamps so the relative delay
            # includes any change of UTC offset between them.
            self.deadline = self.app.loop.call_later(max(0.001, boundary - now.timestamp()), self.boundary_reached)
            self.boundary = boundary

        if not snow_enabled(today=today):
            self.remove()
        elif self.backend.startswith('toga_iOS.'):
            self.refresh_ios()
        elif self.view is None:
            from java import jclass
            from android.widget import FrameLayout
            self.view = jclass('io.github.ispaure.logisticsmobile.SnowView')(self.app._impl.native)
            self.app._impl.native.getWindow().getDecorView().addView(
                self.view, FrameLayout.LayoutParams(-1, -1))

    def start_signals(self):
        if self.backend.startswith('toga_android.'):
            if self.android_signals is not None:
                return
            from java import dynamic_proxy, jclass
            from java.lang import Runnable
            owner = self

            class SnowPreferencesChanged(dynamic_proxy(Runnable)):
                def run(self):
                    owner.clock_changed()

            self.android_signals = jclass('io.github.ispaure.logisticsmobile.SnowSignals')(
                self.app._impl.native, SnowPreferencesChanged())
        elif not self.observers:
            from ctypes import CDLL, c_void_p
            from rubicon.objc import Block, ObjCClass, ObjCInstance, objc_id
            self.center = ObjCClass('NSNotificationCenter').defaultCenter
            queue = ObjCClass('NSOperationQueue').mainQueue
            window = self.app.main_window._impl.native
            notifications = [
                ('UIApplicationSignificantTimeChangeNotification', self.clock_changed),
                ('NSSystemTimeZoneDidChangeNotification', self.clock_changed),
                ('UIAccessibilityReduceMotionStatusDidChangeNotification', self.refresh),
            ]
            if window.respondsToSelector('registerForTraitChanges:withHandler:'):
                self.trait_block = Block(lambda view, previous: self.refresh(), None, objc_id, objc_id)
                self.trait_registration = window.registerForTraitChanges(
                    [ObjCClass('UITraitAccessibilityContrast')], withHandler=self.trait_block)
            else:
                notifications.append(('UIAccessibilityDarkerSystemColorsStatusDidChangeNotification', self.refresh))
            library = CDLL(None)
            for name, callback in notifications:
                block = Block(lambda notification, callback=callback: callback(), None, objc_id)
                notification = ObjCInstance(c_void_p.in_dll(library, name).value)
                token = self.center.addObserverForName(notification, object=None, queue=queue, usingBlock=block)
                self.observers.append((token, block))

    def stop_signals(self):
        if self.android_signals is not None:
            self.android_signals.close()
            self.android_signals = None
        if self.trait_registration is not None:
            window = self.app.main_window._impl.native
            window.unregisterForTraitChanges(self.trait_registration)
            self.trait_registration = self.trait_block = None
        while self.observers:
            token, _ = self.observers[-1]
            self.center.removeObserver(token)
            self.observers.pop()
        self.center = None

    def resize(self):
        if self.view is not None and self.backend.startswith('toga_iOS.'):
            self.refresh_ios()

    def refresh_ios(self):
        from rubicon.objc import ObjCClass, CGRect, CGPoint, CGSize
        window = self.app.main_window._impl.native
        size = (float(window.bounds.size.width), float(window.bounds.size.height))
        if self.view is not None and self.size == size:
            return
        self.remove()
        self.size = size
        width, height = size
        self.view = ObjCClass('UIView').alloc().initWithFrame(window.bounds)
        self.view.userInteractionEnabled = False
        self.view.isAccessibilityElement = False
        self.view.backgroundColor = ObjCClass('UIColor').clearColor
        window.addSubview(self.view)
        rng = Random(15)
        for _ in range(28):
            radius = rng.uniform(1.5, 3)
            layer = ObjCClass('CALayer').layer()
            layer.frame = CGRect(CGPoint(0, 0), CGSize(radius * 2, radius * 2))
            layer.position = CGPoint(rng.random() * width, -6)
            layer.cornerRadius = radius
            layer.backgroundColor = ObjCClass('UIColor').colorWithRed(.71, green=.8, blue=.9, alpha=.6).CGColor
            self.view.layer.addSublayer(layer)
            animation = ObjCClass('CABasicAnimation').animationWithKeyPath('transform.translation.y')
            animation.fromValue = 0
            animation.toValue = height + 12
            animation.duration = (height + 12) / rng.uniform(12, 28)
            animation.timeOffset = rng.random() * animation.duration
            animation.repeatCount = float('inf')
            layer.addAnimation(animation, forKey='snowfall')

    def remove(self):
        if self.view is not None:
            if self.backend.startswith('toga_iOS.'):
                self.view.removeFromSuperview()
            else:
                parent = self.view.getParent()
                if parent is not None:
                    parent.removeView(self.view)
            self.view = None
            self.size = None

    def boundary_reached(self):
        self.deadline = self.boundary = None
        self.refresh()

    def cancel_deadline(self):
        if self.deadline is not None:
            self.deadline.cancel()
            self.deadline = self.boundary = None

    def dispose(self):
        self.disposed = True
        self.refresh()
