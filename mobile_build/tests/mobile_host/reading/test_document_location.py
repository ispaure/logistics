"""Storage subtitles replace body rows without returning after fullscreen."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch
import toga
from mobile.documents.document_title_bar import install_document_location, mount_apple_title, storage_identity
from mobile.reading.reader_controls import ReadingFrame


class DocumentLocationTests(unittest.TestCase):
    def test_storage_uses_the_reader_provider_behind_the_download_catalog(self):
        catalog = NS(offline=True)
        for provider, expected in (
                (NS(), ('On-device', False, False)),
                (NS(private=True), ('On-device · Unlocked · Encrypted Copy · 🕵️ Session-Only', False, True)),
                (NS(remote_storage=True, encrypted=True), ('Cloud · Unlocked · (Read-Only)', True, True))):
            with self.subTest(provider=provider):
                reader = NS(source=NS(provider=provider))
                self.assertEqual(storage_identity(catalog, reader), expected)

    def test_notebook_title_follows_duo_posture_and_native_bar(self):
        from mobile.documents.document_title_bar import side_title_reader
        view = toga.Box()
        view._canvas_document_title = True
        with patch('mobile.documents.document_title_bar.storage_identity', return_value=('On-device', False, False)):
            install_document_location(view)
        row = view._document_location_row
        size = NS(width=951, height=669)
        controller = NS(view=NS(bounds=NS(size=size)), navigationItem=NS(titleView=None))
        placeholder = object()
        with patch('mobile.documents.document_title_bar.empty_bar_title', return_value=placeholder), \
                patch('mobile.ui.fold_layout.is_iphone_duo') as duo, \
                patch('mobile.platform.ios.toolbar.vertical_edge') as edge, \
                patch('mobile.files.folder_title.storage_title', return_value=object()) as native_title:
            for is_duo, width, height, rail, layout in (
                    (True, 951, 669, 2, 'inline'),
                    (True, 669, 951, 0, 'native'),
                    (True, 466, 678, 2, 'stacked'),
                    (True, 669, 951, 2, 'native'),
                    (False, 1024, 768, 0, 'native'),
                    (False, 390, 844, 0, 'native'),
                    (True, 951, 669, 1, 'inline')):
                duo.return_value, edge.return_value = is_duo, rail
                size.width, size.height = width, height
                mount_apple_title(view, controller, 'Sketch.rmdoc')
                self.assertEqual(view._notebook_title_layout, layout)
                expected = native_title.return_value if layout == 'native' else placeholder
                self.assertIs(controller.navigationItem.titleView, expected)
                self.assertIsNone(row.parent)
                self.assertIs(side_title_reader(view), view)
            native_title.assert_called()
            self.assertEqual(native_title.call_args.args[:2], ('Sketch.rmdoc', 'On-device'))

    def test_a_title_taken_from_the_native_bar_is_a_fresh_copy(self):
        # UIKit removes the view its bar held on its next layout, even after
        # the view has moved, so the reader's own header must not reuse it.
        from mobile.documents.document_title_bar import release_bar_title
        held, fresh = object(), object()
        view = NS(_document_title_view=held,
                  _document_title_build=('Book', 'On-device', (), 240, False, False, 17))
        item = NS(titleView=held)
        with patch('mobile.files.folder_title.storage_title', return_value=fresh) as build:
            release_bar_title(view, item)
        self.assertIsNone(item.titleView)
        self.assertIs(view._document_title_view, fresh)
        build.assert_called_once_with('Book', 'On-device', (), 240, leading=False, bold=False, title_size=17)
        item.titleView = placeholder = object()
        with patch('mobile.files.folder_title.storage_title') as build:
            release_bar_title(view, item)
        self.assertIsNone(item.titleView)
        self.assertIs(view._document_title_view, fresh)
        build.assert_not_called()
        self.assertIsNot(placeholder, fresh)

    def test_android_hold_resolves_current_path_each_time(self):
        from mobile.documents.document_title_bar import bind_android_hold
        view = Mock()
        label = Mock()
        modules = {'android.view': NS(View=NS(OnLongClickListener=object)),
                   'java': NS(dynamic_proxy=lambda interface: interface)}
        with patch.dict('sys.modules', modules), patch('mobile.documents.document_title_bar.prompt_message', new=Mock()) as prompt:
            bind_android_hold(view, label)
            listener = label.setOnLongClickListener.call_args.args[0]
            for path in ('Vault/First note.md', 'Vault/Nested/Second note.md'):
                view._document_path.return_value = path
                self.assertTrue(listener.onLongClick(label))
                prompt.assert_called_with(view.window, 'Document location', path)
                view.app.loop.create_task.assert_called_with(prompt.return_value)
            view._document_path.return_value = None
            listener.onLongClick(label)
            self.assertEqual(prompt.call_count, 2)

    def test_apple_hold_shows_location_once_in_the_reader_window(self):
        from mobile.documents.document_title_bar import bind_apple_hold
        class Target:
            @classmethod
            def alloc(cls):
                return cls()

            def init(self):
                return self

        gesture = Mock()
        objc = NS(ObjCClass=lambda name: Target if name == 'NSObject' else gesture,
                  SEL=lambda selector: selector, objc_method=lambda method: method)
        view, native = Mock(), Mock()
        with patch.dict('sys.modules', {'rubicon.objc': objc}), \
                patch('mobile.documents.document_title_bar._apple_hold_target', None), \
                patch('mobile.documents.document_title_bar.prompt_message', new=Mock()) as prompt:
            bind_apple_hold(view, native)
            native.addGestureRecognizer.assert_called_once()
            view._document_path.return_value = 'Vault/Projects/Report.md'
            for state in (1, 2, 3):
                view._title_hold_target.hold_(NS(state=state))
            prompt.assert_called_once_with(view.window, 'Document location', 'Vault/Projects/Report.md')
            view.app.loop.create_task.assert_called_once_with(prompt.return_value)
            view.window = None
            view._title_hold_target.hold_(NS(state=1))
            self.assertEqual(prompt.call_count, 1)

    def test_side_header_reserves_title_height_after_bar_compression(self):
        from mobile.documents.document_title_bar import place_title_in_header
        from unittest.mock import NonCallableMock
        host = NonCallableMock()
        header = NS(style=NS(height=0), _impl=NS(native=host))
        title = Mock()
        title.bounds.size.height = 0
        place_title_in_header(header, title, 'On-device')
        self.assertEqual(header.style.height, 37)
        host.addSubview.assert_called_once_with(title)
        title.superview = host
        header.style.height = 0
        place_title_in_header(header, title, 'On-device')
        self.assertEqual(header.style.height, 37)
        host.addSubview.assert_called_once()
        place_title_in_header(header, title, '')
        self.assertEqual(header.style.height, 21)

    def test_native_subtitle_refresh_and_fullscreen_restore(self):
        frame = ReadingFrame(toga.Box(), [toga.Box(), toga.Box()], margin=0)
        view = frame.widget
        controller = NS(view=NS(bounds=NS(size=NS(width=466))), navigationItem=NS(titleView=None))
        with patch('mobile.documents.document_title_bar.storage_identity', return_value=('On-device', False, False)):
            install_document_location(view)
        row = view._document_location_row
        self.assertEqual(frame.top_controls, 2)
        with patch('mobile.files.folder_title.storage_title', return_value=object()) as make, \
                patch('mobile.platform.ios.toolbar.vertical_edge', return_value=2) as edge, \
                patch('mobile.documents.document_title_bar.empty_bar_title', return_value=object()), \
                patch('mobile.documents.document_title_bar.place_title_in_header') as place:
            mount_apple_title(view, controller, 'Comic.cbz')
            self.assertIsNone(row.parent)
            header = view._document_title_header
            self.assertIs(view.children[0], header)
            self.assertLess(view.children.index(header), view.children.index(frame.content))
            self.assertIs(controller.navigationItem.titleView, header._empty_bar_title)
            top_controls = frame.top_controls
            frame.set_immersive(True, comic=True)
            mount_apple_title(view, controller, 'Comic.cbz')
            self.assertIsNone(header.parent)
            self.assertEqual(frame.controls.count(header), 1)
            self.assertEqual(frame.top_controls, top_controls)
            self.assertIs(controller.navigationItem.titleView, header._empty_bar_title)
            place.assert_called_once()
            frame.set_immersive(False, comic=True)
            self.assertIsNone(row.parent)
            mount_apple_title(view, controller, 'Comic.cbz')
            self.assertEqual(make.call_count, 1)
            view._document_storage_status = 'Cloud · Unlocked'
            mount_apple_title(view, controller, 'Comic.cbz')
            self.assertEqual(make.call_count, 2)
            self.assertEqual(make.call_args.args[1], 'Cloud · Unlocked')
            edge.return_value = 0
            mount_apple_title(view, controller, 'Comic.cbz')
            self.assertIsNone(header.parent)
            self.assertNotIn(header, frame.controls)
            self.assertIs(controller.navigationItem.titleView, view._document_title_view)

    def test_notes_title_stays_in_content_when_ios_actions_move_to_the_side(self):
        view = toga.Box()
        view._document_path = lambda: 'Vault/Project/Notes.md'
        controller = NS(view=NS(bounds=NS(size=NS(width=466))), navigationItem=NS(titleView=None))
        with patch('mobile.files.folder_title.storage_title', return_value=object()), \
                patch('mobile.platform.ios.toolbar.vertical_edge', return_value=2) as edge, \
                patch('mobile.documents.document_title_bar.bind_apple_hold') as bind, \
                patch('mobile.documents.document_title_bar.empty_bar_title', return_value=object()), \
                patch('mobile.documents.document_title_bar.place_title_in_header'):
            mount_apple_title(view, controller, 'Notes.md')
            header = view._document_title_header
            self.assertIs(view.children[0], header)
            self.assertIs(controller.navigationItem.titleView, header._empty_bar_title)
            bind.assert_called_once_with(view, view._document_title_view)
            edge.return_value = 0
            mount_apple_title(view, controller, 'Notes.md')
            self.assertIsNone(header.parent)
            self.assertIs(controller.navigationItem.titleView, view._document_title_view)

    def test_routes_without_storage_clear_previous_subtitle(self):
        controller = NS(navigationItem=NS(titleView=object()))
        mount_apple_title(toga.Box(), controller, 'Settings')
        self.assertIsNone(controller.navigationItem.titleView)

    def test_library_pane_controls_surround_title_across_bar_orientations(self):
        view = toga.Box()
        view._document_path = lambda: 'Library'
        close, left, right = (toga.Button(text) for text in ('Close', 'Files', 'Links'))
        view._document_title_controls = (close, left, right)
        controller = NS(view=NS(bounds=NS(size=NS(width=466))), navigationItem=NS(titleView=None))
        with patch('mobile.files.folder_title.storage_title', return_value=object()) as make, \
                patch('mobile.platform.ios.toolbar.vertical_edge', return_value=2) as edge, \
                patch('mobile.documents.document_title_bar.bind_apple_hold'), \
                patch('mobile.documents.document_title_bar.empty_bar_title', return_value=object()), \
                patch('mobile.documents.document_title_bar.place_title_in_header') as place:
            for orientation in (2, 0, 2):
                edge.return_value = orientation
                mount_apple_title(view, controller, 'A long library name')
                header = view._document_title_header
                self.assertEqual(list(header.children), [close, left, header._title_content, right])
                self.assertIs(view.children[0], header)
                self.assertGreaterEqual(header._title_content.style.height, 48)
                self.assertIs(controller.navigationItem.titleView, header._empty_bar_title)
                place.assert_called_with(header, view._document_title_view, '', center_label=False)
            self.assertEqual(make.call_args.args[0], 'A long library name')

    def test_notes_title_uses_split_pane_width_and_returns_close_to_native_rail(self):
        view = toga.Box()
        pane = toga.Box(children=[view])
        view._document_title_parent = pane
        view._document_storage_status = 'On-device'
        close, files, links = (toga.Button(text) for text in ('Close', 'Files', 'Links'))
        for button, width in zip((close, files, links), (44, 56, 52)):
            button.style.width = width
        view._notes_title_controls = (close, files, links)
        controller = NS(view=NS(bounds=NS(size=NS(width=466))), navigationItem=NS(titleView=None))

        with patch('mobile.files.folder_title.storage_title', return_value=object()) as make, \
                patch('mobile.platform.ios.toolbar.vertical_edge', return_value=0) as edge, \
                patch('mobile.documents.document_title_bar.empty_bar_title', return_value=object()), \
                patch('mobile.documents.document_title_bar.place_title_in_header'):
            mount_apple_title(view, controller, 'Notes.md')
            header = view._document_title_header
            self.assertIs(pane.children[0], header)
            self.assertEqual(view._document_title_controls, (close, files, links))
            self.assertEqual(list(header.children), [close, files, header._title_content, links])
            self.assertEqual(header.style.margin_left, 0)
            self.assertEqual(close.style.margin_left, 4)
            self.assertEqual(links.style.margin_right, 4)
            self.assertEqual(header._title_content.style.margin_left, 4)
            self.assertEqual(make.call_args.args[3], 274)

            edge.return_value = 2
            mount_apple_title(view, controller, 'Notes.md')
            self.assertEqual(view._document_title_controls, (files, links))
            self.assertEqual(list(header.children), [files, header._title_content, links])
            self.assertIsNone(close.parent)
            self.assertEqual(header.style.margin_left, 0)
            self.assertEqual(files.style.margin_left, 8)
            self.assertEqual(links.style.margin_right, 8)
            self.assertEqual(header._title_content.style.margin_left, 8)
            self.assertEqual(make.call_args.args[3], 310)

            edge.return_value = 0
            mount_apple_title(view, controller, 'Notes.md')
            self.assertIs(pane.children[0], header)
            self.assertIs(controller.navigationItem.titleView, header._empty_bar_title)
            self.assertEqual(list(header.children), [close, files, header._title_content, links])
