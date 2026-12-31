"""Snow preferences persist and high contrast removes the native decoration."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import ExitStack
from commonUtils.testing.event_loop import close_loop
from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import sys
import unittest
from unittest.mock import Mock, patch

from mobile.app.preferences import Preferences
from mobile.ui.snow import SeasonalSnow


class FakeClock:
    def __init__(self, local_time):
        self.wall_time = local_time.timestamp()
        self.zone = local_time.tzinfo
        self.elapsed = 0
        self.timers = []
        self.callbacks = 0

    def now(self):
        return datetime.fromtimestamp(self.wall_time, self.zone)

    def call_later(self, delay, callback):
        timer = NS(when=self.elapsed + delay, callback=callback, cancelled=False)

        def cancel():
            timer.cancelled = True
            self.timers.remove(timer)

        timer.cancel = cancel
        self.timers.append(timer)
        return timer

    def advance(self, seconds):
        self.wall_time += seconds
        self.elapsed += seconds
        for timer in self.timers[:]:
            if timer.when <= self.elapsed:
                self.timers.remove(timer)
                self.callbacks += 1
                timer.callback()


class SeasonalSnowTests(unittest.TestCase):
    def make_snow(self, clock):
        preferences = NS(values={'seasonal_snow': 'true', 'android_eink': 'false'})
        window = NS(traitCollection=NS(accessibilityContrast=0))
        app = NS(_impl=NS(), preferences=preferences, loop=clock,
                 main_window=NS(_impl=NS(native=window)), screen_privacy=NS(inactive=False))
        snow = SeasonalSnow(app, now=clock.now)
        snow.backend = 'toga_iOS.app'
        for name in ('start_signals', 'stop_signals'):
            mocked = patch.object(snow, name)
            mocked.start()
            self.addCleanup(mocked.stop)
        motion = patch.object(snow, 'reduce_motion', return_value=False)
        motion.start()
        self.addCleanup(motion.stop)
        return snow, window

    def test_reduce_motion_and_document_routes_remove_decoration_and_timer(self):
        clock = FakeClock(datetime(2026, 12, 20, tzinfo=timezone.utc))
        snow, _ = self.make_snow(clock)
        snow.view = Mock()
        snow.refresh_ios = Mock()
        snow.refresh()
        self.assertIsNotNone(snow.deadline)
        snow.reduce_motion.return_value = True
        snow.refresh()
        self.assertIsNone(snow.view)
        self.assertIsNone(snow.deadline)
        snow.reduce_motion.return_value = False
        snow.app.native_host = NS(state=NS(destination='files'))
        snow.app.routes = NS(screens={'files': [('reader:example', None, '')]})
        snow.refresh()
        self.assertIsNone(snow.deadline)
        self.assertFalse(snow.can_draw())

    def test_deadline_fires_at_both_boundaries_without_polling(self):
        clock = FakeClock(datetime(2026, 12, 14, 23, 59, tzinfo=timezone.utc))
        snow, _ = self.make_snow(clock)

        def attach():
            snow.view = Mock()

        with patch.object(snow, 'refresh_ios', side_effect=attach) as render:
            snow.refresh()
            first_deadline = snow.deadline
            for _ in range(5):
                snow.refresh()
            self.assertEqual(clock.timers, [first_deadline])
            self.assertIsNone(snow.view)
            clock.advance(59)
            self.assertEqual(clock.callbacks, 0)
            clock.advance(1)
            self.assertEqual(clock.callbacks, 1)
            render.assert_called_once()
            view = snow.view
            self.assertEqual(snow.deadline.when, clock.elapsed + 19 * 86400)
            clock.advance(19 * 86400 - 1)
            self.assertEqual(clock.callbacks, 1)
            self.assertIs(snow.view, view)
            clock.advance(1)
            self.assertEqual(clock.callbacks, 2)
            view.removeFromSuperview.assert_called_once()
            self.assertIsNone(snow.view)
            self.assertEqual(clock.timers, [snow.deadline])
            self.assertEqual(snow.deadline.when - clock.elapsed, 346 * 86400)

    def test_clock_and_zone_changes_replace_the_deadline(self):
        clock = FakeClock(datetime(2026, 12, 14, 23, tzinfo=timezone.utc))
        snow, _ = self.make_snow(clock)
        with patch.object(snow, 'refresh_ios') as render:
            snow.refresh()
            original = snow.deadline
            clock.wall_time += 1800
            snow.clock_changed()
            self.assertTrue(original.cancelled)
            self.assertEqual(snow.deadline.when, 1800)
            before_zone_change = snow.deadline
            clock.zone = timezone(timedelta(hours=2))
            snow.clock_changed()
            self.assertTrue(before_zone_change.cancelled)
            render.assert_called_once()
            self.assertEqual(snow.deadline.when, 19 * 86400 - 90 * 60)
            clock.wall_time -= 1800
            clock.zone = timezone.utc
            snow.clock_changed()
            self.assertEqual(snow.deadline.when, 3600)
            self.assertEqual(clock.timers, [snow.deadline])
            self.assertEqual(clock.callbacks, 0)

    def test_disable_and_contrast_have_no_idle_callbacks(self):
        clock = FakeClock(datetime(2026, 12, 20, tzinfo=timezone.utc))
        snow, window = self.make_snow(clock)
        values = snow.app.preferences.values
        cases = (
            ('disable', lambda: values.update(seasonal_snow='false'), lambda: values.update(seasonal_snow='true')),
            ('E Ink', lambda: values.update(android_eink='true'), lambda: values.update(android_eink='false')),
            ('system contrast', lambda: setattr(window.traitCollection, 'accessibilityContrast', 1),
             lambda: setattr(window.traitCollection, 'accessibilityContrast', 0)),
        )
        for name, suspend, resume in cases:
            with self.subTest(name=name), patch.object(snow, 'refresh_ios') as render:
                snow.refresh()
                view = snow.view = Mock()
                original = snow.deadline
                render.reset_mock()
                suspend()
                snow.refresh()
                self.assertTrue(original.cancelled)
                self.assertIsNone(snow.view)
                view.removeFromSuperview.assert_called_once()
                clock.advance(5)
                self.assertEqual(clock.callbacks, 0)
                self.assertEqual(clock.timers, [])
                render.assert_not_called()
                resume()
                snow.refresh()
                render.assert_called_once()
                self.assertEqual(clock.timers, [snow.deadline])

    def test_privacy_and_host_activity_clear_and_recompute(self):
        clock = FakeClock(datetime(2026, 12, 14, 23, 59, tzinfo=timezone.utc))
        snow, _ = self.make_snow(clock)
        app = snow.app
        privacy = app.screen_privacy
        with patch.object(snow, 'refresh_ios') as render:
            snow.refresh()
            original = snow.deadline
            privacy.inactive = True
            snow.sync_activity()
            self.assertTrue(original.cancelled)
            self.assertEqual(clock.timers, [])
            clock.advance(60)
            self.assertEqual(clock.callbacks, 0)
            render.assert_not_called()
            privacy.inactive = False
            snow.sync_activity()
            render.assert_called_once()
            self.assertEqual(snow.deadline.when, clock.elapsed + 19 * 86400)

            for owner, flag, unavailable, available in (
                (app, 'scene_active', False, True),
                (privacy, 'interrupted', True, False),
                (privacy, 'shield', Mock(), None),
                (privacy, 'lock_gates', (Mock(),), ()),
                (app, 'active_host', False, True),
            ):
                with self.subTest(flag=flag):
                    view = snow.view = Mock()
                    setattr(owner, flag, unavailable)
                    snow.sync_activity()
                    view.removeFromSuperview.assert_called_once()
                    self.assertEqual(clock.timers, [])
                    setattr(owner, flag, available)
                    snow.sync_activity()
                    self.assertEqual(clock.timers, [snow.deadline])

    def test_resize_updates_one_ios_overlay_and_teardown_is_terminal(self):
        clock = FakeClock(datetime(2026, 12, 20, tzinfo=timezone.utc))
        snow, window = self.make_snow(clock)
        window.bounds = NS(size=NS(width=320, height=640))
        window.addSubview = Mock()
        views = [Mock(), Mock()]
        ui_view = Mock()
        ui_view.alloc.return_value.initWithFrame.side_effect = views
        rubicon = NS(ObjCClass=lambda name: ui_view if name == 'UIView' else Mock(),
                     CGRect=Mock(), CGPoint=Mock(), CGSize=Mock())
        with patch.dict(sys.modules, {'rubicon.objc': rubicon}):
            snow.resize()
            window.addSubview.assert_not_called()
            snow.refresh()
            original = snow.deadline
            for _ in range(5):
                snow.refresh()
                snow.resize()
            window.addSubview.assert_called_once_with(views[0])
            self.assertIs(snow.deadline, original)
            window.bounds.size.width, window.bounds.size.height = 640, 320
            snow.resize()
            views[0].removeFromSuperview.assert_called_once()
            self.assertEqual(window.addSubview.call_count, 2)
            self.assertEqual(snow.size, (640, 320))
            snow.dispose()
            snow.dispose()
            snow.refresh()
            snow.clock_changed()
            snow.resize()
            self.assertTrue(original.cancelled)
            views[1].removeFromSuperview.assert_called_once()
            self.assertIsNone(snow.view)
            self.assertEqual(clock.timers, [])
            self.assertEqual(window.addSubview.call_count, 2)

    def test_appearance_switch_saves_and_failed_save_restores_choice(self):
        from mobile.app.application import LogisticsMobile
        with TemporaryDirectory() as directory, ExitStack() as fixture_cleanup:
            with patch.object(LogisticsMobile, 'storage_root', Path(directory)):
                app = LogisticsMobile('Snow settings test', 'io.github.ispaure.snowtest')
            fixture_cleanup.callback(close_loop, app.loop)
            fixture_cleanup.callback(app.main_window.close)
            app.show_settings()
            app.settings_navigation.choose('Appearance')
            self.assertTrue(app.snow_choice.value)
            app.snow_choice.value = False
            self.assertEqual(Preferences(app.private_root).values['seasonal_snow'], 'false')
            with patch.object(app.preferences, 'save', side_effect=OSError('Save failed')):
                app.snow_choice.value = True
            self.assertFalse(app.snow_choice.value)
            self.assertIn('Save failed', app.settings_status.text)

    def test_default_persistence_and_validation(self):
        with TemporaryDirectory() as directory:
            preferences = Preferences(Path(directory))
            self.assertEqual(preferences.values['seasonal_snow'], 'true')
            preferences.save(seasonal_snow='false')
            self.assertEqual(Preferences(Path(directory)).values['seasonal_snow'], 'false')
            with self.assertRaises(ValueError):
                preferences.save(seasonal_snow='yes')

if __name__ == '__main__':
    unittest.main()
