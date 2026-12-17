"""Native widget contracts for feature-owned reader navigation and metadata."""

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
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile
from mobile.app.application import LogisticsMobile
from services.documents.readers import PrivateReader
from commonUtils.runtime.resources.documents import LocalDocuments
from mobile_build.native_tests.tests.logisticsmobile.fixtures import make_books


class ReaderParityUITests(unittest.TestCase):
    def host(self, root):
        LogisticsMobile.storage_root = root
        self.addCleanup(setattr, LogisticsMobile, "storage_root", None)
        app = LogisticsMobile("Logistics", "io.github.ispaure.logisticsmobile")
        self.addCleanup(close_loop, app.loop)
        self.addCleanup(app.main_window.close)
        return app

    def test_auto_spread_uses_metadata_for_page_order_and_swipe_direction(self):
        from io import BytesIO
        from PIL import Image
        for rtl in (False, True):
            with self.subTest(right_to_left=rtl), TemporaryDirectory() as directory:
                root = Path(directory)
                app = self.host(root)
                self.assertEqual(app.preferences.values['comic_layout'], 'auto')
                source = root / 'order.cbz'
                with ZipFile(source, 'w') as archive:
                    for index, color in enumerate(('red', 'blue', 'green', 'yellow')):
                        data = BytesIO()
                        Image.new('RGBA', (90, 100), color).save(data, format='PNG')
                        archive.writestr(f'page{index}.png', data.getvalue())
                    archive.writestr('ComicInfo.xml', '<ComicInfo><Manga>' + ('YesAndRightToLeft' if rtl else 'No') + '</Manga></ComicInfo>')
                record = app.reader_manager().catalog.library_store.import_book(LocalDocuments(), source)
                async def exercise():
                    with patch('features.reading.comics.reader.mobile.reader_controller.ComicController.comic_viewport', return_value=(1100, 1000)):
                        await app.open_book(record['id'])
                        owner = app.readers.active
                        self.assertEqual(owner.book_reader.right_to_left, rtl)
                        self.assertEqual(owner.comic_navigation.visible, (0, 1))
                        self.assertTrue(owner.book_content.children[0].magnifier_enabled)
                        owner.set_reading_mode(False)
                        self.assertFalse(owner.book_content.children[0].magnifier_enabled)
                        footer = owner.page_footer
                        self.assertEqual(list(footer.widget.children), [footer.row, footer.badge])
                        self.assertEqual(list(footer.row.children),
                            [owner.next_page if rtl else owner.previous_page, footer.slider,
                             owner.previous_page if rtl else owner.next_page])
                        self.assertEqual(owner.next_page.control_icon, 'back' if rtl else 'forward')
                        self.assertEqual(owner.previous_page.control_icon, 'forward' if rtl else 'back')
                        self.assertFalse(owner.previous_page.enabled)
                        self.assertEqual(footer.slider.value, 3 if rtl else 0)
                        pixels = owner.book_content.children[0].canvas.image._impl.native.raw
                        self.assertEqual(pixels.getpixel((20, 20)), (0, 0, 255, 255) if rtl else (255, 0, 0, 255))
                        owner.swipe_book_page(-1 if rtl else 1)
                        await owner._comic_swipe_task
                        self.assertEqual(owner.comic_navigation.visible, (2, 3))
                        await owner.previous_book_page()
                        self.assertEqual(owner.comic_navigation.visible, (0, 1))
                        footer.slider.value = 0 if rtl else 3
                        self.assertEqual(owner.comic_navigation.visible, (0, 1))
                        await footer.release(footer.slider)
                        self.assertEqual(owner.book_record['position'], 3)
                        self.assertFalse(owner.next_page.enabled)
                        footer.slider.value = 3 if rtl else 0
                        await footer.release(footer.slider)
                        self.assertEqual(owner.book_record['position'], 0)
                        private = PrivateReader('Private.cbz', source.read_bytes())
                        app.show_cloud()
                        with patch.object(app.crypt_copies, 'open', return_value=private):
                            await app.open_crypt(copies=app.crypt_copies, key='c' * 32)
                        provider = app.private_sessions.active
                        self.assertTrue(provider.provider_spread.magnifier_enabled)
                        provider.toggle_private_reading_mode()
                        self.assertFalse(provider.provider_spread.magnifier_enabled)
                        footer = provider.page_footer
                        self.assertEqual(provider.crypt_view.style.margin, (0, 0, 0, 0))
                        self.assertIs(footer.badge.parent, footer.widget)
                        self.assertEqual(provider.next_page.control_icon, 'back' if rtl else 'forward')
                        self.assertIs(footer.row.children[0], provider.next_page if rtl else provider.previous_page)
                        footer.slider.value = 0 if rtl else 3
                        await footer.release(footer.slider)
                        self.assertEqual(provider.crypt_page.value, private.labels[3])
                        self.assertFalse(provider.next_page.enabled)
                        self.assertFalse(provider.provider_spread.magnifier_enabled)
                        provider.toggle_private_reading_mode()
                        self.assertTrue(provider.provider_spread.magnifier_enabled)
                        app.private_sessions.close(provider.session.id, discard=True)
                app.loop.run_until_complete(exercise())

    def test_epub_navigation_search_precise_bookmark_resume_and_stale_callback(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            app = self.host(root)
            app.show_library()
            fixtures = root / "fixtures"
            fixtures.mkdir()
            epub, _ = make_books(fixtures)
            record = app.reader_manager().catalog.library_store.import_book(
                LocalDocuments(), epub
            )

            async def exercise():
                await app.open_book(record["id"])
                owner = app.readers.active
                from features.reading.tests.mobile.speech.test_markdown_speech import Engine
                speaker = next(button for button in owner.reader_header.children
                    if getattr(button, 'control_icon', None) == 'speaker')
                with patch('features.reading.speech.mobile.view.NativeSpeech', Engine):
                    speaker.on_press()
                    await owner.speech_panel.ready_task
                    self.assertTrue(owner.speech_panel.play_button.enabled)
                    owner.close_read_aloud()
                bridge = owner.epub_view._chapter_bridge
                self.assertFalse(bridge.navigation(None, "https://example.invalid/"))
                bridge.navigation(None, bridge.root + "position?offset=7")
                await owner._epub_location_task
                self.assertEqual(owner.book_record["location"]["offset"], 7)
                await owner.toggle_bookmark()
                self.assertIn(
                    dict(path=owner.book_reader.spine[0], offset=7),
                    owner.book_record["epub_bookmarks"],
                )
                owner.show_epub_search()
                owner.epub_query.value = "chapter"
                await owner.find_epub_next()
                if getattr(owner, "_epub_location_task", None):
                    await owner._epub_location_task
                expected = owner.epub_offset
                owner.release_book_reader()
                await owner.open_book(record["id"])
                self.assertEqual(owner.epub_offset, expected)
                bridge.navigation(None, bridge.root + "position?offset=99")
                self.assertEqual(owner.epub_offset, expected)
                owner.show_book_metadata()
                owner.book_metadata_fields["title"].value = "Updated mobile title"
                await owner.save_book_metadata()
                await app.readers.catalog.wait_for_refresh()
                self.assertEqual(
                    owner.book_reader.title,
                    "Updated mobile title",
                    owner.book_metadata_status.text,
                )

            app.loop.run_until_complete(exercise())

    def test_epub_retirement_loads_a_blank_once_per_open(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            app = self.host(root)
            app.show_library()
            fixtures = root / 'fixtures'
            fixtures.mkdir()
            epub, _ = make_books(fixtures)
            record = app.reader_manager().catalog.library_store.import_book(LocalDocuments(), epub)

            async def exercise():
                self.assertTrue(await app.open_book(record['id']))
                owner = app.readers.active
                view = owner.epub_view
                first_bridge = view._chapter_bridge
                with patch.object(view, 'set_content', wraps=view.set_content) as load:
                    owner.release_book_reader()
                    owner.release_book_reader()
                    load.assert_called_once()
                    self.assertEqual(load.call_args.args[1], '<p>Reader closed.</p>')
                    self.assertTrue(first_bridge.closed)
                    self.assertIsNone(owner.book_reader)

                    self.assertTrue(await owner.open_book(record['id']))
                    self.assertIs(owner.epub_view, view)
                    next_bridge = view._chapter_bridge
                    self.assertIsNot(next_bridge, first_bridge)
                    self.assertFalse(next_bridge.closed)
                    self.assertEqual(load.call_count, 2)
                    self.assertIn('logistics-reader-root', load.call_args.args[1])

                    owner.release_book_reader()
                    self.assertEqual(load.call_count, 3)
                    self.assertEqual(load.call_args.args[1], '<p>Reader closed.</p>')
                    self.assertTrue(next_bridge.closed)

            app.loop.run_until_complete(exercise())

    def test_provider_epub_passage_search_bookmarks_and_close_cleanup(self):
        from mobile_build.tests.support.readers import MemoryWebView
        directory = self.enterContext(TemporaryDirectory())
        root = Path(directory)
        app = self.host(root)
        fixtures = root / "fixtures"
        fixtures.mkdir()
        epub, _ = make_books(fixtures)
        app.show_cloud()
        private = PrivateReader("Private.epub", epub.read_bytes())

        async def exercise():
            with patch.object(app.crypt_copies, "open", return_value=private), patch(
                'features.reading.epub.reader.mobile.provider_reader.private_webview_supported', return_value=True
            ), patch('features.reading.epub.reader.mobile.provider_reader.PrivateWebView', MemoryWebView):
                self.assertTrue(
                    await app.open_crypt(copies=app.crypt_copies, key="a" * 32),
                    app.cloud_status.value,
                )
            owner = app.private_sessions.active
            panel = owner.provider_epub_view
            from features.reading.tests.mobile.speech.test_markdown_speech import Engine
            speaker = next(button for button in owner.reader_toolbar.children
                if getattr(button, 'control_icon', None) == 'speaker')
            with patch('features.reading.speech.mobile.view.NativeSpeech', Engine):
                speaker.on_press()
                await panel.speech_panel.ready_task
                self.assertTrue(panel.speech_panel.play_button.enabled)
                panel.close_read_aloud()
            panel.query.value = "chapter"
            panel.find()
            panel.seek(7)
            bridge = panel.webview._chapter_bridge
            bridge.navigation(None, bridge.root + "position?offset=7")
            self.assertTrue(owner.show_provider_layout())
            self.assertIs(owner.provider_epub_view, panel)
            self.assertTrue(app.routes.back())
            await __import__("asyncio").sleep(0)
            await owner._epub_resume_task
            self.assertIs(owner.provider_epub_view, panel)
            self.assertEqual(panel.offset, 7)
            self.assertTrue(owner.show_provider_layout())
            app.routes.body(owner.presentation_destination).children[-1].content.font_choice.value = "24"
            self.assertTrue(app.routes.back())
            await __import__("asyncio").sleep(0)
            await owner._epub_resume_task
            panel = owner.provider_epub_view
            self.assertIs(owner.provider_epub_view, panel)
            self.assertEqual(panel.offset, 7)
            self.assertFalse(owner.page_suspended)
            owner.toggle_private_bookmark()
            self.assertEqual(len(owner.epub_session_bookmarks), 1)
            self.assertTrue(owner._provider_epub_locations)
            self.assertTrue(app.request_reader_close(owner.session.id))
            if (close_task := getattr(owner, '_progress_close_task', None)) is not None:
                await close_task
            self.assertNotIn(owner.session.id, app.workspace.sessions)
            self.assertEqual(panel.text.value, "")
            self.assertEqual(owner.epub_session_bookmarks, set())
            self.assertEqual(owner._provider_epub_locations, {})
            self.assertIsNone(panel.book)

        app.loop.run_until_complete(exercise())

    def test_imported_spreads_advance_backward_and_keep_page_on_failed_load(self):
        import struct
        import zlib

        def chunk(kind, data):
            return (
                struct.pack(">I", len(data))
                + kind
                + data
                + struct.pack(">I", zlib.crc32(kind + data))
            )

        data = (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 100, 200, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress((b"\x00" + b"\xff\x00\x00\xff" * 100) * 200))
            + chunk(b"IEND", b"")
        )
        with TemporaryDirectory() as directory:
            root = Path(directory)
            app = self.host(root)
            app.preferences.save(comic_layout="double")
            source = root / "comic.cbz"
            with ZipFile(source, "w") as archive:
                for number in range(4):
                    archive.writestr(f"page{number}.png", data)
                archive.writestr(
                    "ComicInfo.xml",
                    "<ComicInfo><Manga>YesAndRightToLeft</Manga></ComicInfo>",
                )
            record = app.reader_manager().catalog.library_store.import_book(
                LocalDocuments(), source
            )

            async def exercise():
                await app.open_book(record["id"])
                owner = app.readers.active
                self.assertEqual(
                    owner.comic_navigation.visible, (0, 1), owner.book_status.text
                )
                self.assertEqual(len(owner.book_content.children[0].canvases), 1)
                await owner.next_book_page()
                self.assertEqual(owner.book_record["position"], 2)
                self.assertFalse(owner.next_page.enabled)
                await owner.previous_book_page()
                self.assertEqual(owner.book_record["position"], 0)
                before = owner.book_content.children[0]
                with patch.object(
                    owner.book_reader,
                    "read_page",
                    side_effect=ValueError("broken second page"),
                ):
                    # Navigation owns the original bound read method; replace it explicitly.
                    with patch.object(
                        owner.comic_navigation,
                        "read_page",
                        side_effect=ValueError("broken page"),
                    ):
                        await owner.next_book_page()
                self.assertIs(owner.book_content.children[0], before)
                self.assertEqual(owner.book_record["position"], 0)

            app.loop.run_until_complete(exercise())


class ReaderBridgeLifecycleTests(unittest.TestCase):
    def test_trusted_marker_and_disposed_bridge_ignore_late_native_events(self):
        from features.reading.epub.reader.mobile.presentation import chapter_view

        class View:
            def __init__(self):
                self.scripts = []

            def set_content(self, root, content):
                self.root, self.content = root, content

            def evaluate_javascript(self, script):
                self.scripts.append(script)

        view = View()
        events = []
        chapter_view(
            "<html><head></head><body>Passage</body></html>",
            view,
            on_event=lambda *event: events.append(event),
        )
        bridge = view._chapter_bridge
        self.assertIn(
            'name="logistics-reader-root" content="' + bridge.root, view.content
        )
        bridge.loaded(view)
        self.assertIn("marker.content !== options.root", view.scripts[-1])
        self.assertNotIn("document.baseURI", view.scripts[-1])
        bridge.dispose()
        scripts = list(view.scripts)
        bridge.loaded(view)
        bridge.seek(9)
        self.assertFalse(bridge.turn(1))
        bridge.navigation(view, bridge.root + "position?offset=9")
        self.assertEqual(view.scripts, scripts)
        self.assertEqual(events, [])

    def test_wheel_burst_timestamp_transfers_with_a_chapter_boundary(self):
        from features.reading.epub.reader.mobile.presentation import chapter_view
        from types import SimpleNamespace
        from unittest.mock import Mock

        view = SimpleNamespace(set_content=Mock(), evaluate_javascript=Mock())
        chapter = "<html><head></head><body>Passage</body></html>"
        event = Mock()
        chapter_view(chapter, view, on_event=event)
        previous = view._chapter_bridge
        time = 1795296449734
        self.assertFalse(previous.navigation(view, previous.root + f"next?offset=9&wheelTime={time}"))
        event.assert_called_once_with("next", 9)

        chapter_view(chapter, view)
        current = view._chapter_bridge
        self.assertTrue(previous.closed)
        current.loaded(view)
        self.assertIn(f'"wheelTime": {time}', view.evaluate_javascript.call_args.args[0])

        current.navigation(view, current.root + "next?offset=0")
        chapter_view(chapter, view)
        view._chapter_bridge.loaded(view)
        self.assertIn('"wheelTime": null', view.evaluate_javascript.call_args.args[0])

    def test_private_html_size_limit_rejects_before_toolkit_or_disk_fallback(self):
        from features.reading.epub.reader.mobile.private_view import PrivateWebView, MAX_HTML
        from types import SimpleNamespace

        view = SimpleNamespace(private_closed=False, private_configured=True)
        with self.assertRaises(ValueError):
            PrivateWebView.set_content(
                view, "https://logistics.invalid/", "😀" * (MAX_HTML // 4 + 1)
            )
        view.private_configured = False
        with self.assertRaises(RuntimeError):
            PrivateWebView.set_content(view, "", "")

    def test_layout_refresh_defers_while_zoomed_and_stops_after_session_end(self):
        from features.reading.comics.reader.mobile.presentation import watch_layout
        from types import SimpleNamespace
        import asyncio

        async def exercise():
            state = dict(alive=True, viewport=(100, 200), calls=0)
            canvas = SimpleNamespace(zoom_scale=2)

            async def refresh():
                state["calls"] += 1
                state["alive"] = False

            async def tick(_):
                if state["viewport"] == (100, 200):
                    state["viewport"] = (200, 100)
                else:
                    self.assertEqual(state["calls"], 0)
                    canvas.zoom_scale = 1

            with patch("asyncio.sleep", side_effect=tick):
                await watch_layout(
                    alive=lambda: state["alive"],
                    available=lambda: True,
                    viewport=lambda: state["viewport"],
                    view=lambda: canvas,
                    reload=refresh, changed=lambda: tick(0),
                )
            self.assertEqual(state["calls"], 1)

        asyncio.run(exercise())

    def test_rich_width_watcher_updates_on_rotation_and_retires_with_owner(self):
        from features.reading.epub.reader.mobile.presentation import watch_width
        from types import SimpleNamespace
        import asyncio

        async def exercise():
            widths = iter([732, 395])
            state = dict(alive=True, width=395)
            widget = SimpleNamespace(style=SimpleNamespace(width="none"))
            observed = []

            async def tick(_):
                observed.append(widget.style.width)
                try:
                    state["width"] = next(widths)
                except StopIteration:
                    state["alive"] = False

            with patch("asyncio.sleep", side_effect=tick):
                await watch_width(
                    alive=lambda: state["alive"],
                    width=lambda: state["width"],
                    view=lambda: widget, changed=lambda: tick(0),
                )
            self.assertEqual(observed, ["none", 732, 395])

        asyncio.run(exercise())


class CompositeRenderingTests(unittest.TestCase):
    def test_sampled_decode_keeps_draw_resolution(self):
        from features.reading.comics.reader.mobile.decoding import sample_size
        self.assertEqual(sample_size((8000, 12000), (1000, 1500)), 8)
        self.assertEqual(sample_size((8000, 12000), (1500, 3000)), 4)
        self.assertEqual(sample_size((80, 120), (100, 150)), 1)

    def test_single_pixel_target_keeps_android_sampling_factor_bounded(self):
        from features.reading.comics.reader.mobile.decoding import sample_size
        for source, expected in (((1, 1), 1), ((32, 48), 32), ((1, 8192), 8192)):
            with self.subTest(source=source):
                self.assertEqual(sample_size(source, (1, 1)), expected)

    def test_native_composite_preserves_manga_order_without_a_gutter(self):
        from features.reading.comics.reader.mobile.composite import compose_spread
        from mobile_build.native_tests.tests.logisticsmobile.reader_parity_probe import (
            image_bytes,
        )

        red = image_bytes(b"\xff\x00\x00\xff", 100, 200)
        blue = image_bytes(b"\x00\x00\xff\xff", 80, 160)
        for rtl in (False, True):
            image = compose_spread([red, blue], right_to_left=rtl)
            pixels = image._impl.native.raw
            self.assertEqual(pixels.size, (200, 200))
            self.assertEqual(
                pixels.getpixel((20, 20)), (0, 0, 255, 255) if rtl else (255, 0, 0, 255)
            )
            self.assertEqual(
                pixels.getpixel((180, 20)),
                (255, 0, 0, 255) if rtl else (0, 0, 255, 255),
            )
            self.assertEqual(pixels.getpixel((99, 20)), (0, 0, 255, 255) if rtl else (255, 0, 0, 255))
            self.assertEqual(pixels.getpixel((100, 20)), (255, 0, 0, 255) if rtl else (0, 0, 255, 255))

    def test_composite_uses_one_zoom_owner_and_retires_pixels_and_callbacks(self):
        import toga
        from features.reading.comics.reader.mobile.presentation import SpreadView
        from mobile_build.native_tests.tests.logisticsmobile.reader_parity_probe import (
            image_bytes,
        )

        class Canvas(toga.Box):
            def __init__(self, *, image, on_page, on_toggle, description, style):
                self.image, self.on_page, self.on_toggle, self.zoom_scale = (
                    image,
                    on_page,
                    on_toggle,
                    1,
                )
                super().__init__(style=style)

            def fit_page(self):
                self.zoom_scale = 1

            def dispose(self):
                self.image = self.on_page = self.on_toggle = None

        events = []
        data = image_bytes(b"\xff\x00\x00\xff")
        view = SpreadView(
            [data, data], canvas=Canvas, on_page=events.append, on_toggle=lambda: None
        )
        self.assertEqual(len(view.canvases), 1)
        view.canvas.zoom_scale = 2
        view.turn(1)
        self.assertEqual(events, [])
        view.fit_page()
        view.turn(1)
        self.assertEqual(events, [1])
        canvas = view.canvas
        view.replace([data, data], right_to_left=True)
        self.assertIs(view.canvas, canvas)
        self.assertEqual(canvas.zoom_scale, 1)
        previous = canvas.image
        with patch('features.reading.comics.reader.mobile.composite.compose_spread', side_effect=ValueError('decode')):
            with self.assertRaises(ValueError):
                view.replace([data])
        self.assertIs(canvas.image, previous)
        view.dispose()
        self.assertIsNone(view.canvas.image)
        self.assertIsNone(view.canvas.on_page)
        view.turn(1)
        self.assertEqual(events, [1])

    def test_provider_native_composition_failure_keeps_displayed_pixels_and_position(
        self,
    ):
        from mobile_build.native_tests.tests.logisticsmobile.reader_parity_probe import (
            image_bytes,
        )

        with TemporaryDirectory() as directory:
            root = Path(directory)
            app = ReaderParityUITests.host(self, root)
            app.preferences.save(comic_layout="double")
            source = root / "comic.cbz"
            with ZipFile(source, "w") as archive:
                for index in range(4):
                    archive.writestr(f"{index}.png", image_bytes(b"\xff\x00\x00\xff"))
            private = PrivateReader("Private.cbz", source.read_bytes())
            app.show_cloud()

            async def exercise():
                with patch.object(app.crypt_copies, "open", return_value=private):
                    self.assertTrue(
                        await app.open_crypt(copies=app.crypt_copies, key="b" * 32)
                    )
                owner = app.private_sessions.active
                before = owner.provider_spread
                image = before.canvas.image
                with patch(
                    "features.reading.comics.reader.mobile.composite.compose_spread",
                    side_effect=ValueError("native allocation failed"),
                ):
                    owner.page_footer.slider.value = 2
                    await owner.page_footer.release(owner.page_footer.slider)
                self.assertIs(owner.provider_spread, before)
                self.assertIs(before.canvas.image, image)
                self.assertIn(before, owner.crypt_content.children)
                self.assertEqual(owner.crypt_reader.comic_navigation.visible, (0, 1))
                self.assertEqual(owner.crypt_page.value, owner.crypt_reader.labels[0])
                self.assertEqual(owner.page_footer.slider.value, 0)
                self.assertTrue(
                    app.private_sessions.close(owner.session.id, discard=True)
                )

            app.loop.run_until_complete(exercise())


class SpeechAndLibraryUITests(unittest.TestCase):
    def test_read_aloud_is_retired_before_changing_chapter(self):
        class Engine:
            ready, error, default_voice = True, "", "Offline"
            voices = {"Offline": None}

            def __init__(self, loop):
                self.closed, self.calls = False, []

            def speak(self, *args):
                self.calls.append(args)

            def stop(self):
                pass

            def close(self):
                self.closed = True

        with TemporaryDirectory() as directory:
            root = Path(directory)
            app = ReaderParityUITests.host(self, root)
            folder = root / "fixtures"
            folder.mkdir()
            epub, _ = make_books(folder)
            record = app.reader_manager().catalog.library_store.import_book(
                LocalDocuments(), epub
            )

            async def exercise():
                await app.open_book(record["id"])
                owner = app.readers.active
                with patch("features.reading.speech.mobile.view.NativeSpeech", Engine):
                    owner.show_read_aloud()
                    panel = owner.speech_panel
                    await panel.ready_task
                    panel.session.play(owner.epub_text.text, end=9, voice="Offline")
                    if getattr(owner, "_epub_location_task", None):
                        await owner._epub_location_task
                    await owner.move_book_page(1)
                    self.assertTrue(panel.closed and panel.engine.closed)
                    self.assertEqual(panel.session.ranges, [])
                    self.assertFalse(hasattr(owner, "speech_panel"))

            app.loop.run_until_complete(exercise())

    def test_collection_search_and_recursive_local_batch_preserve_other_resources(self):
        from mobile_build.native_tests.tests.logisticsmobile.reader_parity_probe import (
            image_bytes,
        )
        from features.reading.comics.metadata.comic_document import ComicDocument

        with TemporaryDirectory() as directory:
            root = Path(directory)
            app = ReaderParityUITests.host(self, root)
            local = app.private_root / "LocalFiles"
            (local / "Comics/nested").mkdir(parents=True)
            sources = [local / "Comics/one.cbz", local / "Comics/nested/two.cbz"]
            data = image_bytes(b"\xff\x00\x00\xff")
            for source in sources:
                with ZipFile(source, "w") as archive:
                    archive.writestr("page.png", data)
                    archive.writestr(
                        "ComicInfo.xml",
                        "<ComicInfo><Writer>Distinct Author</Writer><Tags>Space</Tags></ComicInfo>",
                    )
            catalog = app.reader_manager().catalog
            catalog.library_store.import_book(LocalDocuments(), sources[0])

            async def exercise():
                catalog.refresh_library()
                await catalog.metadata_task
                catalog.filter_library()
                self.assertEqual(
                    [button.text for button in catalog.library_row_buttons], []
                )
                app.show_cloud()
                await app.show_files(location=("Local files", "Comics"))
                app.file_selection.value = "Select an item…"
                await app.edit_local_comic_folder()
                editor = app.local_comic_batch_view.metadata_editor
                self.assertEqual(editor.count, 2, "Nested comics join the folder batch")
                editor.fields["Title"].value = "Batch title"
                editor.review()
                self.assertEqual(editor.page, "review", "Saving starts with a review")
                await editor.save_changes()
                self.assertIn("2 saved; 0 failed", editor.status.text.replace("\n", " "))
                self.assertEqual(editor.changes(), {}, "The editor shows what was written")
                self.assertEqual(editor.fields["Title"].value, "Batch title")
                for source in sources:
                    self.assertEqual(
                        ComicDocument(source).info.get_field("Title"), "Batch title"
                    )
                    with ZipFile(source) as archive:
                        self.assertEqual(archive.read("page.png"), data)

            app.loop.run_until_complete(exercise())

    def test_selected_files_and_folders_open_one_comic_batch(self):
        from mobile_build.native_tests.tests.logisticsmobile.reader_parity_probe import (
            image_bytes,
        )

        with TemporaryDirectory() as directory:
            root = Path(directory)
            app = ReaderParityUITests.host(self, root)
            local = app.private_root / "LocalFiles"
            (local / "Comics/nested").mkdir(parents=True)
            for name in ("one.cbz", "skipped.cbz", "nested/two.cbz"):
                with ZipFile(local / "Comics" / name, "w") as archive:
                    archive.writestr("page.png", image_bytes(b"\x00\x00\xff\xff"))

            async def exercise():
                app.show_cloud()
                await app.show_files(location=("Local files", "Comics"))
                labels = [label for label, _ in app.current_folder_commands()]
                self.assertIn("Edit comic metadata…", labels)
                app.begin_file_selection()
                self.assertEqual(app.file_metadata_button.style.display, "pack")
                rows = {row["name"]: row for row in app.file_rows.values()}
                for name in ("one.cbz", "nested"):
                    app.check_file_entry(SimpleNamespace(identity=rows[name]["path"], payload=rows[name]))
                self.assertTrue(app.file_metadata_button.enabled)
                await app.edit_checked_comics()
                editor = app.local_comic_batch_view.metadata_editor
                self.assertEqual(editor.count, 2, "Only the chosen file and folder join the batch")

            app.loop.run_until_complete(exercise())

    def test_imported_selection_edits_the_imported_copies_after_review(self):
        from mobile_build.native_tests.tests.logisticsmobile.reader_parity_probe import (
            image_bytes,
        )

        with TemporaryDirectory() as directory:
            root = Path(directory)
            app = ReaderParityUITests.host(self, root)
            sources = [root / "one.cbz", root / "two.cbz"]
            for source, writer in zip(sources, ("Ann", "Bo")):
                with ZipFile(source, "w") as archive:
                    archive.writestr("page.png", image_bytes(b"\x00\xff\x00\xff"))
                    archive.writestr(
                        "ComicInfo.xml",
                        f"<ComicInfo><Writer>{writer}</Writer><Series>Saga</Series></ComicInfo>",
                    )
            catalog = app.reader_manager().catalog
            for source in sources:
                catalog.library_store.import_book(LocalDocuments(), source)

            async def exercise():
                catalog.refresh_library()
                await catalog.wait_for_refresh()
                catalog.imported_selected.update(record["id"] for record in catalog.imported_records)
                shown = []
                with patch.object(catalog, "show_view", side_effect=lambda view, **kw: shown.append(view)):
                    await catalog.edit_imported_comics()
                self.assertEqual(len(shown), 1, catalog.book_status.text)
                editor = shown[0].metadata_editor
                self.assertEqual(editor.count, 2)
                self.assertEqual(editor.rows.get("Writer"), None, "Fields are built when their category opens")
                editor.open("Credits")
                self.assertEqual(editor.rows["Writer"].marker.text, "Mixed")
                editor.fields["Series"].value = "Saga Deluxe"
                editor.review()
                await editor.save_changes()
                self.assertIn("2 saved; 0 failed", editor.status.text.replace("\n", " "))
                self.assertEqual(editor.changes(), {})
                for record in catalog.imported_records:
                    _, reader = catalog.library_store.open(record["id"])
                    self.assertEqual(reader.document.info.get_field("Series"), "Saga Deluxe")
                for source in sources:
                    with ZipFile(source) as archive:
                        self.assertIn(b"<Series>Saga</Series>", archive.read("ComicInfo.xml"),
                                      "The files they came from are unchanged")
                # Saving refreshes the library and its suggestion index; let them finish.
                await catalog.wait_for_refresh()

            app.loop.run_until_complete(exercise())

    def test_batch_suggestions_are_explicit_and_save_cannot_reenter(self):
        from features.reading.comics.metadata.mobile.editor import metadata_editor
        import asyncio

        async def exercise():
            entered = asyncio.Event()
            release = asyncio.Event()
            calls = []

            async def save(changes):
                calls.append(changes)
                entered.set()
                await release.wait()
                return "Saved"

            snapshots = [{"Title": "Original", "Writer": "Alice"}, {"Title": "Original", "Writer": "Carol"}]
            view = metadata_editor(
                snapshots,
                save=save,
                back=lambda w: None,
                cancel=lambda w: None,
                choices={"Writer": ["Alice", "Bob"]},
            )
            editor = view.metadata_editor
            self.assertEqual(editor.changes(), {}, "Opening the editor changes nothing")
            editor.open("Credits")
            writer = editor.rows["Writer"]
            self.assertEqual(writer.marker.text, "Mixed")
            self.assertEqual(writer.control.values, [], "Mixed names are not shown as one list")
            writer.control.entry.value = "b"
            self.assertEqual(
                [button.text for button in writer.control.list.box.children], ["Bob"],
                "Typing shows matching suggestions",
            )
            self.assertEqual(editor.changes(), {}, "Suggestions are offered, not applied")
            writer.control.list.box.children[0].on_press()
            self.assertEqual(editor.changes(), {"Writer": "Bob"})
            self.assertEqual(writer.marker.text, "Edited")
            self.assertEqual(editor.category_rows["Credits"][1].text, "1 edited")
            editor.undo("Writer")
            self.assertEqual(editor.changes(), {})
            self.assertEqual(writer.marker.text, "Mixed")
            editor.clear("Writer")
            self.assertEqual(editor.changes(), {"Writer": ""}, "Clear in all is explicit")
            editor.fields["Title"].value = "New"
            editor.review()
            task = asyncio.create_task(editor.save_changes())
            await entered.wait()
            self.assertTrue(editor.fields["Title"].readonly)
            await editor.save_changes()
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0], {"Title": "New", "Writer": ""})
            release.set()
            await task
            self.assertFalse(editor.fields["Title"].readonly)
            self.assertEqual(editor.changes(), {})
            self.assertEqual(editor.fields["Writer"].value, "")
            self.assertEqual(editor.status.text, "Saved")

        asyncio.run(exercise())
