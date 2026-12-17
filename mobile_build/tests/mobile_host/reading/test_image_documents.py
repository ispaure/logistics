"""Images remain provider documents across navigation and failed replacement."""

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
import unittest
from unittest.mock import Mock, call, patch, sentinel
from commonUtils.runtime.resources.local import LocalFiles
from mobile.app.application import LogisticsMobile
from services.documents.mobile_storage import open_provider_document
from features.rclone.localcrypt.mobile.resources import CryptFiles
from mobile_build.tests.support.localcrypt import ReaderClient
from mobile_build.native_tests.tests.logisticsmobile.fixtures import make_books
from zipfile import ZipFile


class ImageDocumentTests(unittest.TestCase):
    def test_images_open_and_navigate_for_local_localcrypt_and_remote(self):
        for storage in ('local', 'localcrypt', 'remote'):
            with self.subTest(storage=storage), TemporaryDirectory() as directory:
                root = Path(directory)
                _, comic = make_books(root)
                with ZipFile(comic) as archive:
                    data = archive.read(next(name for name in archive.namelist() if name.endswith('.png')))
                from io import BytesIO
                from PIL import Image
                with Image.open(BytesIO(data)) as frame, BytesIO() as target:
                    frame.convert('RGB').save(target, 'TGA')
                    tga = target.getvalue()
                LogisticsMobile.storage_root = root / 'app'
                app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
                try:
                    app.cloud_client = ReaderClient()
                    if storage == 'localcrypt':
                        provider = CryptFiles(root / 'encrypted', app.cloud_client, 'Secret')
                    else:
                        folder = root / 'images'
                        folder.mkdir()
                        provider = LocalFiles(folder)
                        if storage == 'remote':
                            provider.remote_storage = True
                    for name, content in [('pic2.png', data), ('pic10.tga', tga), ('pic11.png', b'broken')]:
                        path = provider._physical(name)
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_bytes(content[::-1] if storage == 'localcrypt' else content)
                    animation = Mock()
                    animation.capture.return_value = sentinel.slide
                    with (
                        patch('mobile.reading.page_animation.capture_replacement_slide', animation.capture),
                        patch('mobile.reading.page_animation.finish_replacement_slide', animation.finish),
                    ):
                        self.assertTrue(app.loop.run_until_complete(open_provider_document(app, provider, 'pic2.png')))
                        outgoing = app.private_sessions.active
                        self.assertTrue(outgoing.crypt_reader.image_document)
                        self.assertFalse(outgoing.image_file_buttons[0].enabled)
                        self.assertTrue(outgoing.image_file_buttons[1].enabled)
                        self.assertIn('(Read-Only)', outgoing.crypt_view._document_storage_status)
                        content, preferences = outgoing.crypt_content, outgoing.preferences.values
                        app.loop.run_until_complete(outgoing.image_file_buttons[1].on_press())
                    owner = app.private_sessions.active
                    self.assertEqual(owner.crypt_reader.key, 'pic10.tga')
                    self.assertEqual(len(app.private_sessions.controllers), 1)
                    self.assertEqual(animation.mock_calls, [
                        call.capture(content, 1, preferences),
                        call.finish(owner.crypt_content, sentinel.slide, 1, preferences),
                    ])
                    animation.reset_mock()
                    app.loop.run_until_complete(owner.image_file_buttons[1].on_press())
                    self.assertIs(app.private_sessions.active, owner)
                    self.assertEqual(owner.crypt_reader.key, 'pic10.tga')
                    self.assertEqual(animation.mock_calls, [call.capture(owner.crypt_content, 1, preferences)])
                finally:
                    app.main_window.close()
                    close_loop(app.loop)
                    LogisticsMobile.storage_root = None

    def test_default_and_platform_decoder_paths_are_independent_of_the_view_switch(self):
        from services.documents.raster import pipeline as raster
        from services.documents.raster.mobile import decoding, portable

        with (
            patch('toga.Image', return_value=sentinel.image),
            patch.object(portable, 'portable_native_image', return_value=sentinel.native) as shared,
            patch.object(decoding, '_apple_thumbnail', return_value=sentinel.platform) as native,
            patch.object(raster, 'USE_UIKIT_IMAGE_VIEW', True),
            patch.object(raster, 'USE_PLATFORM_IMAGE_DECODER', False),
        ):
            result = raster.decode_raster(b'example', backend='toga_iOS.images', size=(20, 10), target=(10, 10))
            self.assertIs(result, sentinel.image)
            shared.assert_called_once_with(b'example', (10, 10), android=False)
            native.assert_not_called()
        with (
            patch.object(portable, 'portable_native_image') as shared,
            patch.object(decoding, '_apple_thumbnail', return_value=sentinel.platform) as native,
            patch.object(raster, 'USE_PLATFORM_IMAGE_DECODER', True),
        ):
            result = raster.decode_raster(b'example', backend='toga_iOS.images', size=(20, 10), target=(10, 10))
            self.assertIs(result, sentinel.platform)
            native.assert_called_once_with(b'example', 10)
            shared.assert_not_called()

    def test_home_server_image_navigation_is_read_only_and_session_only(self):
        from mobile_build.tests.support.readers import RemoteClient
        from features.rclone.remote.mobile.readers import RemoteReaders
        class ServerClient(RemoteClient):
            package_records = [dict(package_name='Session network shares', remotes=['Photos'], saved=False)]
            def entries(self, remote, path=''):
                return [dict(path=name, directory=False, size=len(data)) for name, data in self.files.items()]
        with TemporaryDirectory() as directory:
            root = Path(directory)
            _, comic = make_books(root)
            with ZipFile(comic) as archive:
                data = archive.read(next(name for name in archive.namelist() if name.endswith('.png')))
            LogisticsMobile.storage_root = root / 'app'
            app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
            try:
                client = app.cloud_client = ServerClient()
                client.files = {'image2.png': data, 'image10.png': data}
                copies = RemoteReaders(client, 'Photos')
                self.assertTrue(app.loop.run_until_complete(app.open_crypt(copies=copies, key='image2.png')))
                owner = app.private_sessions.active
                self.assertEqual(owner.crypt_view._document_storage_status,
                                 'Home Server · 🕵️ Session-Only · (Read-Only)')
                self.assertEqual(owner.crypt_view._native_reader_title(), 'image2.png')
                app.loop.run_until_complete(owner.image_file_buttons[1].on_press())
                owner = app.private_sessions.active
                self.assertEqual(owner.crypt_reader.key, 'image10.png')
                self.assertTrue(owner.crypt_reader.read_only)
                self.assertFalse(owner.image_file_buttons[1].enabled)
                self.assertEqual(len(app.private_sessions.controllers), 1)
            finally:
                app.main_window.close()
                close_loop(app.loop)
                LogisticsMobile.storage_root = None


