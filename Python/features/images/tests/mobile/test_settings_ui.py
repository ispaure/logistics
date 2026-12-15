"""Settings explanations stay visible; About uses the installed payload."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.event_loop import close_loop
from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import asyncio
from types import SimpleNamespace
from unittest.mock import Mock, patch

from mobile.app.application import LogisticsMobile
from mobile.settings.information import build_information


def walk(widget):
    yield widget
    content = getattr(widget, 'content', None)
    if content is not None:
        yield from walk(content)
    for child in getattr(widget, 'children', ()):
        yield from walk(child)


class SettingsUITests(unittest.TestCase):
    def test_categories_follow_features_and_text_options_live_in_appearance(self):
        from mobile.settings.categories import settings_sections
        from mobile.settings.feature_pages.pages import feature_page

        def headings(widget):
            return [child.text for child in walk(widget) if getattr(child, '_settings_section_heading', False)]

        app = self.make_app()
        self.assertEqual(list(settings_sections(app)), ['App', 'Appearance', 'Read aloud', 'Workspaces',
            'Privacy & Security', 'Features', 'Connections', 'Help', 'About', 'Reset'])
        self.assertFalse(hasattr(app, 'text_font_size_choice'), 'pages are built when opened')
        self.assertEqual(headings(settings_sections(app)['Appearance']())[-2:], ['Markdown', 'Text'])
        # Notes Library still reads text even if the standalone editor is off.
        app.preferences.save(disabled_features=json.dumps(['text_editor', 'rclone', 'notebooks']))
        sections = settings_sections(app)
        self.assertNotIn('Connections', sections)
        self.assertIn('Text', headings(sections['Appearance']()))
        app.preferences.save(disabled_features=json.dumps(['text_editor', 'notes_library']))
        self.assertNotIn('Text', headings(settings_sections(app)['Appearance']()))
        for available in (True, False):
            with self.subTest(camera=available), \
                    patch('features.images.mobile.burst_camera.available', return_value=available), \
                    patch('features.images.mobile.burst_camera.settings_controls') as controls:
                self.assertEqual('Burst camera' in headings(feature_page(app, 'images')), available)
                self.assertEqual(controls.called, available)

    def test_native_airplay_switch_is_ios_only_off_by_default_and_persisted(self):
        import toga
        from mobile.app.preferences import Preferences
        from mobile.settings.feature_pages import video

        app = self.make_app()
        box = toga.Box()
        video.settings_controls(app, box)
        self.assertFalse(box.children, 'AirPlay is offered on iPhone and iPad only')
        ios = type('IOSApp', (), {'__module__': 'toga_iOS.app'})
        host = SimpleNamespace(_impl=ios(), preferences=app.preferences, main_window=app.main_window,
                               settings_status=SimpleNamespace(text=''))
        video.settings_controls(host, box)
        switch = box.airplay_choice
        self.assertFalse(switch.value)
        switch.value = True
        switch.on_change(switch)
        self.assertEqual(Preferences(app.preferences.path.parent).values['native_video_airplay'], 'true')

    def test_parallel_folder_downloads_defaults_on_and_can_be_disabled(self):
        import toga
        from mobile.app.preferences import Preferences
        from mobile.settings.categories import settings_sections

        app = self.make_app()
        def parallel(page):
            return [row.children[-1] for row in walk(page) if getattr(row, '_settings_switch_row', False)
                    and any(getattr(part, 'text', '').startswith('Parallel') for part in walk(row))]

        switch, = parallel(settings_sections(app)['Connections']())
        self.assertIsInstance(switch, toga.Switch)
        self.assertTrue(switch.value)
        switch.value = False
        switch.on_change(switch)
        self.assertEqual(Preferences(app.preferences.path.parent).values['rclone_parallel_folder_downloads'], 'false')
        app.preferences.save(disabled_features='["rclone"]')
        self.assertEqual(parallel(settings_sections(app)['Connections']()), [])

    def test_read_aloud_loads_automatically_and_refreshes_when_reopened(self):
        app = self.make_app()
        app.preferences.save(speech_voice='Removed voice')
        engines = [SimpleNamespace(ready=True, error='', voices={'Installed voice': object()}, close=Mock()),
                   SimpleNamespace(ready=True, error='', voices={'Removed voice': object()}, close=Mock())]
        with patch('commonUtils.ui.native.speech.NativeSpeech', side_effect=engines) as factory:
            app.show_settings()
            app.settings_navigation.choose('Read aloud')
            app.loop.run_until_complete(app.speech_voice_load_task)
            self.assertEqual(factory.call_count, 1)
            self.assertEqual(app.speech_voice_choice.value, 'System default')
            self.assertEqual(app.preferences.values['speech_voice'], 'Removed voice')
            app.settings_navigation.choose('Appearance')
            app.settings_navigation.choose('Read aloud')
            app.loop.run_until_complete(app.speech_voice_load_task)
            self.assertEqual(factory.call_count, 2)
            self.assertEqual(app.speech_voice_choice.value, 'Removed voice')
        for engine in engines:
            engine.close.assert_called_once()

    def test_android_drag_tints_existing_sliders_without_rebuilding_artwork(self):
        from mobile.settings.accent import AccentControls
        from mobile.ui.palette import accent_colors
        class AndroidImpl:
            __module__ = 'toga_android.app'
        sliders = [SimpleNamespace(value=value, _impl=SimpleNamespace(native=Mock()))
                   for value in (150, 60)]
        owner = SimpleNamespace(_settings_app=SimpleNamespace(_impl=AndroidImpl()), _dragging=True,
            hue=sliders[0], saturation=sliders[1], update_labels=Mock(), draw_spectrum=Mock(),
            _spectrum_width=200)
        tint = Mock()
        with patch.dict('sys.modules', {'android.content.res': SimpleNamespace(ColorStateList=SimpleNamespace(valueOf=tint))}), \
                patch('mobile.settings.accent.style_slider') as rebuild:
            AccentControls.preview_color(owner)
        rebuild.assert_not_called()
        for slider in sliders:
            self.assertEqual(slider._accent_preview, accent_colors(150, 60))
            slider._impl.native.setThumbTintList.assert_called_once()
            slider._impl.native.setThumb.assert_not_called()
            slider._impl.native.setProgressDrawable.assert_not_called()

    def test_hue_drag_skips_unchanged_spectrum_and_only_commits_on_release(self):
        app = self.make_app()
        app.show_settings()
        app.settings_navigation.choose('Appearance')
        controls = app.accent_controls
        self.assertGreaterEqual(controls.hue.style.height, 64)
        self.assertEqual(controls.hue._accent_thumb_extent, 32)
        controls.hue.on_press()
        with patch.object(controls.spectrum, 'redraw') as redraw, \
                patch.object(app.preferences, 'save', wraps=app.preferences.save) as save, \
                patch('mobile.settings.accent.refresh_appearance') as refresh:
            for value in range(20, 40):
                controls.hue.value = value
            redraw.assert_not_called()
            save.assert_not_called()
            refresh.assert_not_called()
            controls.hue.on_release()
            save.assert_called_once()
            refresh.assert_called_once_with(app)

    def test_accent_drag_previews_release_persists_and_reset_restores_blue(self):
        from mobile.ui.palette import LIGHT, set_accent, accent_colors
        from mobile.app.preferences import Preferences
        self.addCleanup(set_accent)
        app = self.make_app()
        app.show_settings()
        app.settings_navigation.choose('Appearance')
        controls = app.accent_controls
        controls.hue.on_press()
        controls.hue.value = 150
        controls.saturation.value = 60
        self.assertEqual(app.preferences.values['accent_hue'], '221')
        self.assertEqual(LIGHT['accent'], '#3363cc')
        self.assertEqual(controls.hue._accent_preview, accent_colors(150, 60))
        self.assertEqual(controls.saturation._accent_preview, controls.hue._accent_preview)
        controls.hue.on_release()
        self.assertNotEqual(LIGHT['accent'], '#3363cc')
        self.assertEqual(float(Preferences(app.preferences.path.parent).values['accent_hue']), 150)
        with patch.object(app.preferences, 'save', side_effect=OSError('Disk full')):
            controls.hue.on_press()
            controls.hue.value = 25
            controls.hue.on_release()
        self.assertEqual(controls.hue.value, 150)
        self.assertEqual(controls.hue._accent_preview, accent_colors(150, 60))
        self.assertEqual(app.settings_status.text, 'Disk full')
        controls.reset()
        self.assertEqual(LIGHT['accent'], '#3363cc')
        self.assertEqual(app.settings_status.text, '')
        self.assertEqual(float(Preferences(app.preferences.path.parent).values['accent_hue']), 221)
        # Accessibility and keyboard adjustments do not emit touch release.
        controls.hue.value = 90
        self.assertEqual(float(Preferences(app.preferences.path.parent).values['accent_hue']), 90)
        app.settings_navigation.choose('App')
        self.assertEqual(app.settings_status.text, '')

    def test_reload_after_leaving_appearance_preserves_accent_owner(self):
        app = self.make_app()
        app.show_settings()
        app.settings_navigation.choose('Appearance')
        controls = app.accent_controls
        app.settings_navigation.choose('App')
        # Native Toga unsets Widget.app when navigation detaches the category.
        controls.app = None
        app.reload_preferences()
        app.settings_navigation.choose('Appearance')
        self.assertEqual(app.accent_controls.hue.value, 221)
        self.assertEqual(app.preferences.error, '')

    def test_android_notice_asset_is_read_offline_and_closed(self):
        from mobile.settings.licenses import show_licenses
        app = self.make_app()
        inventory = dict(schema=1, platform='android', components=[])
        scanner = Mock()
        scanner.useDelimiter.return_value = scanner
        scanner.next.return_value = json.dumps(inventory)
        java = SimpleNamespace(jclass=Mock(return_value=Mock(return_value=scanner)))
        with patch.dict('sys.modules', {'java': java}), \
                patch('mobile.settings.licenses.get_current_platform', return_value='android'), \
                patch.object(app._impl, 'native', Mock(), create=True), \
                patch('mobile.settings.licenses.installed_notices', return_value=[]) as collect:
            show_licenses(app)
        collect.assert_called_once_with(platform='android', native_inventory=inventory)
        java.jclass.assert_called_once_with('java.util.Scanner')
        scanner.close.assert_called_once_with()

    def test_unsupported_android_notice_asset_reports_unavailable_without_breaking_settings(self):
        from mobile.settings.licenses import show_licenses
        app = self.make_app()
        scanner = Mock()
        scanner.useDelimiter.return_value = scanner
        scanner.next.return_value = json.dumps(dict(schema=2, platform='android', components=[]))
        java = SimpleNamespace(jclass=lambda name: lambda *args: scanner)
        with patch.dict('sys.modules', {'java': java}), \
                patch('mobile.settings.licenses.get_current_platform', return_value='android'), \
                patch.object(app._impl, 'native', Mock(), create=True), \
                patch('mobile.settings.licenses.installed_notices', return_value=[]) as collect:
            view = show_licenses(app)
        collect.assert_called_once_with(platform='android', native_inventory=None)
        self.assertIsNotNone(view)
        scanner.close.assert_called_once_with()

    def test_ios_notice_collector_uses_mobile_dependency_set(self):
        from mobile.settings.licenses import show_licenses
        app = self.make_app()
        with patch('mobile.settings.licenses.get_current_platform', return_value='iOS'), \
                patch('mobile.settings.licenses.installed_notices', return_value=[]) as collect:
            show_licenses(app)
        collect.assert_called_once_with(platform='ios', native_inventory=None)

    def test_license_list_shows_and_searches_all_components_on_entry(self):
        import toga
        from mobile.settings.licenses import show_licenses
        from services.open_source import Notice
        app = self.make_app()
        app.show_settings(present=False)
        app.settings_navigation.choose('About')
        def descendants(widget):
            yield widget
            if isinstance(widget, toga.ScrollContainer) and widget.content is not None:
                yield from descendants(widget.content)
            for child in widget.children:
                yield from descendants(child)
        notices = [Notice(f'Component {index:03}', '', '', '', 'Offline notice') for index in range(100)]
        with patch('mobile.settings.licenses.installed_notices', return_value=notices):
            view = show_licenses(app)
        list_page = app.routes.screens['settings'][-1][1]
        def buttons():
            return [widget for widget in descendants(view) if isinstance(widget, toga.Button)]
        self.assertEqual([button.text for button in buttons()], [notice.title for notice in notices])
        buttons()[-1].on_press()
        self.assertEqual(app.routes.screens['settings'][-1][0], 'open-source-notice')
        app.routes.back()
        self.assertIs(app.routes.screens['settings'][-1][1], list_page)
        search = next(widget for widget in descendants(view) if isinstance(widget, toga.TextInput))
        search.value = 'Component 099'
        app.loop.run_until_complete(asyncio.sleep(.35))
        self.assertEqual([widget.text for widget in buttons()], ['Component 099'])
        buttons()[0].on_press()
        self.assertEqual(app.routes.screens['settings'][-1][0], 'open-source-notice')

    def test_about_license_navigation_search_and_native_back(self):
        import toga
        from services.open_source import Notice
        app = self.make_app()
        notice = Notice('Example', '1.0', 'MIT', '', 'Copyright Example')
        with patch('mobile.settings.licenses.installed_notices', return_value=[notice]):
            app.show_settings(present=False)
            app.settings_navigation.choose('About')
            def descendants(widget):
                yield widget
                if isinstance(widget, toga.ScrollContainer) and widget.content is not None:
                    yield from descendants(widget.content)
                for child in getattr(widget, 'children', ()):
                    yield from descendants(child)
            about = app.settings_navigation.sections['About']
            entry = next(widget for widget in descendants(about)
                         if isinstance(widget, toga.Button) and widget.text == 'Open-source licenses')
            entry.on_press()
            view = app.routes.screens['settings'][-1][1]
            search = next(widget for widget in descendants(view) if isinstance(widget, toga.TextInput))
            search.value = 'missing'
            app.loop.run_until_complete(asyncio.sleep(.35))
            self.assertTrue(any(getattr(widget, 'text', '') == 'No matching components.' for widget in descendants(view)))
            search.value = 'example'
            app.loop.run_until_complete(asyncio.sleep(.35))
            component = next(widget for widget in descendants(view)
                             if isinstance(widget, toga.Button) and widget.text == 'Example 1.0')
            component.on_press()
            detail = app.routes.screens['settings'][-1][1]
            text = next(widget for widget in descendants(detail) if isinstance(widget, toga.MultilineTextInput))
            self.assertTrue(text.readonly)
            self.assertIn('Copyright Example', text.value)
            app.routes.back()
            self.assertIs(app.routes.screens['settings'][-1][1], view)

    def test_privacy_updates_preserve_split_pane_text_width(self):
        import toga
        app = self.make_app()
        with patch.object(app.adaptive, 'content_width', return_value=900):
            app.show_settings(present=False)
            nav = app.settings_navigation
            nav.choose('Privacy & Security')
            section = nav.sections['Privacy & Security']

            def descendants(widget):
                yield widget
                for child in getattr(widget, 'children', ()):
                    yield from descendants(child)

            refresh = next(widget for widget in descendants(section) if isinstance(widget, toga.Button)
                           and widget.text == 'Refresh output and approvals')
            initial_width = refresh._settings_available_width
            self.assertLess(initial_width, 900)
            refresh.on_press()
            self.assertEqual(refresh._settings_available_width, initial_width)
            wifi = next(widget for widget in descendants(section) if isinstance(widget, toga.Switch)
                        and widget is not app.session_speech_choice)
            for enabled in (True, False, True):
                wifi.value = enabled
                self.assertEqual(refresh._settings_available_width, initial_width)

    def test_dynamic_privacy_rows_keep_one_arrow_and_inline_remove_controls(self):
        import toga
        from mobile.settings.forms import fit_section
        from mobile.settings.trusted_wifi import controls
        from commonUtils.ui.native import forms
        app = self.make_app()
        container = toga.Box()
        choice, manage = controls(app, container)
        with patch.object(forms, 'disclosure', wraps=forms.disclosure) as draw:
            for enabled in (True, False, True, False, True):
                choice.value = enabled
            self.assertEqual(draw.call_count, 1)
        self.assertTrue(manage._settings_disclosure)

        from services.audio_output import output
        device = output('test', 'settings-headset', 'A long Bluetooth headset name', bluetooth=True)
        app.audio_output.save({device.identity: device.label})
        app.show_settings(present=False)
        section = app.settings_navigation.sections['Privacy & Security']

        def descendants(widget):
            yield widget
            for child in getattr(widget, 'children', ()):
                yield from descendants(child)

        refresh = next(widget for widget in descendants(section) if isinstance(widget, toga.Button)
                       and widget.text == 'Refresh output and approvals')
        for _ in range(2):
            row = next(widget for widget in descendants(section)
                       if getattr(widget, '_settings_action_row', False))
            label, remove = row.children
            self.assertIsInstance(label, toga.Label)
            self.assertIsInstance(remove, toga.Button)
            self.assertEqual(remove.text, 'Remove')
            fit_section(section, 320)
            self.assertLess(label._settings_available_width, 220)
            self.assertFalse(getattr(remove, '_settings_disclosure', False))
            refresh.on_press()
        remove = next(widget for widget in descendants(section) if isinstance(widget, toga.Button)
                      and widget.text == 'Remove')
        remove.on_press()
        self.assertEqual(app.audio_output.approved(), {})
        self.assertFalse(any(getattr(widget, '_settings_action_row', False)
                             for widget in descendants(section)))

    def test_privacy_and_history_placement_and_explicit_page_arrows(self):
        import toga
        app = self.make_app()
        app.preferences.save(session_trusted_wifi='true')
        app.show_settings(present=False)
        sections = app.settings_navigation.sections

        def descendants(widget):
            yield widget
            for child in getattr(widget, 'children', ()):
                yield from descendants(child)

        def buttons(title):
            return {widget.text: widget for widget in descendants(sections[title])
                    if isinstance(widget, toga.Button)}

        expected = {
            'Privacy & Security': {
                'Trusted Wi-Fi networks': True, 'Approve current output…': False,
            },
            'Workspaces': {
                'Migrate protected reader history…': False,
            },
            'Connections': {
                'rclone connections': True, 'SMB connections': True, 'Add SMB connection…': True,
                'Tablets & passwords': True,
            },
            # Reader history lives on the Cache & history page it opens.
            'Reset': {
                'Cache & history': True, 'Erase all app data…': True,
            },
            'Help': {'Mobile documentation': True},
        }
        for title, actions in expected.items():
            actual = buttons(title)
            for label, opens_page in actions.items():
                with self.subTest(category=title, label=label):
                    self.assertEqual(bool(getattr(actual[label], '_settings_disclosure', False)), opens_page)
        self.assertNotIn('Migrate protected reader history…', buttons('App'))
        self.assertNotIn('Trusted Wi-Fi networks', buttons('Workspaces'))
        self.assertNotIn('rclone connections', buttons('Workspaces'))
        self.assertNotIn('SMB shares…', buttons('Workspaces'))
        self.assertIn(app.show_legacy_choice, list(descendants(sections['Workspaces'])))
        self.assertIn(app.session_speech_choice, list(descendants(sections['Privacy & Security'])))
        self.assertNotIn(app.session_speech_choice, list(descendants(sections['Read aloud'])))
        self.assertNotIn('Audio playback', sections)
        from commonUtils.ui.native.password_input import PasswordInput
        password = next(widget for widget in descendants(sections['Workspaces'])
                        if isinstance(widget, PasswordInput))
        from mobile.settings.forms import fit_section
        fit_section(sections['Workspaces'], 320)
        self.assertEqual(list(password.children), [password.field, password.eye])
        self.assertEqual(password.eye.style.height, 48)
        password.value = 'synthetic previous password'
        password.eye.on_press()
        self.assertTrue(password.revealed)
        self.assertEqual(password.value, 'synthetic previous password')

    def make_app(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        LogisticsMobile.storage_root = Path(directory.name)
        self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
        app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
        self.addCleanup(close_loop, app.loop)
        self.addCleanup(app.main_window.close)
        return app

    def test_settings_menu_fits_before_mounting_and_reuses_sizing_until_resize(self):
        from mobile.settings.forms import fit_section
        app = self.make_app()
        menu_parents = []
        def fit(section, width):
            nav = app.settings_navigation
            if section is nav._menu:
                if not menu_parents:
                    self.assertIsNone(nav.sidebar.content)
                menu_parents.append(nav.parent)
            return fit_section(section, width)
        with patch.object(app.adaptive, 'content_width', return_value=390) as width, \
                patch('mobile.settings.navigation.fit_section', side_effect=fit):
            app.show_settings()
            nav = app.settings_navigation
            self.assertEqual(menu_parents, [None])
            app.select_destination('home')
            app.select_destination('settings')
            nav.reflow()
            self.assertEqual(menu_parents, [None])
            width.return_value = 360
            nav.reflow()
            self.assertEqual(len(menu_parents), 2)
            self.assertIs(app.settings_navigation, nav)

    def test_wide_menu_opens_app_and_defers_other_pages(self):
        from collections import Counter
        from mobile.ui.appearance import surfaces
        app = self.make_app()
        paints = Counter()
        original = surfaces._surface_painter.paint
        def paint(impl, style):
            if surfaces._surface_painter.pending.get() is None:
                paints[impl] += 1
            return original(impl, style)
        with patch.object(app.adaptive, 'content_width', return_value=900), \
                patch.object(surfaces._surface_painter, 'paint', side_effect=paint):
            app.show_settings(present=False)
        nav = app.settings_navigation
        self.assertEqual(set(nav.sections.built), {'App'})
        self.assertEqual(set(nav.options.built), {'App'})
        self.assertEqual(list(nav.detail.children), [nav.options['App']])
        for title, button in nav.buttons.items():
            self.assertEqual(paints[button._impl], 1)
            self.assertEqual(button._impl._surface_roles,
                             ('hover' if title == 'App' else 'transparent',
                              'destructive' if title == 'Reset' else 'text', False))
            self.assertGreaterEqual(button.style.height, 52)
        nav.choose('Appearance')
        self.assertEqual(set(nav.sections.built), {'App', 'Appearance'})
        self.assertEqual(set(nav.options.built), {'App', 'Appearance'})

    def test_retained_category_skips_fitting_but_messages_and_resize_still_refit(self):
        from mobile.settings.forms import fit_section
        app = self.make_app()
        with patch.object(app.adaptive, 'content_width', return_value=390) as width:
            app.show_settings()
            nav = app.settings_navigation
            with patch('mobile.settings.navigation.fit_section', wraps=fit_section) as fit:
                nav.choose('App')
                self.assertGreater(fit.call_count, 0)
                fit.reset_mock()
                nav.choose('App')
                nav.reflow()
                fit.assert_not_called()
                app.settings_status.text = 'A new status message that must wrap within the available settings pane.'
                self.assertIn('\n', app.settings_status.text)
                fit.assert_not_called()
                width.return_value = 320
                nav.reflow()
                self.assertGreater(fit.call_count, 0)

    def test_phone_menu_defers_categories_and_about_and_reuses_existing_pages(self):
        from mobile.app.preferences import Preferences
        app = self.make_app()
        with patch.object(app.adaptive, 'content_width', return_value=390), \
                patch('mobile.settings.help.build_information', return_value='Fixture build') as about:
            app.show_settings()
            nav = app.settings_navigation
            self.assertEqual(nav.sections.built, {})
            self.assertIn('About', nav.sections)
            self.assertEqual(nav.sections.built, {})
            nav.reflow()
            about.assert_not_called()
            app.show_settings()
            self.assertIs(app.settings_navigation, nav)
            nav.choose('Appearance')
            font = app.text_font_size_choice
            font.value = '23'
            self.assertNotIn('App', nav.sections.built)
            saved = Preferences(app.private_root).values
            self.assertEqual(saved['text_font_size'], '23')
            self.assertEqual(saved['document_restart'], 'resume')
            nav.choose('About')
            app.loop.run_until_complete(app.build_information_task)
            about.assert_called_once()
            nav.choose('Appearance')
            self.assertIs(app.text_font_size_choice, font)
            nav.choose('About')
            about.assert_called_once()
            self.assertEqual(set(nav.sections.built), {'Appearance', 'About'})
            app.reload_preferences()
            self.assertIsNot(app.settings_navigation, nav)
            self.assertFalse(hasattr(app, 'text_font_size_choice'))
            app.settings_navigation.choose('Appearance')
            self.assertEqual(app.text_font_size_choice.value, '23')

    def test_apple_fitting_reuses_measurement_label_and_skips_unchanged_text(self):
        import toga
        from mobile.settings.forms import fit_text
        label = toga.Label('A preference label that can wrap')
        label._impl.native = SimpleNamespace(font=SimpleNamespace(lineHeight=22))
        ruler = SimpleNamespace(text='', font=None)
        ruler.sizeThatFits = lambda size: SimpleNamespace(width=len(ruler.text) * 8)
        factory = Mock()
        factory.return_value.new.return_value = ruler
        objc = SimpleNamespace(ObjCClass=factory, CGSize=lambda width, height: (width, height))
        with patch.object(type(label._impl), '__module__', 'toga_iOS.widgets.label'), \
                patch.dict('sys.modules', {'rubicon.objc': objc}):
            fit_text(label, 100)
            factory.assert_called_once_with('UILabel')
            first = label.text
            # A repeat must not read font metrics across the native bridge.
            label._impl.native = None
            fit_text(label, 100)
            self.assertEqual(label.text, first)
            label._impl.native = SimpleNamespace(font=SimpleNamespace(lineHeight=22))
            fit_text(label, 200)
            factory.assert_called_once()
            self.assertLess(len(label.text.splitlines()), len(first.splitlines()))

    def test_every_setting_with_a_default_has_the_shared_reset(self):
        import toga
        from services.mobile_features import FEATURES
        from mobile.settings.feature_pages.pages import show_feature
        app = self.make_app()
        app.show_settings()
        nav = app.settings_navigation
        pages = []
        for title in list(nav.sections):
            nav.choose(title)
            pages.append((title, nav.sections[title]))
        for feature in FEATURES:
            app.set_feature_enabled(feature.name, True)
            pages.append((feature.label, show_feature(app, feature.name)))
        from commonUtils.ui.native.password_input import PasswordInput
        # Not stored settings: a session-only switch, password entry, and the
        # Reset category's confirmation and cache choices.
        exempt = {id(app.show_legacy_choice)}
        controls = []
        for title, page in pages:
            for widget in walk(page):
                if (isinstance(widget, (toga.Switch, toga.Selection, toga.NumberInput, toga.Slider, toga.TextInput))
                        and not isinstance(widget, (PasswordInput, toga.PasswordInput))
                        and title != 'Reset' and id(widget) not in exempt):
                    controls.append((title, widget))
        self.assertGreater(len(controls), 12)
        missing = [(title, getattr(widget, 'accessible_name', '') or type(widget).__name__)
                   for title, widget in controls if getattr(widget, '_preference_reset', None) is None]
        self.assertEqual(missing, [], f'each setting declares the stored value its ↶ resets: {missing}')
        for title, widget in controls:
            binding = widget._preference_reset
            with self.subTest(page=title, setting=widget._preference_title):
                self.assertIsNotNone(binding.button, 'its row shows the ↶ control')
                self.assertIs(binding.button.style.visibility == 'visible', binding.stored)

    def test_each_settings_category_has_its_own_icon(self):
        from mobile.settings.categories import CATEGORIES
        from mobile.ui.control_icons import ICONS
        icons = {category.title: category.icon for category in CATEGORIES}
        self.assertEqual(icons['Connections'], 'connections')
        symbols = {title: ICONS[name][0] for title, name in icons.items()}
        self.assertNotEqual(symbols['Connections'], symbols['Workspaces'], 'Connections is not a folder')
        self.assertEqual(len(set(symbols.values())), len(symbols), symbols)

    def test_no_settings_text_number_or_choice_field_has_its_own_outline(self):
        import toga
        from services.mobile_features import FEATURES
        from mobile.settings.feature_pages.pages import show_feature
        from mobile.settings.remarkable import TabletSettingsPage
        from mobile.settings import trusted_wifi
        from mobile.settings.licenses import show_licenses
        app = self.make_app()
        app.show_settings()
        nav = app.settings_navigation
        pages = []
        for title in list(nav.sections):
            nav.choose(title)
            pages.append((title, nav.sections[title]))
        for feature in FEATURES:
            app.set_feature_enabled(feature.name, True)
            pages.append((feature.label, show_feature(app, feature.name)))
        shown = []
        with patch.object(app, 'show_view', side_effect=lambda view, **kwargs: shown.append(view)), \
                patch.object(app.loop, 'create_task', side_effect=lambda coroutine: coroutine.close()), \
                patch('mobile.settings.licenses.installed_notices', return_value=[]):
            trusted_wifi.show(app)
            show_licenses(app)
        pages += [('Trusted Wi-Fi networks', shown[0]), ('Open-source licenses', shown[1]),
                  ('reMarkable', TabletSettingsPage(app).view)]
        fields = [(title, widget) for title, page in pages for widget in walk(page)
                  if isinstance(widget, (toga.TextInput, toga.NumberInput, toga.Selection))]
        self.assertGreater(len(fields), 12)
        outlined = [(title, getattr(widget, 'placeholder', '') or type(widget).__name__)
                    for title, widget in fields if not getattr(widget, '_form_borderless', False)]
        self.assertEqual(outlined, [], f'settings fields sit borderless in their grouped row: {outlined}')

    def test_reset_stores_nothing_and_applies_the_default_for_each_kind_of_control(self):
        from mobile.app.preferences import DEFAULTS, Preferences
        from mobile.settings.feature_pages.pages import show_feature
        app = self.make_app()
        app.show_settings()
        nav = app.settings_navigation
        nav.choose('App')
        nav.choose('Appearance')
        reading = show_feature(app, 'reading')
        controls = [nav.sections['App'].restart_choice, app.snow_choice, app.markdown_font_size_choice,
                    reading.epub_section.epub_controls['line_spacing'], app.magnifier_choice]
        for control in controls:
            binding = control._preference_reset
            key, = binding.keys
            with self.subTest(key=key):
                self.assertEqual(binding.button.style.visibility, 'hidden', 'nothing is stored yet')
                # A chosen value equal to the default still shows ↶.
                app.preferences.save(**{key: DEFAULTS[key]})
                self.assertEqual(binding.button.style.visibility, 'visible')
                binding.button.on_press()
                self.assertEqual(binding.button.style.visibility, 'hidden')
                self.assertFalse(Preferences(app.private_root).is_set(key))
        with patch.object(app.seasonal_snow, 'refresh') as snow:
            app.snow_choice.value = False
            snow.reset_mock()
            app.snow_choice._preference_reset.button.on_press()
            snow.assert_called_once_with()
        self.assertTrue(app.snow_choice.value, 'snow is back on, as by default')
        self.assertNotIn('seasonal_snow', app.preferences.path.read_text())

    def test_font_reset_shows_only_for_a_stored_size_and_removes_it(self):
        from mobile.app.preferences import DEFAULTS, Preferences
        app = self.make_app()
        keys = ('markdown_font_size', 'text_font_size', 'epub_font_size')
        app.show_settings()
        app.settings_navigation.choose('Appearance')
        from mobile.settings.feature_pages.pages import show_feature
        show_feature(app, 'reading')
        resets = {key: getattr(app, key + '_choice').parent.children[1] for key in keys}
        self.assertTrue(all(reset.style.visibility == 'hidden' for reset in resets.values()),
                        'nothing is stored yet')
        # A chosen size stays resettable even when it equals the default.
        app.text_font_size_choice.value = '20'
        app.text_font_size_choice.value = DEFAULTS['text_font_size']
        self.assertTrue(app.preferences.is_set('text_font_size'))
        self.assertEqual(resets['text_font_size'].style.visibility, 'visible')
        for key in ('markdown_font_size', 'epub_font_size'):
            getattr(app, key + '_choice').value = '23'
        for title, key in zip(('Markdown', 'Text', 'EPUB'), keys, strict=True):
            choice, reset = getattr(app, key + '_choice'), resets[key]
            self.assertEqual(reset.accessible_name, f'Reset {title} font size to default')
            self.assertEqual(reset.style.visibility, 'visible')
            # Reset shows the default through the size's own handler, then
            # removes the stored size; if removing fails, the default stays
            # stored and ↶ stays available.
            with patch.object(app.preferences, 'reset', side_effect=OSError('Save failed')):
                reset.on_press()
            self.assertEqual(choice.value, DEFAULTS[key])
            self.assertTrue(app.preferences.is_set(key))
            self.assertEqual(reset.style.visibility, 'visible')
            self.assertEqual(app.settings_status.text, 'Save failed')
            with patch.object(app.preferences, 'reset', wraps=app.preferences.reset) as removed:
                reset.on_press()
                removed.assert_called_once_with(key)
            self.assertEqual(choice.value, DEFAULTS[key])
            self.assertEqual(reset.style.visibility, 'hidden')
        saved = Preferences(app.private_root)
        self.assertFalse(any(saved.is_set(key) for key in keys))
        self.assertFalse(any(key in saved.path.read_text() for key in keys))

    def test_restart_setting_only_saves_its_own_value_and_recovers_after_failure(self):
        app = self.make_app()
        with patch.object(app.adaptive, 'content_width', return_value=390):
            app.show_settings()
            app.settings_navigation.choose('App')
            choice = app.settings_navigation.sections['App'].restart_choice
            self.assertEqual(choice.value, 'Reopen last document')
            with patch.object(app.preferences, 'save', side_effect=OSError('Save failed')):
                choice.value = 'Start at Home'
            self.assertEqual(choice.value, 'Reopen last document')
            self.assertEqual(app.settings_status.text, 'Save failed')
            with patch.object(app, 'refresh_document_overview') as documents, \
                    patch.object(app.preferences, 'save', wraps=app.preferences.save) as save:
                choice.value = 'Start at Home, keep documents open'
                documents.assert_not_called()
                save.assert_called_once_with(document_restart='keep_open')
            self.assertEqual(app.preferences.values['document_restart'], 'keep_open')

    def test_explanations_follow_options_and_about_stays_at_bottom(self):
        with TemporaryDirectory() as directory:
            LogisticsMobile.storage_root = Path(directory)
            self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
            app = LogisticsMobile('Logistics Mobile', 'io.github.ispaure.logisticsmobile', version='0.1.5')
            app.show_settings()
            section = app.settings_navigation.sections['App']
            app.settings_navigation.sections['Appearance']
            box = app.settings_navigation.sections['About']
            choice = section.restart_choice
            label, field = choice.parent.parent.children
            self.assertEqual(label.text, 'On restart')
            control, reset = field.children
            self.assertIs(control, choice)
            self.assertEqual(reset.accessible_name, 'Reset On restart to default')
            self.assertEqual(reset.style.visibility, 'hidden', 'the restart choice follows its default')
            self.assertEqual([row.value for row in choice.items],
                             ['Start at Home', 'Reopen last document', 'Start at Home, keep documents open'])
            group = choice.parent.parent.parent
            note = section.children[section.children.index(group) + 1]
            self.assertTrue(choice._impl._surface_eink_outlined)
            self.assertFalse(group._impl._surface_eink_outlined)
            self.assertFalse(note._impl._surface_eink_outlined)
            from mobile.settings.app import RESTART_CHOICES
            self.assertEqual(note.text.replace('\n', ' '), RESTART_CHOICES['resume'][1])
            self.assertLess(note.style.font_size, label.style.font_size)
            self.assertEqual(list(app.settings_navigation.sections)[-2:], ['About', 'Reset'])
            self.assertEqual(box.children[0].text, 'About')
            self.assertIs(box.children[1], app.build_version_label)
            self.assertIn('0.1.5', app.build_version_label.text)
            self.assertIsNotNone(app.build_version_label.style.color)
            from mobile.app.preferences import Preferences
            for control, key, value, saved in (
                    (choice, 'document_restart', 'Start at Home', 'home'),
                    (choice, 'document_restart', 'Start at Home, keep documents open', 'keep_open'),
                    (app.text_font_size_choice, 'text_font_size', '23', '23')):
                control.value = value
                self.assertEqual(Preferences(app.private_root).values[key], saved)
            self.assertEqual(app.preferences.values['document_restart'], 'keep_open')

    def test_about_opens_before_build_information_finishes_and_refits_result(self):
        from threading import Event
        app = self.make_app()
        entered, release = Event(), Event()
        def slow_information(version):
            entered.set()
            release.wait(5)
            return 'Installed build\n' + 'abcdef' * 30
        with patch('mobile.settings.help.build_information', side_effect=slow_information), \
                patch.object(app.adaptive, 'content_width', return_value=390):
            app.show_settings()
            app.settings_navigation.buttons['About'].on_press()
            label = app.build_version_label
            self.assertIn('Loading build information…', label.text)
            self.assertIs(app.body.children[0], app.settings_navigation.options['About'])
            async def finish():
                try:
                    for _ in range(100):
                        if entered.is_set():
                            break
                        await asyncio.sleep(.01)
                    self.assertTrue(entered.is_set())
                    self.assertIn('Loading build information…', label.text)
                    app.routes.back()
                    self.assertIs(app.body.children[0], app.settings_navigation)
                finally:
                    release.set()
                await app.build_information_task
            app.loop.run_until_complete(finish())
            self.assertIn('Installed build', label.text)
            self.assertGreater(len(label.text.splitlines()), 2)
            app.settings_navigation.buttons['About'].on_press()
            self.assertIs(app.build_version_label, label)

    def test_help_about_reuses_build_page_and_back_returns_to_help(self):
        import toga
        app = self.make_app()
        with patch.object(app.adaptive, 'content_width', return_value=390):
            app.show_settings()
            nav = app.settings_navigation
            nav.choose('Help')
            def descendants(widget):
                yield widget
                for child in widget.children:
                    yield from descendants(child)
            entry = next(widget for widget in descendants(nav.sections['Help'])
                         if isinstance(widget, toga.Button) and widget.text == 'About')
            entry.on_press()
            self.assertEqual(app.routes.screens['settings'][-1][0], 'settings-about')
            self.assertIs(app.body.children[0], nav.options['About'])
            app.loop.run_until_complete(app.build_information_task)
            app.routes.back()
            self.assertIs(app.body.children[0], nav.options['Help'])

    def test_about_keeps_licenses_reachable_when_build_information_fails(self):
        app = self.make_app()
        with patch('mobile.settings.help.build_information', side_effect=ValueError('old manifest')):
            app.show_settings()
            app.settings_navigation.choose('About')
            app.loop.run_until_complete(app.build_information_task)
        self.assertIn('Build information unavailable.', app.build_version_label.text)
        self.assertTrue(app.settings_navigation.sections['About'].children)

    def test_help_documentation_first_and_android_developer_settings_hidden_in_more(self):
        import toga
        from mobile.settings.categories import SettingsCategories
        from mobile.settings.forms import settings_presentation, fit_section
        from unittest.mock import AsyncMock
        app = self.make_app()
        class AndroidImpl:
            __module__ = 'toga_android.app'
        developer = AsyncMock()
        host = SimpleNamespace(_impl=AndroidImpl(), open_android_developer_settings=developer,
                               settings_navigation=SimpleNamespace(detail_width=390))
        help_page = SettingsCategories(host).help()
        self.assertEqual(help_page.children[1].text, 'Mobile documentation')
        more = help_page.children[-1]
        toggle = more.children[0]
        self.assertEqual(toggle.text, 'More +')
        self.assertEqual(len(more.children), 1)
        settings_presentation(help_page)
        fit_section(help_page, 390)
        toggle.on_press()
        self.assertEqual(toggle.text, 'More −')
        def descendants(widget):
            yield widget
            for child in widget.children:
                yield from descendants(child)
        entry = next(widget for widget in descendants(more) if isinstance(widget, toga.Button)
                     and widget.text.replace('\n', ' ') == 'Android Developer Settings')
        self.assertFalse(getattr(entry, '_settings_disclosure', False))
        self.assertTrue(hasattr(entry, '_settings_available_width'))
        app.loop.run_until_complete(entry.on_press())
        developer.assert_awaited_once()
        toggle.on_press()
        self.assertEqual(len(more.children), 1)
        self.assertIsNone(entry.parent.parent.parent)

    def test_help_omits_android_more_on_other_platforms(self):
        from mobile.settings.categories import SettingsCategories
        app = self.make_app()
        page = SettingsCategories(app).help()
        self.assertEqual([child.text for child in page.children],
                         ['Help', 'Mobile documentation', 'About'])

    def test_about_recognizes_chaquopy_linux_as_android(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'source.json'
            path.write_text(json.dumps(dict(logistics_commit='a' * 40)))
            with patch('mobile.settings.information.sys.platform', 'linux'), \
                    patch('sys.getandroidapilevel', return_value=36, create=True):
                text = build_information('0.2.0', path)
            self.assertIn('Platform: Android', text)
            self.assertNotIn('Platform: linux', text)

    def test_about_uses_packaged_identity_without_git(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'source.json'
            path.write_text(json.dumps(dict(logistics_commit='a' * 40,
                logistics_committed_at='2026-10-15T12:34:00+00:00', dirty=True,
                source_sha256='b' * 64)))
            with patch('mobile.settings.information.installed_build') as git, \
                    patch('mobile.settings.information.sys.platform', 'ios'):
                text = build_information('0.1.5', path)
            git.assert_not_called()
            self.assertIn('0.1.5 · aaaaaaaaaa', text)
            self.assertIn('2026-10-15', text)
            self.assertIn('modified', text)
            self.assertIn('Platform: iOS / iPadOS', text)
            self.assertIn('Source: bbbbbbbbbbbb', text)

    def test_about_finds_build_manifest_at_mobile_package_root(self):
        with TemporaryDirectory() as directory:
            package = Path(directory) / 'mobile'
            settings = package / 'settings'
            settings.mkdir(parents=True)
            (package / 'source.json').write_text(json.dumps(dict(
                logistics_commit='c' * 40,
                logistics_committed_at='2026-10-24T12:34:00+00:00',
                dirty=True, source_sha256='d' * 64)))
            with patch('mobile.settings.information.__file__', str(settings / 'information.py')), \
                    patch('mobile.settings.information.installed_build') as fallback, \
                    patch('mobile.settings.information.sys.platform', 'android'):
                text = build_information('0.1.5')
            fallback.assert_not_called()
            self.assertIn('0.1.5 · cccccccccc', text)
            self.assertRegex(text, r'2026-10-24 \d{2}:\d{2}')
            self.assertIn('modified', text)
            self.assertIn('Platform: Android', text)
            self.assertIn('Source: dddddddddddd', text)
