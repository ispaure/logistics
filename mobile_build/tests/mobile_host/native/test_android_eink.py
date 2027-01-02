"""Opt-in Android presentation policy, persistence and settings boundaries."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import ExitStack
import asyncio
from commonUtils.testing.event_loop import close_loop
from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch, Mock

from mobile.ui import palette
from mobile.app.preferences import Preferences
from mobile.ui.appearance.theme import configure_android_eink
from commonUtils.ui.appearance.colors import contrast_ratio
from mobile.app.application import LogisticsMobile
from services.skins import media
from services.skins.profile import CONTRAST, REFRESH, SIMULATE


class AndroidEInkTests(unittest.TestCase):
    def test_rotation_keeps_palette_but_night_mode_and_explicit_refresh_repaint(self):
        configuration = SimpleNamespace(uiMode=0x11, orientation=1)
        android = type('Android', (), {'__module__': 'toga_android.app'})()
        # A retained themed context can disagree with system resources.
        system = SimpleNamespace(getResources=lambda: SimpleNamespace(getConfiguration=lambda: configuration))
        android.native = SimpleNamespace(getApplicationContext=lambda: system, getResources=lambda: SimpleNamespace(
            getConfiguration=lambda: SimpleNamespace(uiMode=0x11)))
        editor = SimpleNamespace(highlighting=True, changed=Mock())
        app = SimpleNamespace(_impl=android, active_host=True,
            preferences=SimpleNamespace(values={}), text_views={'draft': SimpleNamespace(editor=editor)})
        app.refresh_native_theme = lambda: LogisticsMobile.refresh_native_theme(app)
        with patch('mobile.ui.appearance.theme.refresh_appearance') as repaint:
            app.refresh_native_theme()
            repaint.reset_mock()
            editor.changed.reset_mock()
            for orientation in (2, 1, 2, 1):
                configuration.orientation = orientation
                LogisticsMobile.native_configuration_changed(app)
            repaint.assert_not_called()
            editor.changed.assert_not_called()
            configuration.uiMode = 0x21
            LogisticsMobile.native_configuration_changed(app)
            repaint.assert_called_once_with(app)
            editor.changed.assert_called_once_with(notify=False)
            LogisticsMobile.native_configuration_changed(app)
            self.assertEqual(repaint.call_count, 1)
            app.preferences.values['android_eink'] = 'true'
            app.refresh_native_theme()
            self.assertEqual(repaint.call_count, 2)
            self.assertFalse(editor.highlighting)

    def test_live_system_palette_overrides_stale_widget_configuration(self):
        self.addCleanup(palette.set_android_system_dark, None)
        for dark, expected in ((False, palette.LIGHT), (True, palette.DARK), (False, palette.LIGHT)):
            palette.set_android_system_dark(dark)
            self.assertIs(palette.android_palette(not dark), expected)
            palette.set_eink_enabled(True)
            self.assertIs(palette.android_palette(not dark), palette.EINK)
            palette.set_eink_enabled(False)

    def tearDown(self):
        palette.set_eink_enabled(False)
        media.configure(media.MediaPreferences())

    def test_default_persistence_validation_and_platform_boundary(self):
        with TemporaryDirectory() as folder:
            prefs = Preferences(Path(folder).resolve())
            self.assertEqual(prefs.values['android_eink'], 'false')
            prefs.save(android_eink='true')
            self.assertEqual(Preferences(Path(folder).resolve()).values['android_eink'], 'true')
            with self.assertRaises(ValueError):
                prefs.save(android_eink='yes')
            delegate = SimpleNamespace(getLocalNightMode=Mock(return_value=1), setLocalNightMode=Mock())
            android = type('Android', (), {'__module__': 'toga_android.app'})()
            android.native = SimpleNamespace(getDelegate=lambda: delegate)
            app = SimpleNamespace(_impl=android, preferences=prefs)
            window = Mock()
            with patch.dict('sys.modules', {'java': SimpleNamespace(jclass=lambda name: window)}):
                configure_android_eink(app)
            window.configure.assert_called_once_with(android.native)
            window.setSuppressed.assert_called_once_with(True)
            self.assertTrue(palette.eink_enabled())
            delegate.setLocalNightMode.assert_called_once_with(-1)
            delegate.getLocalNightMode.return_value = -1
            with patch.dict('sys.modules', {'java': SimpleNamespace(jclass=lambda name: window)}):
                configure_android_eink(app)
            delegate.setLocalNightMode.assert_called_once_with(-1)
            palette.set_eink_enabled(False)
            app._impl = SimpleNamespace()
            configure_android_eink(app)
            self.assertFalse(palette.eink_enabled())

    def test_palette_and_html_are_reversible_without_recoloring_images(self):
        original = '<html><head></head><body>Text<img src="page.png"></body></html>'
        self.assertIs(palette.android_palette(), palette.LIGHT)
        self.assertEqual(palette.eink_html(original), original)
        palette.set_eink_enabled(True)
        self.assertIs(palette.android_palette(dark=True), palette.EINK)
        self.assertEqual(contrast_ratio(palette.argb(palette.EINK['text']), palette.argb(palette.EINK['surface'])), 21)
        html = palette.eink_html(original)
        self.assertIn('id="logistics-eink"', html)
        self.assertIn('<img src="page.png">', html)
        self.assertNotIn('filter:', html)
        palette.set_eink_enabled(False)
        self.assertIs(palette.android_palette(dark=True), palette.DARK)
        self.assertEqual(palette.eink_html(original), original)
        self.assertIn('old.remove()', palette.eink_script())

    def test_toggle_saves_immediately_and_failed_save_reverts_the_switch(self):
        with TemporaryDirectory() as folder, ExitStack() as fixture_cleanup:
            LogisticsMobile.storage_root = Path(folder)
            fixture_cleanup.callback(setattr, LogisticsMobile, 'storage_root', None)
            app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
            fixture_cleanup.callback(close_loop, app.loop)
            fixture_cleanup.callback(app.main_window.close)
            app.show_settings()
            controls = app.settings_navigation.sections['Appearance'].skin_controls
            switch = controls[CONTRAST]
            self.assertFalse(controls[SIMULATE].enabled)
            with patch('mobile.ui.appearance.theme.configure_android_eink') as apply, patch.object(app, 'refresh_native_theme') as refresh:
                switch.value = True
                if app.preferences.values[CONTRAST] == 'system':
                    switch.on_change()
                self.assertEqual(app.preferences.values[CONTRAST], 'high-contrast')
                self.assertTrue(controls[SIMULATE].enabled)
                self.assertFalse(controls[REFRESH].enabled)
                apply.assert_called_once_with(app)
                refresh.assert_called_once_with()
                with patch.object(app.preferences, 'save', side_effect=ValueError('Concurrent edit')):
                    switch.value = False
                    if not switch.value:
                        switch.on_change()
                self.assertTrue(switch.value)
                self.assertIn('Concurrent edit', app.settings_status.text)
                switch._preference_reset.press()
                self.assertFalse(switch.value)
                self.assertFalse(app.preferences.is_set(CONTRAST))
                self.assertFalse(controls[SIMULATE].enabled)

    def test_paper_sliders_save_and_reset_independently(self):
        from services.skins.profile import PAPER_DEFAULTS, TEXTURE, TONE

        with TemporaryDirectory() as folder, ExitStack() as fixture_cleanup:
            LogisticsMobile.storage_root = Path(folder)
            fixture_cleanup.callback(setattr, LogisticsMobile, 'storage_root', None)
            app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
            fixture_cleanup.callback(close_loop, app.loop)
            fixture_cleanup.callback(app.main_window.close)
            app.show_settings()
            controls = app.settings_navigation.sections['Appearance'].skin_controls
            self.assertFalse(controls[TEXTURE].enabled)
            self.assertFalse(controls[TONE].enabled)
            with patch('mobile.ui.appearance.theme.configure_android_eink'), patch.object(app, 'refresh_native_theme'):
                for key in (CONTRAST, SIMULATE):
                    controls[key].value = True
                    if app.preferences.values[key] in ('system', 'false'):
                        controls[key].on_change()
                for key, value in ((TEXTURE, 25), (TONE, 70)):
                    slider = controls[key]
                    self.assertTrue(slider.enabled)
                    self.assertIsNotNone(slider.parent)
                    slider.value = value
                    slider.on_change()
                    app.loop.run_until_complete(asyncio.sleep(.25))
                    self.assertEqual(app.preferences.values[key], str(value))
                controls[TEXTURE]._preference_reset.press()
                self.assertEqual(controls[TEXTURE].value, PAPER_DEFAULTS[TEXTURE])
                self.assertEqual(app.preferences.values[TONE], '70')
