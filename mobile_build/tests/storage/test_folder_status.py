"""Folder identity is independent of listing, download and failure messages."""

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
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from mobile.app.application import LogisticsMobile
from mobile.files.browser.file_browser import FileBrowser
from mobile.ui.control_icons import icon_button


class FolderStatusTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        LogisticsMobile.storage_root = Path(directory.name)
        self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
        self.app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
        self.addCleanup(close_loop, self.app.loop)
        self.addCleanup(self.app.main_window.close)

    def test_operations_update_only_the_smaller_line_below_the_folder(self):
        browser = FileBrowser()
        self.addCleanup(browser.stop)
        status = browser.status_label('')
        header = browser.location_header(status, icon_button('up', 'Parent folder'))
        header.update('Books/Fiction')
        for message in ('Loading folder contents…', 'Downloading chapter.epub · 1.2 MiB',
                        'Displaying 8 items', 'Download failed: connection interrupted', ''):
            status.value = message
            self.assertEqual(header.folder_name.value, 'Fiction')
            self.assertEqual(header.status.value, message)
            self.assertEqual(header.caption.children, [header.folder_name, status] if message else [header.folder_name, header.storage_identity])
            self.assertLess(status.style.font_size, header.folder_name.style.font_size)
            self.assertEqual(status.style.height, 'none')
        self.assertEqual(header.folder_name.style.font_size, 18)
        self.assertEqual(header.folder_name.style.font_weight, 'normal')
        self.assertFalse(header.folder_name._impl._surface_eink_outlined)
        self.assertFalse(status._impl._surface_eink_outlined)
        status.value = 'Opening folder…'
        self.assertEqual(header.caption.children, [header.folder_name, status])

    def test_remote_and_local_roots_keep_their_storage_name(self):
        browser = FileBrowser()
        self.addCleanup(browser.stop)
        status = browser.status_label('Listing…')
        header = browser.location_header(status, icon_button('up', 'Parent folder'))
        for name, remote in (('Local files', False), ('My remote', True)):
            header.update('', remote=remote, name=name)
            status.value = 'Downloading…'
            self.assertEqual(header.folder_name.value, name)
            self.assertEqual(header.parent_button.control_icon, 'back')
