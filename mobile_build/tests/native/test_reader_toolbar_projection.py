"""Keep native menu interactions alive across unchanged layout projections."""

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

from mobile.documents.workspace_navigation import sync_reader_toolbar


class ReaderToolbarProjectionTests(unittest.TestCase):
    def test_reflow_retains_groups_but_changed_menu_and_enabled_state_refresh(self):
        menu, image = NS(ptr=NS(value=201)), NS(ptr=NS(value=202))
        native = NS(menu=menu, imageForState=lambda state: image)
        button = NS(enabled=True, text='', accessible_name='Document actions',
                    control_icon='more', _impl=NS(native=native), _ios_action_item=object())
        controller = NS(ptr=NS(value=101), navigationItem=NS(title='Reader', titleView=None))
        app = NS(refresh_reader_exit=Mock(), routes=NS(apple=True), main_window=object(),
                 native_host=NS(state=NS(destination='documents'),
                                adapter=NS(content_controller=lambda destination: controller)))
        view = NS(_native_reader_buttons=lambda: [button], _native_reader_toolbar=object(),
                  _native_reader_title='Reader', _reader_close_button=button)
        with patch('mobile.documents.workspace_navigation.detach'), \
                patch('mobile.reading.reader_chrome.reader_buttons', return_value=[button]), \
                patch('mobile.platform.ios.toolbar.vertical_edge', return_value=0), \
                patch('mobile.platform.ios.toolbar.system_occlusions', return_value=()) as occlusions, \
                patch('mobile.platform.ios.toolbar.mount_leading') as leading, \
                patch('mobile.platform.ios.toolbar.mount_actions') as mount:
            sync_reader_toolbar(app, view)
            sync_reader_toolbar(app, view)
            self.assertEqual(mount.call_count, 1)
            self.assertEqual(leading.call_count, 1)
            native.menu = NS(ptr=NS(value=203))
            sync_reader_toolbar(app, view)
            self.assertEqual(mount.call_count, 2)
            button.enabled = False
            sync_reader_toolbar(app, view)
            self.assertEqual(mount.call_count, 3)
            occlusions.return_value = ((867, 0, 84, 212),)
            sync_reader_toolbar(app, view)
            self.assertEqual(mount.call_count, 4)
            self.assertEqual(leading.call_count, 4)
            sync_reader_toolbar(app, view)
            self.assertEqual(mount.call_count, 4)
            self.assertEqual(leading.call_count, 4)


if __name__ == '__main__':
    unittest.main()
