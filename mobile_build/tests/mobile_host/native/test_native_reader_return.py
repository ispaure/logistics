"""UIKit pop callbacks return to the retained origin within the selected tab."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import toga

from commonUtils.ui.native.navigation import NativeNavigationHost
from mobile.app.navigation import DESTINATION_ITEMS
from mobile.app.routes import MobileRoutes


class Navigation:
    def __init__(self):
        self.viewControllers = [object()]

    def popToViewController(self, controller, *, animated):
        self.viewControllers = self.viewControllers[:self.viewControllers.index(controller) + 1]


class NativeReaderReturnTests(unittest.TestCase):
    def test_native_reflow_and_pop_are_inert_after_uninstall(self):
        self.routes.show(toga.Label('Reader'), route='reader:fixture')
        self.pop()
        reflow = self.app.loop.call_soon.call_args.args[0]
        self.routes.uninstall()
        self.host.adapter = None
        reflow()
        self.app.adaptive.render.assert_not_called()
        self.routes.native_popped(self.navigation[0])

    def test_native_pop_from_library_file_form_restores_origin_and_clears_form_context(self):
        library_view = toga.Box(children=[toga.Label('Open document')])
        self.routes.show(library_view, route='notes-library:fixture')
        form = toga.Box(children=[toga.Label('Rename file')])
        library = SimpleNamespace(view=library_view, file_action_view=form, file_action_side='files',
                                  valid=Mock(return_value=True), sidebar=SimpleNamespace(show=Mock()))
        def clear():
            library.file_action_view = None
            library.file_action_side = None
        library.clear_file_action = Mock(side_effect=clear)
        self.app.notes_library_browser = library
        self.routes.show(form, route='notes-manage')
        self.pop()
        self.assertIs(self.routes.body().children[0], library_view)
        self.assertIsNone(library.file_action_view)
        library.clear_file_action.assert_called_once()
        library.sidebar.show.assert_called_once_with('files')

    def test_native_pop_past_library_does_not_reopen_its_drawer(self):
        library_view = toga.Box(children=[toga.Label('Open document')])
        self.routes.show(library_view, route='notes-library:fixture')
        form = toga.Box(children=[toga.Label('Copy file')])
        library = SimpleNamespace(view=library_view, file_action_view=form, file_action_side='files',
                                  valid=Mock(return_value=True), sidebar=SimpleNamespace(show=Mock()))
        def clear():
            library.file_action_view = None
            library.file_action_side = None
        library.clear_file_action = Mock(side_effect=clear)
        self.app.notes_library_browser = library
        self.routes.show(form, route='notes-copy')
        nav = self.navigation[self.host.destinations.index('files')]
        nav.viewControllers[:] = nav.viewControllers[:1]
        self.routes.native_popped(nav)
        self.assertIs(self.routes.body().children[0], self.browser)
        self.assertIsNone(library.file_action_view)
        library.sidebar.show.assert_not_called()

    def setUp(self):
        self.host = NativeNavigationHost(DESTINATION_ITEMS)
        self.app = SimpleNamespace(select_destination=Mock(return_value=True),
            loop=Mock(), adaptive=SimpleNamespace(render=Mock()), visible_reader=Mock(return_value=None),
            reader_tool_back=Mock(return_value=None))
        self.guard = Mock(return_value=True)
        self.routes = MobileRoutes(self.app, self.host, guard=self.guard, changed=Mock())
        self.navigation = [Navigation() for _ in self.host.destinations]

        def push(destination, panel, title):
            controller = SimpleNamespace(title=title)
            self.navigation[self.host.destinations.index(destination)].viewControllers.append(controller)
            return SimpleNamespace(controller=controller)

        self.host.adapter = SimpleNamespace(navigation=self.navigation, push=push,
            navigation_for=lambda destination: self.navigation[self.host.destinations.index(destination)],
            destination_for_navigation=lambda nav: self.host.destinations[self.navigation.index(nav)],
            route_depth=lambda nav: len(nav.viewControllers) - 1,
            containers=[(None, nav.viewControllers[0]) for nav in self.navigation], release_pane=Mock())
        self.browser = toga.Label('Retained browser with its scroll and query')
        self.routes.show(self.browser, destination='files', root=True)

    def pop(self):
        nav = self.navigation[self.host.destinations.index(self.host.state.destination)]
        nav.viewControllers.pop()
        self.routes.native_popped(nav)

    def test_native_document_mode_switch_reuses_controller_and_one_back_returns_to_origin(self):
        self.routes.show(toga.Label('Editor'), route='editor', title='Note.md')
        controller = self.routes.screens['files'][-1][2].controller
        preview = toga.Label('Preview')
        self.routes.show(preview, route='preview', title='Note.md')
        self.assertEqual(len(self.routes.screens['files']), 1)
        self.assertIs(self.routes.screens['files'][-1][2].controller, controller)
        self.assertIs(self.routes.body().children[0], preview)
        self.pop()
        self.assertIs(self.routes.body().children[0], self.browser)

    def test_native_tools_back_keeps_reader_then_returns_to_browser(self):
        reader = toga.Label('Reader')
        self.routes.show(reader, route='reader:fixture')
        self.routes.show(toga.Label('Tools'), route='reader-tools:fixture')
        self.pop()
        self.assertEqual(self.host.state.destination, 'files')
        self.assertIs(self.routes.body().children[0], reader)
        self.pop()
        self.assertEqual(self.host.state.destination, 'files')
        self.assertIs(self.routes.body().children[0], self.browser)
        self.assertFalse(self.routes.origins)

    def test_explicit_back_obeys_guard_and_returns_to_origin(self):
        self.routes.show(toga.Label('Reader'), route='reader:fixture')
        self.guard.return_value = False
        self.assertTrue(self.routes.back())
        self.assertEqual(self.host.state.destination, 'files')
        self.guard.return_value = True
        self.assertTrue(self.routes.back())
        self.assertEqual(self.host.state.destination, 'files')
        self.assertIs(self.routes.body().children[0], self.browser)

    def test_reader_opened_in_documents_returns_to_documents_root(self):
        self.host.activate('documents')
        self.routes.show(toga.Label('Reader'), route='reader:fixture')
        self.pop()
        self.assertEqual(self.host.state.destination, 'documents')
        self.assertFalse(self.routes.origins)

    def test_native_back_from_close_prompt_cancels_the_pending_reader_exit(self):
        self.app.keep_reader_editing = Mock()
        self.routes.show(toga.Label('Reader'), route='reader:fixture')
        self.routes.show(toga.Label('Close prompt'), route='close:fixture')
        self.pop()
        self.app.keep_reader_editing.assert_called_once_with('fixture')
        self.assertEqual(self.routes.screens['files'][-1][0], 'reader:fixture')

    def test_native_swipe_pop_restores_same_origin_panel_in_each_tab(self):
        for destination in ('home', 'files', 'documents'):
            with self.subTest(destination=destination):
                source = toga.TextInput(value='Retained search')
                self.routes.show(source, destination=destination, root=True)
                panel = self.routes.body()
                self.routes.show(toga.Label('Document'), route='reader:any-kind')
                self.assertEqual(self.host.state.destination, destination)
                self.pop()
                self.assertEqual(self.host.state.destination, destination)
                self.assertIs(self.routes.body(), panel)
                self.assertEqual(source.value, 'Retained search')
                self.assertFalse(self.routes.origins)
