"""Category navigation adapts without rebuilding preferences or losing native Back."""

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
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import asyncio
import unittest
from unittest.mock import Mock, patch
import toga
from mobile.app.application import LogisticsMobile
from mobile.app.preferences import Preferences
from mobile.ui.fold_layout import Division
from mobile.settings.feature_pages.pages import show_feature


def walk(widget):
    yield widget
    content = getattr(widget, 'content', None)
    if content is not None:
        yield from walk(content)
    for child in getattr(widget, 'children', ()):
        yield from walk(child)


class SettingsNavigationTests(unittest.TestCase):
    def test_cold_chat_settings_stays_in_settings_and_back_restores_category(self):
        app, nav = self.app, self.nav
        with patch('features.lm.mobile.chat_screen.ChatClient') as client:
            nav.choose('Features')
            page = show_feature(app, 'lm')
            button = next(widget for widget in walk(page) if getattr(widget, 'text', '').startswith('Server'))
            button.on_press()
            chat = app.chat_controller()
            self.assertEqual(app.native_host.state.destination, 'settings')
            self.assertEqual(app.routes.screens['settings'][-1][0], 'chat-settings')
            self.assertFalse(app.routes.screens['chat'])
            chat.chat_config_back.on_press()
            self.assertEqual(app.routes.screens['settings'][-1][0], 'settings-feature')
            self.assertEqual(nav.selected, 'Features')
            client.assert_not_called()

    def test_chat_settings_save_and_validation_keep_origin_on_phone_and_tablet(self):
        app, nav = self.app, self.nav
        for width in (390, 900):
            with self.subTest(width=width):
                self.width.return_value = width
                app.resize_workspace()
                nav.choose('Features')
                app.show_chat_configuration()
                app.save_chat_configuration()
                self.assertEqual(app.native_host.state.destination, 'settings')
                self.assertEqual(app.routes.screens['settings'][-1][0], 'chat-settings')
                expected = [nav.sidebar, app.chat_config_view] if width >= 640 else [app.chat_config_view]
                self.assertEqual(list(app.body.children), expected)
                app.chat_url.value = 'http://127.0.0.1:1234'
                app.chat_model.value = 'example-model'
                with patch('features.lm.mobile.chat_screen.ChatClient') as client:
                    app.save_chat_configuration()
                    client.assert_not_called()
                self.assertEqual(app.native_host.state.destination, 'settings')
                self.assertFalse(any(route == 'chat-settings' for route, *_ in app.routes.screens['settings']))
                self.assertEqual(nav.selected, 'Features')
                app.chat_model.value = ''

    def test_chat_settings_moves_between_tabs_without_leaving_empty_routes(self):
        app = self.app
        self.nav.choose('Features')
        app.show_chat_configuration()
        config = app.chat_config_view
        app.show_chat()
        app.show_chat_configuration()
        self.assertIs(app.chat_config_view, config)
        self.assertEqual(app.native_host.state.destination, 'chat')
        self.assertFalse(any(route == 'chat-settings' for route, *_ in app.routes.screens['settings']))
        app.routes.back()
        self.assertEqual(app.native_host.state.destination, 'chat')
        self.assertFalse(app.routes.screens['chat'])

    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        LogisticsMobile.storage_root = Path(self.directory.name)
        self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
        self.app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
        self.addCleanup(close_loop, self.app.loop)
        self.addCleanup(self.app.main_window.close)
        width = patch.object(self.app.adaptive, 'content_width', return_value=390)
        self.width = width.start()
        self.addCleanup(width.stop)
        self.app.show_settings()
        self.nav = self.app.settings_navigation

    def test_nested_settings_pages_go_back_one_page_at_a_time(self):
        from mobile.settings import saved_data
        from services import location_data as data
        app, nav = self.app, self.nav
        nav.buttons['Reset'].on_press()
        saved_data.show(app)
        # A first visit opens once its counts are read (or after a short wait).
        async def opened():
            import asyncio
            while 'saved-data' not in [route for route, *_ in app.routes.screens['settings']]:
                await asyncio.sleep(.01)
        app.loop.run_until_complete(opened())
        saved_data.show_location(app, data.Saved(data.LOCAL, data.DEVICE_LABEL, None, 0, 0, 0, 0, 0, 0))
        routes = lambda: [route for route, *_ in app.routes.screens['settings']]
        self.assertEqual(routes(), ['settings-category', 'saved-data', 'saved-data-location'])
        app.routes.back()
        self.assertEqual(routes(), ['settings-category', 'saved-data'])
        app.routes.back()
        self.assertEqual(routes(), ['settings-category'])
        self.assertEqual(list(app.body.children), [nav.options['Reset']])
        app.routes.back()
        self.assertEqual(list(app.body.children), [nav])

    def test_phone_category_list_pushes_options_and_native_back_returns_to_list(self):
        app, nav = self.app, self.nav
        self.assertEqual(list(nav.panes.children), [nav.sidebar])
        self.assertFalse(app.routes.screens['settings'])
        nav.buttons['Appearance'].on_press()
        self.assertEqual(app.routes.screens['settings'][-1][0], 'settings-category')
        self.assertEqual(list(app.body.children), [nav.options['Appearance']])
        self.assertIs(app.settings_status.parent, nav.sections['Appearance'])
        app.text_font_size_choice.value = '24'
        self.assertEqual(Preferences(app.private_root).values['text_font_size'], '24')
        app.routes.back()
        self.assertEqual(list(app.body.children), [nav])
        nav.buttons['Workspaces'].on_press()
        self.assertEqual(list(app.body.children), [nav.options['Workspaces']])
        self.assertIs(app.show_legacy_choice.parent.parent.parent, nav.sections['Workspaces'])
        self.assertEqual(app.text_font_size_choice.value, '24')

    def test_apple_settings_return_reserves_no_bar_during_pop_and_restores_on_cancel(self):
        app, routes = self.app, self.app.routes
        self.nav.choose('App')
        root, category = object(), object()
        navigation = Mock(topViewController=category)
        navigation.isNavigationBarHidden.return_value = False
        adapter = SimpleNamespace(navigation=[navigation],
            containers=[(None, root) for _ in app.native_host.destinations],
            navigation_for=lambda destination: navigation, content_controller=Mock(),
            destination_for_navigation=lambda current: 'settings', route_depth=lambda current: 1)

        with patch.object(app.native_host, 'adapter', adapter):
            routes.prepare_settings_return(navigation, category, True)
            routes.prepare_settings_return(navigation, root, False)
            navigation.setNavigationBarHidden.assert_not_called()

            routes.prepare_settings_return(navigation, root, True)
            navigation.setNavigationBarHidden.assert_called_once_with(True, animated=True)
            app.adaptive.sync_destination_bar('settings')
            adapter.content_controller.assert_not_called()

            navigation.setNavigationBarHidden.reset_mock()
            navigation.isNavigationBarHidden.return_value = True
            routes.native_popped(navigation)
            navigation.setNavigationBarHidden.assert_called_once_with(False, animated=False)
            self.assertIsNone(routes.settings_return_navigation)
            self.assertEqual(routes.screens['settings'][-1][0], 'settings-category')

    def test_settings_back_paints_every_transition_layer_in_the_window_colour(self):
        app, routes = self.app, self.app.routes
        self.nav.choose('App')
        color = object()

        def native():
            return SimpleNamespace(backgroundColor=None)
        navigation = SimpleNamespace(view=native(), transitionCoordinator=SimpleNamespace(containerView=native()))
        controller = SimpleNamespace(view=native(), transitionCoordinator=None)
        containers = [(SimpleNamespace(native=native()), None) for _ in app.native_host.destinations]
        adapter = SimpleNamespace(outer_navigation=SimpleNamespace(view=native()),
                                  controller=SimpleNamespace(view=native()), containers=containers,
                                  destination_for_navigation=lambda current: 'settings')
        root = SimpleNamespace(_impl=SimpleNamespace(native=native()))
        panel = SimpleNamespace(_impl=SimpleNamespace(native=native()))
        pane = SimpleNamespace(native=native())
        with patch.object(app.native_host, 'adapter', adapter), \
                patch.dict(routes.roots, {'settings': root}), \
                patch.dict(routes.screens, {'settings': [('settings-category', panel, pane)]}), \
                patch.object(routes, '_uikit', return_value=True), \
                patch('mobile.ui.appearance.surfaces.apple_color', return_value=color), \
                patch('commonUtils.ui.native.keyboard.native_value', side_effect=lambda value, *a: value):
            routes.paint_transition(navigation, controller, False)
            self.assertIsNone(controller.view.backgroundColor, 'Only animated changes are painted')
            routes.paint_transition(navigation, controller, True)
        settings = containers[app.native_host.destinations.index('settings')][0]
        for layer in (adapter.outer_navigation.view, adapter.controller.view, navigation.view, settings.native,
                      controller.view, navigation.transitionCoordinator.containerView):
            self.assertIs(layer.backgroundColor, color)
        for layer in (root._impl.native, panel._impl.native, pane.native):
            self.assertIs(layer.backgroundColor, color)

    def test_back_lets_the_revealed_page_refresh_itself(self):
        import toga
        routes = self.app.routes
        revealed = []
        first = toga.Box()
        first._on_revealed = lambda: revealed.append('first')
        self.app.show_view(first, destination='settings', route='reveal-first', title='First')
        self.app.show_view(toga.Box(), destination='settings', route='reveal-second', title='Second')
        self.app.show_view(first, destination='settings', route='reveal-first', title='First')
        self.app.loop.run_until_complete(asyncio.sleep(0))
        self.assertEqual(revealed, ['first'])
        self.app.show_view(first, destination='settings', route='reveal-first', title='First')
        self.app.loop.run_until_complete(asyncio.sleep(0))
        self.assertEqual(revealed, ['first'], 'Showing the top page again is not a return')
        self.assertTrue(routes.screens['settings'])

    def test_matching_route_title_removes_the_heading_row_until_it_is_needed(self):
        from mobile.settings.titles import sync_route_title

        app, nav = self.app, self.nav
        nav.choose('Appearance')
        section = nav.sections['Appearance']
        heading, controls = section.children[:2]
        nested = toga.Box(children=[toga.Label('Different information')])
        with patch('mobile.settings.titles.bar_shows_title', return_value=True) as shown:
            sync_route_title(nav.options['Appearance'], None, None)
            self.assertIsNone(heading.parent)
            self.assertIs(section.children[0], controls)
            shown.assert_called_once_with(None, None, 'Appearance')
            sync_route_title(nested, None, None)
            self.assertEqual(nested.children[0].text, 'Different information')
        with patch('mobile.settings.titles.bar_shows_title', return_value=False):
            sync_route_title(nav.options['Appearance'], None, None)
            self.assertIs(section.children[0], heading)
        with patch('mobile.settings.titles.bar_shows_title', return_value=True):
            sync_route_title(nav.options['Appearance'], None, None)
        self.width.return_value = 900
        app.resize_workspace()
        self.assertIs(nav.options['Appearance'].parent, nav.detail)
        self.assertIs(section.children[0], heading)

    def test_default_wide_category_does_not_push_a_compact_route_on_rotation(self):
        app, nav = self.app, self.nav
        for width in (900, 390, 900, 390, 900, 390):
            self.width.return_value = width
            app.resize_workspace()
            self.assertFalse(app.routes.screens['settings'])
            self.assertIs(app.body.children[0], nav)
            if nav.wide:
                self.assertEqual(list(nav.detail.children), [nav.options['App']])
            else:
                self.assertIsNone(nav.detail.parent)
        self.assertFalse(nav.detail_requested)
        self.assertEqual(set(nav.sections.built), {'App'})
        self.assertEqual(set(nav.options.built), {'App'})

    def test_reselecting_settings_resets_category_and_stays_at_list_after_rotation(self):
        app, nav = self.app, self.nav
        for width in (390, 900):
            with self.subTest(width=width):
                self.width.return_value = width
                nav.reflow()
                nav.choose('Appearance')
                app.native_host._selected(app.native_host.root)
                self.assertFalse(app.routes.screens['settings'])
                self.assertFalse(nav.detail_requested)
                if nav.wide:
                    self.assertEqual(list(nav.detail.children), [nav.options['App']])
                self.width.return_value = 390
                nav.reflow()
                self.assertFalse(app.routes.screens['settings'])
                self.assertIs(app.body.children[0], nav)

    def test_category_selected_wide_survives_rotation_while_another_tab_is_visible(self):
        app, nav = self.app, self.nav
        self.width.return_value = 900
        app.resize_workspace()
        nav.choose('Appearance')
        app.show_home()
        self.width.return_value = 390
        nav.reflow()
        app.native_host.activate('settings')
        nav.reflow()
        self.assertEqual(app.routes.screens['settings'][-1][0], 'settings-category')
        self.assertIs(app.body.children[0], nav.options['Appearance'])
        app.routes.back()
        self.assertFalse(nav.detail_requested)

    def test_tablet_switches_categories_in_place_with_one_selected_row(self):
        app, nav = self.app, self.nav
        self.width.return_value = 900
        app.resize_workspace()
        self.assertTrue(nav.wide)
        self.assertEqual(list(nav.panes.children), [nav.sidebar, nav.detail])
        self.assertEqual(list(nav.detail.children), [nav.options['App']])
        self.assertEqual(set(nav.sections.built), {'App'})
        self.assertEqual(set(nav.options.built), {'App'})
        self.assertEqual(nav.buttons['App'].style.font_weight, 'bold')
        nav.buttons['Read aloud'].on_press()
        self.assertFalse(app.routes.screens['settings'])
        self.assertEqual(list(nav.detail.children), [nav.options['Read aloud']])
        self.assertEqual(nav.buttons['Read aloud'].style.font_weight, 'bold')
        self.assertEqual(nav.buttons['App'].style.font_weight, 'normal')
        self.assertIs(app.settings_status.parent, nav.sections['Read aloud'])

    def test_rotation_preserves_selected_options_and_control_values(self):
        app, nav = self.app, self.nav
        nav.choose('Appearance')
        app.text_font_size_choice.value = '25'
        font = app.text_font_size_choice
        self.width.return_value = 900
        app.resize_workspace()
        self.assertFalse(app.routes.screens['settings'])
        self.assertEqual(list(app.body.children), [nav])
        self.assertEqual(list(nav.detail.children), [nav.options['Appearance']])
        self.width.return_value = 390
        app.resize_workspace()
        self.assertEqual(app.routes.screens['settings'][-1][0], 'settings-category')
        self.assertEqual(list(app.body.children), [nav.options['Appearance']])
        app.routes.back()
        self.assertEqual(list(app.body.children), [nav])
        nav.choose('Appearance')
        self.assertIs(app.text_font_size_choice, font)
        self.assertEqual(font.value, '25')

    def test_resizing_nested_page_preserves_it_then_back_restores_wide_category(self):
        app, nav = self.app, self.nav
        nav.choose('Workspaces')
        nested = toga.Box()
        app.show_view(nested, destination='settings', route='settings-nested', title='Saved books')
        self.width.return_value = 900
        app.resize_workspace()
        self.assertEqual(list(app.body.children), [nav.sidebar, nested])
        self.assertEqual(len(app.routes.screens['settings']), 2)
        self.width.return_value = 390
        app.resize_workspace()
        self.assertEqual(list(app.body.children), [nested])
        self.width.return_value = 900
        app.resize_workspace()
        self.assertEqual(list(app.body.children), [nav.sidebar, nested])
        app.routes.back()
        self.assertFalse(app.routes.screens['settings'])
        self.assertEqual(list(app.body.children), [nav])
        self.assertEqual(list(nav.detail.children), [nav.options['Workspaces']])

    def test_wide_back_gives_the_revealed_page_its_sidebar_before_the_slide(self):
        app, nav = self.app, self.nav
        self.width.return_value = 900
        nav.reflow()
        nav.choose('Workspaces')
        nested = toga.Box()
        app.show_view(nested, destination='settings', route='settings-nested', title='Saved books')
        panel = app.routes.screens['settings'][-1][1]
        self.assertIs(nav.sidebar.parent, panel)
        root = object()
        adapter = SimpleNamespace(containers=[(None, root) for _ in app.native_host.destinations],
                                  destination_for_navigation=lambda current: 'settings')
        navigation = SimpleNamespace(topViewController=None)
        with patch.object(app.native_host, 'adapter', adapter), patch.object(app.routes, '_uikit', return_value=True):
            app.routes.prepare_settings_sidebar(navigation, root, False)
            self.assertIs(nav.sidebar.parent, panel, 'Only animated Back moves it')
            app.routes.prepare_settings_sidebar(navigation, root, True)
            self.assertIs(nav.sidebar.parent, nav.panes, 'The revealed page has its sidebar during the slide')
            holder = panel.children[0]
            self.assertIsNot(holder, nav.sidebar)
            self.assertEqual(holder.style.width, int(holder.style.width), 'The outgoing page keeps its layout')
            self.assertIn(nested, panel.children)
            # A cancelled Back: the sidebar returns to the page still on top.
            self.assertTrue(app.routes.finish_settings_sidebar())
            self.assertNotIn(holder, panel.children)
            nav.reflow()
            self.assertIs(nav.sidebar.parent, panel)
            # The still sidebar sits above both sliding pages, not in the outgoing one,
            # so only the right-hand detail animates.
            snapshot = Mock()
            native = SimpleNamespace(snapshotViewAfterScreenUpdates=lambda after: snapshot,
                                     convertRect=lambda rect, toView: ('frame-in', toView),
                                     bounds='bounds', frame=SimpleNamespace(size=SimpleNamespace(width=280, height=600)))
            outgoing = SimpleNamespace(view=Mock())
            navigation = SimpleNamespace(topViewController=outgoing, view=Mock())
            with patch.object(nav.sidebar._impl, 'native', native, create=True):
                app.routes.prepare_settings_sidebar(navigation, root, True)
            navigation.view.addSubview.assert_called_once_with(snapshot)
            outgoing.view.addSubview.assert_not_called()
            self.assertEqual(snapshot.frame, ('frame-in', navigation.view))
            self.assertTrue(app.routes.finish_settings_sidebar())
            snapshot.removeFromSuperview.assert_called_once_with()

    def test_duo_sidebar_keeps_its_overview_top_during_push_and_back(self):
        app, nav = self.app, self.nav
        self.width.return_value = 669
        nav.reflow()
        size = SimpleNamespace(width=669, height=951)
        bounds = SimpleNamespace(size=size)
        window = SimpleNamespace(bounds=bounds)

        def native_at(top):
            return SimpleNamespace(window=window, bounds=bounds,
                convertRect=lambda rect, toView: SimpleNamespace(origin=SimpleNamespace(y=top)))

        with patch('mobile.settings.navigation.is_iphone_duo', return_value=True):
            with patch.object(nav.sidebar._impl, 'native', native_at(90), create=True):
                nav.remember_sidebar_top()
            app.show_view(toga.Box(), destination='settings', route='settings-nested', title='Feature')
            panel = app.routes.screens['settings'][-1][1]
            with patch.object(panel._impl, 'native', native_at(82), create=True):
                self.assertTrue(nav.fit_sidebar_top(panel))
                self.assertEqual(nav.sidebar.style.margin_top, 8)
                self.assertFalse(nav.fit_sidebar_top(panel))
                size.width, size.height = size.height, size.width
                self.assertTrue(nav.fit_sidebar_top(panel))
                self.assertEqual(nav.sidebar.style.margin_top, 0)
                size.width, size.height = size.height, size.width
                self.assertTrue(nav.fit_sidebar_top(panel))
                self.assertTrue(nav.prepare_return(nav.panes))
                self.assertEqual(nav.sidebar.style.margin_top, 0)
                nav.finish_return()  # An interrupted Back reveals the nested page again.
                nav.reflow()
                self.assertIs(nav.sidebar.parent, panel)
                self.assertEqual(nav.sidebar.style.margin_top, 8)

    def test_wide_back_lays_out_the_revealed_nested_page_at_its_final_width(self):
        from commonUtils.ui.native import multi_pane
        app, nav = self.app, self.nav
        self.width.return_value = 900
        nav.reflow()
        nav.choose('Workspaces')
        first = toga.Box(children=[toga.Label('Saved books')])
        app.show_view(first, destination='settings', route='settings-nested', title='Saved books')
        first_panel = app.routes.screens['settings'][-1][1]
        second = toga.Box()
        app.show_view(second, destination='settings', route='settings-nested-book', title='Book')
        self.assertIs(nav.sidebar.parent, app.routes.screens['settings'][-1][1])
        root = object()
        controller = object()
        pane = SimpleNamespace(controller=controller)
        screens = app.routes.screens['settings']
        screens[-2] = (screens[-2][0], first_panel, pane)
        adapter = SimpleNamespace(containers=[(None, root) for _ in app.native_host.destinations],
                                  destination_for_navigation=lambda current: 'settings')
        first_panel._settings_route_layout = None
        laid_out = []
        real = multi_pane.layout_now
        def record(panel):
            laid_out.append((panel, nav.sidebar.parent is panel, panel.style.direction,
                             first_panel._settings_route_layout))
            real(panel)
        with patch.object(app.native_host, 'adapter', adapter), patch.object(app.routes, '_uikit', return_value=True), \
                patch.object(multi_pane, 'layout_now', side_effect=record):
            app.routes.prepare_settings_sidebar(SimpleNamespace(topViewController=None), controller, True)
        self.assertEqual(laid_out, [(first_panel, True, nav.panes.style.direction,
                                     (id(first_panel.children[-1]), nav.detail_width))],
                         'the revealed page is beside the sidebar and fitted before the slide starts')
        # UIKit lays the window out during the slide while the routes still
        # list the outgoing page on top: the sidebar must stay where it is going.
        nav.reflow()
        self.assertIs(nav.sidebar.parent, first_panel)
        self.assertTrue(app.routes.finish_settings_sidebar())

    def test_each_settings_push_is_settled_before_returning(self):
        app, nav = self.app, self.nav
        self.width.return_value = 900
        nav.reflow()
        nav.choose('Workspaces')
        with patch.object(app.routes, 'settle_settings_push') as settle:
            app.show_view(toga.Box(), destination='settings', route='settings-nested', title='Saved books')
            app.show_view(toga.Box(), destination='settings', route='settings-nested-book', title='Book')
            self.assertEqual(settle.call_count, 2, 'every pushed page is settled')
            app.show_settings()
            app.show_view(toga.Box(), destination='home', root=True)
            self.assertEqual(settle.call_count, 2, 'root pages and other tabs are not')

    def test_wide_push_shows_the_bar_and_lays_out_the_page_before_uikit_draws_it(self):
        app, nav = self.app, self.nav
        self.width.return_value = 900
        nav.reflow()
        nav.choose('Reset')
        events = []
        navigation = SimpleNamespace(view=SimpleNamespace(layoutIfNeeded=lambda: events.append('navigation layout')))
        adapter = SimpleNamespace(navigation_for=lambda destination: navigation,
                                  layout_content=lambda pane: events.append(('content', pane)))
        pane = SimpleNamespace(controller=object())
        page = toga.Box(children=[toga.Label('Cache & history')])
        with patch.object(app.routes, 'settle_settings_push'):
            app.show_view(page, destination='settings', route='saved-data', title='Cache & history')
        route, panel, _ = app.routes.screens['settings'][-1]
        app.routes.screens['settings'][-1] = (route, panel, pane)
        self.assertIs(nav.sidebar.parent, panel, 'the push already mounted the sidebar beside the page')
        with patch.object(app.native_host, 'adapter', adapter), patch.object(app.routes, '_uikit', return_value=True), \
                patch.object(app.adaptive, 'render', side_effect=lambda *args: events.append(('render', args))), \
                patch.object(app.adaptive, 'sync_destination_bar',
                             side_effect=lambda *args: events.append(('bar', args))), \
                patch('mobile.app.routes.layout_now', side_effect=lambda widget: events.append(('page', widget))):
            app.routes.settle_settings_push()
        self.assertEqual(events, [('render', ('settings',)), ('bar', ('settings',)), 'navigation layout',
                                  ('content', pane), ('page', panel)],
                         'the bar shows at once, then the pane and its scroll content take their final frames')
        events.clear()
        with patch.object(app.routes, '_uikit', return_value=False):
            app.routes.settle_settings_push()
        self.assertEqual(events, [])

    def test_wide_child_can_switch_categories_with_one_sidebar(self):
        app, nav = self.app, self.nav
        self.width.return_value = 900
        nav.reflow()
        nav.choose('Reset')
        app.show_app_reset()
        self.assertIs(app.body.children[0], nav.sidebar)
        self.assertFalse(app.reset_button.enabled)
        app.reset_phrase.value = 'ERASE'
        self.assertTrue(app.reset_button.enabled)
        nav.buttons['Appearance'].on_press()
        self.assertEqual(list(app.body.children), [nav])
        self.assertEqual(list(nav.panes.children), [nav.sidebar, nav.detail])
        self.assertIs(nav.detail.children[0], nav.options['Appearance'])
        self.assertFalse(app.routes.screens['settings'])

    def test_duo_landscape_seam_splits_the_panes_and_unfolded_width_keeps_them(self):
        nav = self.nav
        self.width.return_value = 600
        with patch('mobile.ui.fold_layout.division', return_value=Division(276, 0, 0, 700)):
            nav.reflow()
            self.assertTrue(nav.wide)
            self.assertAlmostEqual(nav.sidebar.style.width, (nav.layout.content_width or 600) * .46)
        self.width.return_value = 780
        nav.reflow()
        self.assertTrue(nav.wide)
        self.assertEqual(list(nav.panes.children), [nav.sidebar, nav.detail])

    def test_android_and_ios_have_appearance_categories(self):
        for backend in ('toga_android.app', 'toga_iOS.app'):
            # Native toolbar mounting has separate platform fixtures; this checks categories.
            with self.subTest(backend=backend), patch.object(type(self.app._impl), '__module__', backend), \
                    patch('mobile.platform.android.reader_chrome.sync'), \
                    patch('mobile.system.external_display.sync'):
                self.app.show_settings(rebuild=True)
                nav = self.app.settings_navigation
                self.assertIn('Appearance', nav.sections)
                self.assertIn('Workspaces', nav.sections)
                self.assertIn('About', nav.sections)
                for width in (900, 390):
                    self.width.return_value = width
                    nav.reflow()
                    nav.choose('Workspaces')
                    self.assertEqual(nav.wide, width >= 640)
                    self.assertIs(self.app.show_legacy_choice.parent.parent.parent, nav.sections['Workspaces'])

    def test_narrow_crease_pane_wraps_all_categories_and_widening_restores_text(self):
        app, nav = self.app, self.nav
        self.width.return_value = 600
        with patch('mobile.ui.fold_layout.division', return_value=Division(330, 0, 0, 700)):
            nav.reflow()
            self.assertEqual(nav.sidebar.style.width, 330)
            self.assertEqual(list(nav.detail.children), [nav.options['App']])
            section = nav.sections['App']
            label, field = section.restart_choice.parent.parent.children
            choice, _reset = field.children
            self.assertEqual(label.text, 'On restart')
            note = section.restart_note
            self.assertGreater(len(note.text.splitlines()), 1)
            self.assertEqual(note.text.replace('\n', ' '), note._settings_source_text)
            self.assertIs(choice, section.restart_choice)
            nav.choose('Workspaces')
            button = next(widget for widget in walk(nav.sections['Workspaces'])
                          if getattr(widget, 'text', '').startswith('Migrate'))
            self.assertIn('\n', button.text)
            self.assertGreater(button.style.height, 48)
            nav.choose('Features')
            page = show_feature(app, 'reading')
            hint = next(child for child in walk(page)
                        if isinstance(child, toga.Label) and child.text.startswith('While holding'))
            original = hint._settings_source_text
            self.assertGreater(len(hint.text.splitlines()), len(original.splitlines()))
        self.width.return_value = 1400
        nav.reflow()
        self.assertEqual(hint.text, original)
        self.assertEqual(nav.selected, 'Features')
        app.routes.back()
        # Hidden categories fit their new pane width when revisited.
        nav.choose('Workspaces')
        self.assertEqual(button.text, 'Migrate protected reader history…')
        self.assertEqual(button.style.height, 52)

    def test_changed_status_is_rewrapped_from_the_new_message(self):
        self.width.return_value = 600
        with patch('mobile.ui.fold_layout.division', return_value=Division(330, 0, 0, 700)):
            self.nav.reflow()
            self.nav.choose('App')
        self.app.settings_status.text = 'Preferences saved on this device.'
        self.assertIn('\n', self.app.settings_status.text)
        self.assertEqual(self.app.settings_status.text.replace('\n', ' '),
                         'Preferences saved on this device.')
        self.assertEqual(self.app.settings_status._settings_source_text,
                         'Preferences saved on this device.')