class UnboundedImageViewingTests(unittest.TestCase):
    """Mobile image viewing has no byte or megapixel cap; comic pages keep theirs."""

    @staticmethod
    def large_images():
        from io import BytesIO
        from PIL import Image
        wide = BytesIO()
        Image.new('RGB', (5000, 4000), 'navy').save(wide, format='PNG')  # 20 megapixels.
        heavy = BytesIO()
        Image.new('RGB', (64, 48), 'teal').save(heavy, format='PNG')
        # Bytes after IEND make a valid PNG larger than the former 8 MiB cap.
        return wide.getvalue(), heavy.getvalue() + bytes(9 * 1024 * 1024)

    def test_large_local_images_open_in_the_mobile_viewer(self):
        wide, heavy = self.large_images()
        with TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / 'images'
            folder.mkdir()
            (folder / 'wide.png').write_bytes(wide)
            (folder / 'heavy.png').write_bytes(heavy)
            LogisticsMobile.storage_root = root / 'app'
            app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
            try:
                provider = LocalFiles(folder)
                for name, size in (('wide.png', (5000, 4000)), ('heavy.png', (64, 48))):
                    with self.subTest(name=name):
                        self.assertTrue(app.loop.run_until_complete(open_provider_document(app, provider, name)))
                        owner = app.private_sessions.active
                        self.assertTrue(owner.crypt_reader.image_document)
                        self.assertEqual(owner.crypt_reader.key, name)
                        self.assertEqual(tuple(owner.crypt_image.image.size), size)
            finally:
                app.main_window.close()
                close_loop(app.loop)
                LogisticsMobile.storage_root = None

    def test_viewer_paths_accept_any_size_and_bounded_callers_keep_limits(self):
        from services.documents.raster.document import ImageReader
        from services.documents.raster.mobile.decoding import ANDROID_DRAW_PIXELS, sample_size, viewer_target
        from services.documents.raster.validation import image_dimensions
        from features.rclone.remote.policy import LocalCopyRequired, direct_kind
        from features.notes_library.files.previews import FilePreview
        wide, heavy = self.large_images()
        for data in (wide, heavy):
            with self.assertRaises(ValueError):
                image_dimensions(data)  # Comic, PDF and EPUB pages stay bounded.
        self.assertEqual(image_dimensions(wide, bounded=False), (5000, 4000))
        self.assertEqual(ImageReader('heavy.png', heavy, None).page(0), ('image', heavy))
        with self.assertRaises(LocalCopyRequired):
            direct_kind('photo.png', 64 * 1024 * 1024)  # Desktop streaming preview.
        self.assertEqual(direct_kind('photo.png', 64 * 1024 * 1024, image_limit=None), 'image')
        with TemporaryDirectory() as directory:
            Path(directory, 'wide.png').write_bytes(wide)
            provider = LocalFiles(Path(directory))
            with self.assertRaises(ValueError):
                FilePreview.open(provider, 'wide.png')
            preview = FilePreview.open(provider, 'wide.png', bounded_images=False)
            try:
                self.assertEqual((preview.image, preview.mime), (wide, 'image/png'))
            finally:
                preview.close()
        # Only Android's decoded copy is sampled to its 100 MB draw ceiling.
        self.assertEqual(viewer_target((20000, 15000), 'toga_iOS.images'), (20000, 15000))
        self.assertEqual(viewer_target((4000, 3000), 'toga_android.images'), (4000, 3000))
        for size in ((20000, 15000), (9000, 9000), (100000, 300)):
            with self.subTest(size=size):
                factor = sample_size(size, viewer_target(size, 'toga_android.images'))
                width, height = (-(-value // factor) for value in size)
                self.assertLessEqual(width * height, ANDROID_DRAW_PIXELS)
                self.assertGreater(width * height * 4, ANDROID_DRAW_PIXELS / 4)
