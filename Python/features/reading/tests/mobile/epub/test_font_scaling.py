"""Per-format preferences and gesture updates preserve document content."""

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
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

import toga
from toga.style import Pack, TogaApplicator
from toga_dummy.utils import EventLog

from mobile.app.application import LogisticsMobile
from mobile.app.preferences import Preferences
from mobile.reading.font_scaling import FONT_KEYS, refresh
from mobile.settings.feature_pages.pages import show_feature


class FontScalingTests(unittest.TestCase):
    def test_ios_markdown_source_uses_webview_units_on_open_and_refresh(self):
        with patch('mobile.ui.metrics.native_backend', return_value='toga_iOS.widgets'):
            self.app.preferences.values['markdown_font_size'] = '16'
            self.app.create_chosen_document('md')
            owner = self.app.editor_view
            self.assertEqual(owner.editor.style.font_size, 16)
            owner.editor.value = '# Unsaved draft'
            self.app.preferences.values['markdown_font_size'] = '24'
            refresh(self.app)
            self.assertEqual(owner.editor.style.font_size, 24)
            self.assertEqual(self.applied_font(owner.editor).size, 18)
            owner.apply_split(0)
            self.assertEqual(owner.editor.style.font_size, 24)
            self.assertEqual(self.applied_font(owner.editor).size, 18)
            self.assertEqual(owner.editor.value, '# Unsaved draft')
            self.assertEqual(owner.formatted.font_size, 24)

    @staticmethod
    def applied_font(widget):
        return EventLog.performed_actions(widget, 'set font')[-1]['font']

    def test_mobile_font_adapter_covers_initial_fonts_and_later_style_changes(self):
        from commonUtils.ui.native.forms import FittedLabel
        for backend in ('toga_iOS.widgets.label', 'toga_android.widgets.label'):
            for base, args in ((toga.Label, ('Caption',)), (FittedLabel, ('Shared label',)),
                               (toga.Button, ('Action',)), (toga.TextInput, ())):
                with self.subTest(backend=backend, widget=base):
                    widget_type = type('MobileControl', (base,), {'backend_name': backend})
                    widget = widget_type(*args, style=Pack(font_size=16, height=48))
                    self.assertEqual(widget.style.font_size, 16)
                    self.assertEqual(self.applied_font(widget).size, 12)
                    widget.style.font_size = 24
                    self.assertEqual(widget.style.font_size, 24)
                    self.assertEqual(self.applied_font(widget).size, 18)
                    widget.style.font_weight = 'bold'
                    self.assertEqual(self.applied_font(widget).size, 18)
                    self.assertEqual(self.applied_font(widget).weight, 'bold')
                    self.assertEqual(widget.style.height, 48)

    def test_font_adapter_installs_once_and_preserves_font_attributes_and_defaults(self):
        from mobile.ui.metrics import install_font_units
        original = TogaApplicator.set_font
        install_font_units()
        install_font_units()
        self.assertIs(TogaApplicator.set_font, original)
        label_type = type('MobileLabel', (toga.Label,), {'backend_name': 'toga_iOS.widgets.label'})
        label = label_type('Text', style=Pack(font_size=17, font_family='monospace',
                                            font_weight='bold', font_style='italic'))
        font = self.applied_font(label)
        self.assertEqual((font.size, font.family, font.weight, font.style, font.variant),
                         (13, 'monospace', 'bold', 'italic', 'normal'))
        self.assertEqual(label.style.font_size, 17)
        default = label_type('System default')
        self.assertEqual(self.applied_font(default).size, -1)

    def test_font_adapter_does_not_convert_other_backends(self):
        for backend in ('toga_cocoa.widgets.label', 'toga_winforms.widgets.label',
                        'toga_gtk.widgets.label', 'toga_dummy.widgets.label'):
            with self.subTest(backend=backend):
                label_type = type('OtherLabel', (toga.Label,), {'backend_name': backend})
                label = label_type('Text', style=Pack(font_size=16))
                self.assertEqual(self.applied_font(label).size, 16)

    def test_settings_and_workspace_controls_are_not_converted_twice(self):
        from mobile.ui.metrics import BODY_TEXT, CAPTION_TEXT, CONTROL_TEXT
        from mobile.workspaces.style import folder_name
        from mobile.settings.forms import OPTION_FONT_SIZE, NOTE_FONT_SIZE
        self.assertEqual((OPTION_FONT_SIZE, NOTE_FONT_SIZE), (CONTROL_TEXT, CAPTION_TEXT))
        label_type = type('MobileLabel', (toga.Label,), {'backend_name': 'toga_android.widgets.label'})
        label = label_type('Body')
        folder_name(label)
        self.assertEqual(label.style.font_size, BODY_TEXT)
        self.assertEqual(self.applied_font(label).size, 13)

    def setUp(self):
        self.directory = TemporaryDirectory()
        LogisticsMobile.storage_root = Path(self.directory.name)
        self.app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')

    def tearDown(self):
        for owner in self.app.text_views.values():
            owner.dispose()
        self.app.loop.run_until_complete(asyncio.sleep(0))
        self.app.main_window.close()
        close_loop(self.app.loop)
        LogisticsMobile.storage_root = None
        self.directory.cleanup()

    def test_retired_editors_and_webviews_ignore_refresh_and_gestures(self):
        self.app.create_chosen_document('md')
        owner = self.app.editor_view
        self.app.show_preview()
        widgets = (owner.editor, owner.formatted.view, owner.preview)
        bindings = [widget._font_binding for widget in widgets]
        owner.dispose()
        self.assertTrue(all(binding.closed for binding in bindings))
        before = owner.editor.style.font_size
        with patch.object(self.app.preferences, 'save') as save:
            for binding in bindings:
                binding.gesture('begin')
                binding.gesture('change', 2)
                binding.gesture('end')
            self.app.preferences.values['markdown_font_size'] = '24'
            refresh(self.app)
            save.assert_not_called()
        self.assertEqual(owner.editor.style.font_size, before)
        self.app.create_chosen_document('md')
        self.assertFalse(self.app.editor._font_binding.closed)
        self.assertEqual(self.app.editor.style.font_size, 24)

    def test_closed_widget_does_not_receive_refresh_even_before_binding_disposal(self):
        self.app.create_chosen_document('txt')
        editor = self.app.editor
        editor.dispose()
        before = editor.style.font_size
        self.app.preferences.values['text_font_size'] = '24'
        refresh(self.app)
        self.assertEqual(editor.style.font_size, before)

    def test_legacy_size_migrates_and_categories_remain_independent_after_save(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'preferences.ini'
            path.write_text('[Mobile]\nfont_size = 23\nmarkdown_font_size = 19\n')
            prefs = Preferences(directory)
            self.assertEqual([prefs.values[key] for key in FONT_KEYS], ['19', '23', '23'])
            prefs.save(text_font_size='27')
            self.assertEqual([Preferences(directory).values[key] for key in FONT_KEYS], ['19', '27', '23'])
            for key in FONT_KEYS:
                with self.assertRaises(ValueError):
                    prefs.save(**{key: '33'})

    def test_settings_offer_one_independent_size_for_each_category(self):
        self.app.show_settings()
        self.app.settings_navigation.choose('Appearance')
        show_feature(self.app, 'reading')
        for key, size in zip(FONT_KEYS, ('20', '24', '28')):
            getattr(self.app, key + '_choice').value = size
        self.assertEqual([Preferences(self.app.private_root).values[key] for key in FONT_KEYS], ['20', '24', '28'])

    def test_justification_settings_persist_independently_and_reload(self):
        self.app.show_settings()
        nav = self.app.settings_navigation
        nav.choose('Appearance')
        self.assertFalse(self.app.markdown_justify_choice.value)
        self.app.markdown_justify_choice.value = True
        saved = Preferences(self.app.private_root)
        self.assertEqual(saved.values['markdown_justify'], 'true')
        self.assertEqual(saved.values['epub_justify'], 'false')
        show_feature(self.app, 'reading')
        self.app.epub_justify_choice.value = True
        self.app.markdown_justify_choice.value = False
        saved = Preferences(self.app.private_root)
        self.assertEqual(saved.values['markdown_justify'], 'false')
        self.assertEqual(saved.values['epub_justify'], 'true')
        self.app.reload_preferences()
        self.assertFalse(hasattr(self.app, 'epub_justify_choice'))
        self.app.settings_navigation.choose('Features')
        show_feature(self.app, 'reading')
        self.assertTrue(self.app.epub_justify_choice.value)
        for key in ('markdown_justify', 'epub_justify'):
            with self.assertRaises(ValueError):
                self.app.preferences.save(**{key: 'invalid'})

    def test_justification_reflows_open_markdown_without_replacing_unsaved_content(self):
        self.app.create_chosen_document('md')
        owner = self.app.editor_view
        owner.editor.value = '# Unsaved heading\n\nParagraph with words.\n'
        self.app.show_preview()
        formatted, preview = owner.formatted, owner.preview
        formatted.view.evaluate_javascript = AsyncMock()
        preview.evaluate_javascript = AsyncMock()
        self.app.show_settings()
        self.app.settings_navigation.choose('Appearance')
        with patch.object(formatted.view, 'set_content') as formatted_load, patch.object(preview, 'set_content') as preview_load:
            for enabled, alignment in ((True, 'justify'), (False, 'start')):
                self.app.markdown_justify_choice.value = enabled
                self.app.loop.run_until_complete(asyncio.sleep(0))
                for web in (formatted.view, preview):
                    self.assertIn("'--logistics-text-align','" + alignment + "'", web.evaluate_javascript.call_args.args[0])
            formatted_load.assert_not_called()
            preview_load.assert_not_called()
        self.assertEqual(owner.editor.value, '# Unsaved heading\n\nParagraph with words.\n')
        self.assertTrue(owner.document.modified)

    def test_epub_appearance_and_renderer_share_justification_preference(self):
        from features.reading.epub.reader.mobile.typography import css, options
        self.app.show_settings()
        form = show_feature(self.app, 'reading').epub_section
        self.assertFalse(form.justify_choice.value)
        form.justify_choice.value = True
        self.assertEqual(self.app.preferences.values['epub_justify'], 'true')
        typography = options(self.app.preferences.values)
        self.assertTrue(typography['justify'])
        self.assertIn('p,li{text-align:var(--logistics-text-align,justify)', css(16, 16, 'system', **typography))
        self.assertIn('p,li{text-align:var(--logistics-text-align,start)', css(16, 16, 'system'))


    def test_pinch_commits_once_clamps_and_updates_other_editors_of_same_format(self):
        self.app.create_chosen_document('txt')
        first = self.app.editor_view
        first.editor.value = 'Unsaved words'
        self.app.create_chosen_document('txt')
        second = self.app.editor_view
        binding = first.editor._font_binding
        with patch.object(self.app.preferences, 'save', wraps=self.app.preferences.save) as save:
            binding.gesture('begin')
            binding.gesture('change', 1.5)
            self.assertEqual(first.editor.style.font_size, 24)
            save.assert_not_called()
            binding.gesture('end')
            save.assert_called_once_with(text_font_size='24')
        self.assertEqual(second.editor.style.font_size, 24)
        self.assertEqual(first.editor.value, 'Unsaved words')
        self.assertTrue(first.document.modified)
        self.assertEqual(self.app.preferences.values['markdown_font_size'], '16')
        binding.gesture('begin')
        binding.gesture('change', 100)
        binding.gesture('end')
        self.assertEqual(self.app.preferences.values['text_font_size'], '32')
        binding.gesture('begin')
        binding.gesture('change', .01)
        binding.gesture('cancel')
        self.assertEqual(first.editor.style.font_size, 32)

    def test_markdown_pinch_reflows_preview_and_formatted_editor_without_reload(self):
        self.app.create_chosen_document('md')
        owner = self.app.editor_view
        owner.editor.value = '# Unsaved heading\n'
        self.app.show_preview()
        formatted, preview = owner.formatted, owner.preview
        formatted.view.evaluate_javascript = AsyncMock()
        preview.evaluate_javascript = AsyncMock()
        with patch.object(formatted.view, 'set_content') as formatted_load, patch.object(preview, 'set_content') as preview_load:
            binding = preview._font_binding
            binding.gesture('begin')
            binding.gesture('change', 1.5)
            binding.gesture('end')
            self.app.loop.run_until_complete(asyncio.sleep(0))
            formatted_load.assert_not_called()
            preview_load.assert_not_called()
        self.assertEqual(formatted.font_size, 24)
        self.assertEqual(owner.editor.style.font_size, 24)
        self.assertIn("'24px'", preview.evaluate_javascript.call_args.args[0])
        self.assertEqual(owner.editor.value, '# Unsaved heading\n')
        self.assertTrue(owner.document.modified)

    def test_save_failure_restores_size_and_does_not_change_preferences(self):
        self.app.create_chosen_document('txt')
        binding = self.app.editor._font_binding
        with patch.object(self.app.preferences, 'save', side_effect=OSError('Read only')), self.assertLogs('mobile.reading.font_scaling'):
            binding.gesture('begin')
            binding.gesture('change', 2)
            binding.gesture('end')
        self.assertEqual(self.app.editor.style.font_size, 16)
        self.assertEqual(self.app.preferences.values['text_font_size'], '16')

    def test_settings_layout_boxes_and_pickers_have_transparent_card_backgrounds(self):
        import toga
        self.app.show_settings()
        sections = [self.app.settings_navigation.sections[title] for title in ('App', 'Appearance')]
        sections.append(show_feature(self.app, 'reading').epub_section)
        for section in sections:
            for group in section.children:
                if getattr(group, '_settings_group', False):
                    for row in group.children:
                        if isinstance(row, (toga.Box, toga.Selection)) and row.style.height != 1:
                            self.assertEqual(row._impl._surface_roles[0], 'transparent')
        self.app.preferences.save(text_font_size='25')
        refresh(self.app)
        self.assertEqual(self.app.text_font_size_choice.value, '25')

    def test_web_load_preserves_previous_handler_and_reapplies_current_size(self):
        import toga
        from mobile.reading.font_scaling import bind
        loaded = AsyncMock()
        web = toga.WebView(on_webview_load=loaded)
        web.evaluate_javascript = AsyncMock()
        bind(self.app, web, 'markdown', web=True)
        self.app.preferences.save(markdown_font_size='25')
        self.app.loop.run_until_complete(web.on_webview_load())
        self.app.loop.run_until_complete(asyncio.sleep(0))
        loaded.assert_awaited_once()
        self.assertIn("'25px'", web.evaluate_javascript.call_args.args[0])

    def test_ios_webkit_zoom_recognizer_may_be_absent_until_page_load(self):
        import toga
        from types import SimpleNamespace
        from mobile.reading.font_scaling import bind
        web = toga.WebView()
        binding = bind(self.app, web, 'markdown', web=True)
        web._impl.native = SimpleNamespace(scrollView=SimpleNamespace(pinchGestureRecognizer=None))
        with patch.object(type(web._impl), '__module__', 'toga_iOS.widgets.webview'):
            binding.disable_web_zoom()
            recognizer = SimpleNamespace(enabled=True)
            web._impl.native.scrollView.pinchGestureRecognizer = recognizer
            binding.disable_web_zoom()
            self.assertFalse(recognizer.enabled)

    def test_custom_native_editors_and_private_webviews_resolve_their_backend(self):
        from types import SimpleNamespace
        from commonUtils.ui.native.text_size import native_backend
        class AppleBackend:
            pass
        AppleBackend.__module__ = 'toga_iOS.widgets.webview'
        class PrivateBackend(AppleBackend):
            pass
        self.assertEqual(native_backend(SimpleNamespace(_impl=PrivateBackend())), 'toga_iOS.widgets.webview')
        self.assertEqual(native_backend(SimpleNamespace(backend_name='toga_android.widgets.multilinetextinput')),
                         'toga_android.widgets.multilinetextinput')

    def test_grouped_settings_match_the_app_palette_in_both_appearances(self):
        from mobile.ui.palette import LIGHT, DARK
        for colors in (LIGHT, DARK):
            self.assertEqual(colors['settings_background'], colors['window'])
            self.assertEqual(colors['settings_group'], colors['surface'])
