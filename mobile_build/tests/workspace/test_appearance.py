"""Palette readability and matching offline document surfaces."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import unittest
from commonUtils.ui.appearance.colors import contrast_ratio
from mobile.ui.palette import LIGHT, DARK, argb, themed_chapter, css_variables
from mobile.ui.markdown_preview import markdown_preview
from features.lm.conversations.mobile.presentation import transcript_document


class AppearanceTests(unittest.TestCase):
    def test_destination_status_and_transfer_webview_share_muted_palette_role(self):
        import re
        from features.rclone.transfers.mobile.surface import surface_html
        from mobile.documents.pickers.destination_controls import DestinationMessage
        from mobile.ui.palette import EINK

        status = DestinationMessage(250)
        status.value = 'Loading folders…'
        role = status.label._impl._surface_roles[1]
        html = surface_html()
        self.assertEqual(role, 'muted')
        self.assertRegex(html, r'\.status\{[^}]*color:var\(--muted\)')
        for colors in (LIGHT, DARK):
            self.assertIn(f'--{role}:{colors[role]}', html)
        eink = re.search(r':root\.eink\{[^}]*--muted:(#[0-9a-f]{3,6})', html)
        self.assertIsNotNone(eink)
        self.assertEqual(argb(eink.group(1)), argb(EINK[role]))
        for colors in (LIGHT, DARK, EINK):
            self.assertGreaterEqual(contrast_ratio(argb(colors[role]), argb(colors['window'])), 4.5)

    def test_confirmation_commands_use_accent_and_delete_keeps_danger(self):
        import toga
        from mobile.ui.appearance.controls import action_button
        primary = action_button(toga.Button('Move here'))
        delete = action_button(toga.Button('Delete'), destructive=True)
        self.assertEqual(primary._impl._surface_roles[1], 'accent')
        self.assertEqual(delete._impl._surface_roles[1], 'destructive')

    def test_slider_preview_supplies_the_same_opaque_accent_on_both_platforms(self):
        import toga
        from unittest.mock import patch
        from mobile.reading.reader_progress import style_slider, refresh_progress
        from mobile.ui.palette import accent_colors, set_eink_enabled, EINK
        slider = toga.Slider()
        slider._accent_preview = accent_colors(150, 60)
        self.addCleanup(set_eink_enabled, False)
        with patch('mobile.reading.reader_progress.native_style_slider') as paint:
            style_slider(slider)
            options = paint.call_args.kwargs
            for dark, color in enumerate(slider._accent_preview):
                self.assertEqual(options['palette'](bool(dark))['accent'], color)
                self.assertEqual(options['apple_color'].__self__.palette(bool(dark))['accent'], color)
            paint.reset_mock()
            refresh_progress()
            refreshed = [call for call in paint.call_args_list if call.args[0] is slider]
            self.assertEqual(len(refreshed), 1)
            self.assertEqual(refreshed[0].kwargs['palette']()['accent'], slider._accent_preview[0])
            set_eink_enabled(True)
            self.assertEqual(options['palette']()['accent'], EINK['accent'])

    def test_ios_switch_accent_targets_the_wrapped_native_switch(self):
        from types import SimpleNamespace as NS
        from unittest.mock import patch
        import toga
        from mobile.ui.appearance.surfaces import paint_accent_control
        class Impl:
            __module__ = 'toga_iOS.widgets.switch'
        impl = Impl()
        impl.interface = toga.Switch('Accent')
        impl.native, impl.native_switch = NS(), NS()
        with patch('mobile.ui.appearance.surfaces.apple_color', return_value='chosen'):
            paint_accent_control(impl)
        self.assertEqual(impl.native_switch.onTintColor, 'chosen')
        self.assertFalse(hasattr(impl.native, 'onTintColor'))

    def test_accent_spectrum_preserves_selected_saturation_and_semantic_roles(self):
        import colorsys
        from commonUtils.ui.appearance.colors import argb, contrast_ratio
        from mobile.ui.palette import set_accent, EINK
        before = [dict(colors) for colors in (LIGHT, DARK, EINK)]
        self.addCleanup(set_accent)
        for hue in range(0, 360, 7):
            for saturation in (0, 25, 65, 100):
                set_accent(hue, saturation)
                self.assertEqual(LIGHT['accent'], DARK['accent'])
                channels = [int(LIGHT['accent'][start:start + 2], 16) / 255 for start in (1, 3, 5)]
                self.assertAlmostEqual(colorsys.rgb_to_hls(*channels)[2], saturation / 100, delta=.01)
                for colors, original in zip((LIGHT, DARK), before):
                    self.assertEqual(colors['primary'], colors['accent'])
                    accent_roles = {'accent', 'primary', 'notes_selection'}
                    self.assertEqual({key: value for key, value in colors.items() if key not in accent_roles},
                                     {key: value for key, value in original.items() if key not in accent_roles})
                    self.assertGreaterEqual(contrast_ratio(argb(colors['text']), argb(colors['notes_selection'])), 4.5)
                self.assertEqual(EINK, before[2])
        set_accent()
        self.assertEqual(LIGHT['accent'], '#3363cc')
        from mobile.ui.palette import accent_colors
        from services.appearance_palette import DARK as DESKTOP_DARK
        self.assertEqual(accent_colors(), ('#3363cc', '#86aaff'))
        self.assertEqual(DARK['primary'], DARK['accent'])
        self.assertGreaterEqual(contrast_ratio(argb(DARK['accent']), argb(DARK['surface'])), 4.5)
        self.assertEqual(DESKTOP_DARK['accent'], '#3363cc')
        default_selection = LIGHT['notes_selection']
        set_accent(130, 70)
        self.assertNotEqual(LIGHT['notes_selection'], default_selection)
        set_accent()
        self.assertEqual(LIGHT['notes_selection'], default_selection)

    def test_full_saturation_violet_is_not_lightened_in_either_mode(self):
        from mobile.ui.palette import accent_colors
        self.assertEqual(accent_colors(249, 100), ('#2600ff', '#2600ff'))

    def test_accent_preferences_persist_and_reject_invalid_values(self):
        from tempfile import TemporaryDirectory
        from mobile.app.preferences import Preferences
        with TemporaryDirectory() as root:
            preferences = Preferences(root)
            self.assertEqual(preferences.values['accent_hue'], '221')
            preferences.save(accent_hue='123.5', accent_saturation='42')
            self.assertEqual(Preferences(root).values['accent_hue'], '123.5')
            for hue, saturation in (('nan', '1'), ('inf', '1'), ('360', '1'),
                                     ('0', '-1'), ('0', '101'), ('bad', '2')):
                with self.assertRaises(ValueError):
                    preferences.save(accent_hue=hue, accent_saturation=saturation)
            self.assertEqual(Preferences(root).values['accent_saturation'], '42')

    def test_ios_workspace_group_anchor_supports_method_and_property_getters(self):
        from types import SimpleNamespace as NS
        from mobile.workspaces.style import tree_anchor

        class Impl:
            __module__ = 'toga_iOS.widgets.label'

        impl = Impl()
        label = NS(_impl=impl, style=NS(margin_left=0))
        for getter in (NS(width=40), lambda: NS(width=40)):
            impl.native = NS(intrinsicContentSize=getter)
            self.assertEqual(tree_anchor(label), 20)
        impl.native = NS(intrinsicContentSize=lambda: NS(width=200))
        self.assertEqual(tree_anchor(label), 32)

    def test_browser_navigation_returns_to_accent_without_losing_eink_outlines(self):
        import sys
        from types import SimpleNamespace as NS
        from unittest.mock import MagicMock, patch
        from mobile.ui.appearance.surfaces import paint_surface
        from mobile.files.browser_location import browser_command
        from mobile.ui.palette import EINK, set_eink_enabled

        class Impl:
            __module__ = 'toga_android.widgets.button'
        class Colors:
            def __new__(cls, states, colors):
                return NS(states=states, colors=colors)
            valueOf = staticmethod(lambda value: value)
        impl = Impl()
        button = NS(_impl=impl, on_press=lambda: None)
        impl.interface, impl.native, impl.scale_in = button, MagicMock(), lambda value: value
        drawable = MagicMock()
        modules = {'android': NS(R=NS(attr=NS(state_enabled=1))),
                   'android.content.res': NS(ColorStateList=Colors),
                   'android.graphics.drawable': NS(GradientDrawable=lambda: drawable,
                                                   RippleDrawable=MagicMock())}
        try:
            with patch.dict(sys.modules, modules):
                for index, (eink, colors) in enumerate(((False, LIGHT), (True, EINK), (False, DARK))):
                    set_eink_enabled(eink)
                    impl.native.getResources().getConfiguration().uiMode = 0x20 if colors is DARK else 0x10
                    drawable.setStroke.reset_mock()
                    if index == 0:
                        browser_command(button)
                    else:
                        paint_surface(impl, 8)
                    drawable.setColor.assert_called_with(0)
                    if eink:
                        drawable.setStroke.assert_called_with(1, argb('#000000'))
                    else:
                        drawable.setStroke.assert_not_called()
                    tint = impl.native.setTextColor.call_args.args[0]
                    self.assertEqual(tint.colors, [argb(colors['muted']), argb(colors['accent'])])
        finally:
            set_eink_enabled(False)

    def test_android_filled_commands_follow_theme_and_preserve_eink_boundary(self):
        import sys
        from types import SimpleNamespace as NS
        from unittest.mock import MagicMock, patch
        from mobile.ui.appearance.controls import outline_command
        from mobile.ui.appearance.surfaces import paint_surface
        from commonUtils.ui.native.appearance import clear_surface_caches
        from mobile.ui.palette import EINK, set_eink_enabled

        class Impl:
            __module__ = 'toga_android.widgets.button'

        impl = Impl()
        # Backend creation happens before interface._impl exists.
        impl.interface = NS(on_press=lambda: None)
        impl.native = MagicMock()
        impl.scale_in = lambda value: value * 2
        drawable = MagicMock()
        class Colors:
            def __new__(cls, states, colors):
                return NS(states=states, colors=colors)
            valueOf = staticmethod(lambda value: value)
        ripple = MagicMock()
        modules = {'android': NS(R=NS(attr=NS(state_enabled=1))),
                   'android.content.res': NS(ColorStateList=Colors),
                   'android.graphics.drawable': NS(GradientDrawable=lambda: drawable,
                                                   RippleDrawable=ripple)}
        try:
            with patch.dict(sys.modules, modules):
                for index, (dark, eink, colors, row) in enumerate((
                        (False, False, LIGHT, False), (True, False, DARK, False),
                        (False, True, EINK, False), (False, True, EINK, True),
                        (False, False, LIGHT, True))):
                    set_eink_enabled(eink)
                    drawable.reset_mock()
                    clear_surface_caches()
                    impl._list_row = row
                    impl.native.getBackground.return_value.setColor.reset_mock()
                    impl.native.getResources().getConfiguration().uiMode = 0x20 if dark else 0x10
                    if index == 0:
                        outline_command(impl)
                    else:
                        paint_surface(impl, 8)
                    if eink and not row:
                        drawable.setStroke.assert_called_with(2, argb(colors['border']))
                    else:
                        drawable.setStroke.assert_not_called()
                    ripple_tint = impl.native.getBackground.return_value.setColor
                    if eink and row:
                        ripple_tint.assert_called_once_with(0x66000000)
                    else:
                        ripple_tint.assert_not_called()
                    drawable.setColor.assert_called_with(argb(colors['surface']))
                    # High contrast changes colors/outlines while preserving normal geometry.
                    drawable.setCornerRadius.assert_called_with(16)
                    tint = impl.native.setTextColor.call_args.args[0]
                    self.assertEqual(tint.states, [[-1], []])
                    self.assertEqual(tint.colors, [argb(colors['muted']), argb(colors['text'])])
                    impl.native.setBackgroundTintList.assert_called_with(None)
                    impl.native.setBackground.assert_called_with(
                        ripple.return_value.getConstantState.return_value.newDrawable.return_value.mutate.return_value)
                    impl.native.setSelected.assert_not_called()
        finally:
            set_eink_enabled(False)

    def test_eink_surface_defaults_keep_passive_surfaces_and_list_rows_flat(self):
        import toga
        from unittest.mock import patch
        from mobile.ui.appearance import surfaces

        label, wrapper, button = toga.Label('Status'), toga.Box(), toga.Button('Open')
        with patch.object(surfaces._surface_painter, 'paint') as painter:
            for widget, has_outline in ((label, False), (wrapper, False), (button, True)):
                with self.subTest(widget=type(widget).__name__):
                    surfaces.surface(widget)
                    style = painter.call_args.args[1]
                    self.assertFalse(style.outlined)
                    self.assertEqual(style.high_contrast_outlined, has_outline)

            button._impl._list_row = True
            surfaces.paint_surface(button._impl, 12)
            self.assertFalse(painter.call_args.args[1].high_contrast_outlined)

            surfaces.surface(button, outlined=True)
            style = painter.call_args.args[1]
            self.assertTrue(style.outlined)
            self.assertTrue(style.high_contrast_outlined)

            surfaces.surface(button, outlined=True, eink_outlined=False)
            style = painter.call_args.args[1]
            self.assertTrue(style.outlined)
            self.assertFalse(style.high_contrast_outlined)

            surfaces.surface(wrapper, eink_outlined=True)
            style = painter.call_args.args[1]
            self.assertFalse(style.outlined)
            self.assertTrue(style.high_contrast_outlined)

    def test_android_progress_restores_independent_native_tints_after_eink(self):
        import toga
        from types import SimpleNamespace as NS
        from unittest.mock import Mock, call, patch
        from mobile.ui.appearance.surfaces import paint_accent_control
        from mobile.ui.palette import set_eink_enabled

        class Impl:
            __module__ = 'toga_android.widgets.progressbar'

        self.addCleanup(set_eink_enabled, False)
        set_eink_enabled(False)
        impl = Impl()
        impl.interface = toga.ProgressBar(max=100, value=21)
        impl.native = Mock()
        fill, indeterminate = object(), object()
        impl.native.getProgressTintList.return_value = fill
        impl.native.getProgressBackgroundTintList.return_value = None
        impl.native.getIndeterminateTintList.return_value = indeterminate
        colors = NS(valueOf=lambda value: value)
        with patch.dict('sys.modules', {'android.content.res': NS(ColorStateList=colors)}):
            paint_accent_control(impl)
            self.assertEqual(impl.native.mock_calls, [])
            set_eink_enabled(True)
            paint_accent_control(impl)
            paint_accent_control(impl)
            set_eink_enabled(False)
            paint_accent_control(impl)
            paint_accent_control(impl)
        self.assertEqual(impl.native.mock_calls, [
            call.getProgressTintList(), call.getProgressBackgroundTintList(), call.getIndeterminateTintList(),
            call.setProgressTintList(argb('#000000')), call.setProgressBackgroundTintList(argb('#767676')),
            call.setIndeterminateTintList(argb('#000000')),
            call.setProgressTintList(fill), call.setProgressBackgroundTintList(None),
            call.setIndeterminateTintList(indeterminate),
        ])

    def test_command_boundaries_contrast_with_light_dark_and_chat_surfaces(self):
        from mobile.ui.palette import EINK
        for colors in (LIGHT, DARK, EINK):
            for background in ('surface', 'window', 'alternate', 'chat_background', 'chat_input'):
                if background in colors:
                    with self.subTest(background=background, colors=colors):
                        self.assertGreaterEqual(contrast_ratio(argb(colors['control_border']),
                                                               argb(colors[background])), 3)

    def test_android_alert_dimming_is_applied_before_show_without_changing_completion(self):
        import sys
        from types import SimpleNamespace as NS
        from unittest.mock import Mock, patch
        from mobile.ui.appearance.backend_install import show_android_dialog
        events = []
        window = NS(addFlags=lambda value: events.append(('flags', value)),
                    setDimAmount=lambda value: events.append(('dim', value)))
        impl = NS(native=NS(getWindow=lambda: window))
        host, future, result = object(), object(), object()
        def show(dialog, owner, completion):
            self.assertIs(dialog, impl)
            self.assertIs(owner, host)
            self.assertIs(completion, future)
            self.assertEqual(events, [('flags', 2), ('dim', .5)])
            return result
        with patch.dict(sys.modules, {'android.view': NS(WindowManager=NS(
                LayoutParams=NS(FLAG_DIM_BEHIND=2)))}):
            self.assertIs(show_android_dialog(impl, host, future, show=show), result)
            # Unsupported picker backends still complete through Toga normally.
            impl.native = None
            fallback = Mock()
            show_android_dialog(impl, host, future, show=fallback)
            fallback.assert_called_once_with(impl, host, future)

    def test_folder_states_have_distinct_shapes_and_readable_light_dark_colors(self):
        from mobile.ui.control_icons import ICONS
        from mobile.ui.palette import EINK
        self.assertNotEqual(ICONS['folder_locked'][2], ICONS['folder_unlocked'][2])
        for colors in (LIGHT, DARK):
            self.assertEqual(colors['folder'], colors['folder_unlocked'])
            self.assertNotEqual(colors['folder_locked'], colors['folder_unlocked'])
            for state in ('folder_locked', 'folder_unlocked'):
                for background in ('surface', 'window'):
                    self.assertGreaterEqual(contrast_ratio(argb(colors[state]), argb(colors[background])), 4.5)
        self.assertEqual(EINK['folder_locked'], EINK['folder_unlocked'])
        self.assertEqual(EINK['folder'], EINK['folder_unlocked'])

    def test_ios_transparent_button_uses_native_color_property(self):
        import sys
        from types import SimpleNamespace as NS
        from unittest.mock import Mock, patch
        from mobile.ui.appearance.surfaces import paint_surface

        class Impl:
            __module__ = 'toga_iOS.widgets.button'

        # Rubicon exposes UIColor.clearColor as an ObjCInstance, not a method.
        clear = object()
        border = NS(resolvedColorWithTraitCollection=lambda traits: NS(CGColor='border'))
        factory = Mock(return_value=NS(clearColor=clear))
        impl = Impl()
        impl.interface = NS()
        impl.native = NS(layer=NS(), traitCollection=object())
        impl._surface_roles = ('transparent', None, False)
        with patch.dict(sys.modules, {'rubicon.objc': NS(ObjCClass=factory)}), patch.dict(
                'mobile.ui.appearance.surfaces._apple_palette.colors', border=border):
            paint_surface(impl, 0)
        factory.assert_called_once_with('UIColor')
        self.assertIs(impl.native.backgroundColor, clear)
        self.assertIs(impl._default_background_color, clear)
        self.assertEqual(impl.native.layer.borderWidth, 0)

    def test_android_inline_surfaces_have_no_opaque_fill_elevation_or_tint(self):
        import sys
        from types import SimpleNamespace as NS
        from unittest.mock import MagicMock, patch
        from mobile.ui.appearance.surfaces import paint_surface
        from mobile.ui.palette import set_eink_enabled
        class Impl:
            __module__ = 'toga_android.widgets.button'
        impl = Impl()
        impl.interface = NS(on_press=lambda: None)
        impl.native = MagicMock()
        impl.native.getResources().getConfiguration().uiMode = 0x20
        impl.scale_in = lambda n: n
        impl._surface_roles = ('transparent', 'text', False)
        impl._surface_eink_outlined = False
        drawable = MagicMock()
        factory = MagicMock(return_value=drawable)
        modules = {'android': NS(R=NS(attr=NS(state_enabled=1))),
                   'android.content.res': NS(ColorStateList=MagicMock()),
                   'android.graphics.drawable': NS(GradientDrawable=factory, RippleDrawable=MagicMock())}
        try:
            with patch.dict(sys.modules, modules):
                for eink in (False, True, False):
                    set_eink_enabled(eink)
                    paint_surface(impl, 0)
                    self.assertEqual(drawable.setColor.call_args.args, (0,))
                    impl.native.setElevation.assert_called_with(0)
                    impl.native.setStateListAnimator.assert_called_with(None)
                    impl.native.setBackgroundTintList.assert_called_with(None)
                    drawable.setStroke.assert_not_called()
        finally:
            set_eink_enabled(False)

    def test_reader_footer_reserves_floating_tab_bar_without_accumulating_padding(self):
        from types import SimpleNamespace as NS
        from toga.style import Pack
        from mobile.ui.appearance.navigation_clearance import reserve_navigation
        def rect(y, height, width=400):
            return NS(origin=NS(y=y), size=NS(height=height, width=width))
        native = NS(bounds=rect(0, 800), convertRect=lambda *a, **kw: rect(0, 800))
        view = NS(_reading_frame=True, _reading_frame_owner=NS(margin=16),
                  style=Pack(margin=16), _impl=NS(container=NS(
                      native=native, top_inset=0, bottom_inset=0)))
        bar = NS(isHidden=lambda: False, bounds=rect(720, 80),
                 convertRect=lambda *a, **kw: rect(720, 80))
        app = NS(native_host=NS(adapter=NS(navigation=[], controller=NS(tabBar=bar))),
                 routes=NS(body=lambda: NS(children=[view])), main_window=NS(_impl=NS(native=NS(bounds=rect(0, 800), safeAreaInsets=NS(bottom=0)))))
        reserve_navigation(app)
        self.assertEqual(view.style.margin_bottom, 96)
        # A Duo rail must release the previous bottom-bar reservation, and a
        # subsequent rotation back to a bottom bar must restore it once.
        bar.convertRect = lambda *a, **kw: rect(204, 574, 52)
        reserve_navigation(app)
        self.assertEqual(view.style.margin_bottom, 16)
        bar.convertRect = lambda *a, **kw: rect(720, 80)
        reserve_navigation(app)
        self.assertEqual(view.style.margin_bottom, 96)
        reserve_navigation(app)
        self.assertEqual(view.style.margin_bottom, 96)
        # Modern UIKit hides the active tab container while tabBar.isHidden
        # can still be false. That must release the old floating-bar margin.
        app.native_host.adapter.tabs_hidden = lambda: True
        reserve_navigation(app)
        self.assertEqual(view.style.margin_bottom, 16)
        app.native_host.adapter.tabs_hidden = lambda: False
        reserve_navigation(app)
        self.assertEqual(view.style.margin_bottom, 96)
        bar.convertRect = lambda *a, **kw: rect(204, 574, 52)
        app.main_window._impl.native.safeAreaInsets.bottom = 34
        reserve_navigation(app)
        self.assertEqual(view.style.margin_bottom, 50)
        reserve_navigation(app)
        self.assertEqual(view.style.margin_bottom, 50)
        view._impl.container.bottom_inset = 34
        reserve_navigation(app)
        self.assertEqual(view.style.margin_bottom, 16)
        # Reader buttons retain their full hit area above the home strip.
        view.children = [NS(children=[])]
        view._impl.container.bottom_inset = 0
        reserve_navigation(app)
        self.assertEqual(view.style.margin_bottom, 50)  # 16 frame + 34 home.
        view._impl.container.bottom_inset = 34
        reserve_navigation(app)
        self.assertEqual(view.style.margin_bottom, 16)
        # A passive caption may use the home strip; the transport row may not.
        footer = NS(vertical=False, widget=NS(layout=NS(content_height=69)),
                    row=NS(layout=NS(content_height=48)))
        view.children = [NS(_reader_page_footer=footer)]
        view._impl.container.bottom_inset = 0
        reserve_navigation(app)
        self.assertEqual(view.style.margin_bottom, 29)  # 16 frame + 13 home.
        reserve_navigation(app)
        self.assertEqual(view.style.margin_bottom, 29)
        view._impl.container.bottom_inset = 13
        reserve_navigation(app)
        self.assertEqual(view.style.margin_bottom, 16)
        footer.vertical = True
        view._impl.container.bottom_inset = 0
        reserve_navigation(app)
        self.assertEqual(view.style.margin_bottom, 50)
        view._comic_fullscreen = True
        view.style.margin = 0
        reserve_navigation(app)
        self.assertEqual(view.style.margin_bottom, 0)

    def test_chat_releases_modern_hidden_tab_clearance(self):
        from types import SimpleNamespace as NS
        from toga.style import Pack
        from features.lm.mobile.chat_screen import ChatUI
        def rect(y, height, width=400):
            return NS(origin=NS(y=y), size=NS(height=height, width=width))
        native = NS(bounds=rect(0, 800), convertRect=lambda *a, **kw: rect(0, 800))
        view = NS(style=Pack(margin=12), _impl=NS(container=NS(
            native=native, top_inset=0, bottom_inset=0)))
        tab = NS(isHidden=lambda: False, bounds=rect(720, 80),
                 convertRect=lambda *a, **kw: rect(720, 80))
        adapter = NS(navigation=[], controller=NS(tabBar=tab), tabs_hidden=lambda: False)
        app = NS(native_host=NS(adapter=adapter), chat_view=view,
                 main_window=NS(_impl=NS(native=NS(bounds=rect(0, 800), safeAreaInsets=NS(bottom=0)))))
        ChatUI.reserve_chat_navigation(app)
        self.assertEqual(view.style.margin_bottom, 86)
        adapter.tabs_hidden = lambda: True
        ChatUI.reserve_chat_navigation(app)
        self.assertEqual(view.style.margin_bottom, 6)
        app.main_window._impl.native.safeAreaInsets.bottom = 34
        ChatUI.reserve_chat_navigation(app)
        self.assertEqual(view.style.margin_bottom, 40)
        ChatUI.reserve_chat_navigation(app)
        self.assertEqual(view.style.margin_bottom, 40)
        view._impl.container.bottom_inset = 34
        ChatUI.reserve_chat_navigation(app)
        self.assertEqual(view.style.margin_bottom, 6)

    def test_user_picker_selection_closes_field_before_dispatching_change(self):
        from types import SimpleNamespace
        from mobile.ui.appearance.backend_install import commit_apple_selection
        calls = []
        native = SimpleNamespace(text='Old choice',
                                 resignFirstResponder=lambda: calls.append('dismiss'))
        item = SimpleNamespace(title='New choice')
        def changed():
            self.assertEqual(native.text, 'New choice')
            self.assertEqual(calls, ['dismiss'])
            calls.append('change')
        picker = SimpleNamespace(native=native, interface=SimpleNamespace(
            items=[item], _title_for_item=lambda value: value.title, on_change=changed))
        commit_apple_selection(picker, 0)
        self.assertEqual(calls, ['dismiss', 'change'])
        # Selecting the current row again also dismisses the picker.
        calls.clear()
        commit_apple_selection(picker, 0)
        self.assertEqual(calls, ['dismiss', 'change'])

    def test_apple_picker_reloads_native_rows_before_selecting_replaced_items(self):
        from types import SimpleNamespace
        from mobile.ui.appearance.backend_install import select_apple_item
        calls = []
        class Picker:
            count = 1
            def reloadAllComponents(self):
                self.count = 2
                calls.append('reload')
        impl = SimpleNamespace(native_picker=Picker())
        def native_select(impl, index, item):
            self.assertLess(index, impl.native_picker.count)
            calls.append(item)
            return index
        self.assertEqual(select_apple_item(impl, 1, 'LocalCrypt', select=native_select), 1)
        self.assertEqual(calls, ['reload', 'LocalCrypt'])

    def test_text_and_secondary_labels_remain_readable_on_all_surfaces(self):
        for palette in (LIGHT, DARK):
            for surface in ('window', 'surface', 'alternate'):
                for ink in ('text', 'muted'):
                    with self.subTest(palette=palette, surface=surface, ink=ink):
                        self.assertGreaterEqual(contrast_ratio(argb(palette[ink]), argb(palette[surface])), 4.5)

    def test_preview_and_chat_follow_the_same_system_palette(self):
        for html in (markdown_preview('# Notes'), transcript_document(theme_css=css_variables())):
            self.assertIn('@media(prefers-color-scheme:dark)', html)
            for palette in (LIGHT, DARK):
                for role, color in palette.items():
                    self.assertIn(f'--{role}:{color}', html)
        self.assertIn('html,html body{background:var(--window);color:var(--text)}', markdown_preview('# Notes'))

    def test_mobile_dark_layers_are_independent_of_desktop(self):
        from services.appearance_palette import css_variables as shared_css_variables
        roles = ('window', 'surface', 'alternate', 'chat_background')
        for role, mobile, desktop in zip(roles,
                ('#0e1013', '#191c21', '#22262c', '#0b0d10'),
                ('#23262c', '#2d3035', '#34373c', '#000000')):
            self.assertEqual(DARK[role], mobile)
            self.assertIn(f'--{role}:{mobile}', css_variables('dark'))
            self.assertIn(f'--{role}:{desktop}', shared_css_variables('dark'))
        self.assertEqual(DARK['settings_background'], DARK['window'])
        self.assertEqual(DARK['settings_group'], DARK['surface'])

    def test_chat_canvas_tracks_system_light_and_dark_themes(self):
        html = transcript_document(theme_css=css_variables())
        self.assertIn('html { min-height:100%; background:var(--chat_background) }', html)
        self.assertRegex(html, r'body \{[^}]*background:var\(--chat_background\)')
        self.assertIn('@media(prefers-color-scheme:dark)', html)
        self.assertEqual(LIGHT['chat_background'], LIGHT['window'])
        for palette in (LIGHT, DARK):
            self.assertGreaterEqual(contrast_ratio(argb(palette['text']),
                                                   argb(palette['chat_background'])), 4.5)

    def test_explicit_reader_appearance_overrides_device_mode(self):
        content = '<html><head><style>body{margin:24px}</style></head><body>Book</body></html>'
        for mode, palette in (('system', LIGHT), ('light', LIGHT), ('dark', DARK)):
            html = themed_chapter(content, mode)
            self.assertIn('body{margin:24px}', html)
            self.assertIn('<body>Book</body>', html)
            self.assertIn('--surface:' + palette['surface'], html)
            self.assertIn('html,body{background:var(--window);color:var(--text)}', html)
            if mode != 'system':
                self.assertNotIn('@media', html)
        for mode in ('sepia', 'slate'):
            self.assertEqual(themed_chapter(content, mode), content)
