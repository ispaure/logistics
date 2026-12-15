"""Settings › Accounts & connections pages."""

import unittest
from unittest.mock import Mock, patch

from commonUtils.ui import pyside as qt
from desktop.settings.accounts import RemarkablePanel, ServersPanel
from commonUtils.testing.stages import TestStage
TEST_STAGE = TestStage.REGRESSION


class AccountsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = qt.QApplication.instance() or qt.QApplication([])

    def test_remarkable_saves_valid_address_to_personal_layer(self):
        store = Mock()
        store.overrides.return_value = {}
        with patch('features.notebooks.config.settings.remarkable_endpoint', return_value=('10.11.99.1', 22)), \
                patch('desktop.settings.accounts.remarkable_endpoint', return_value=('10.11.99.1', 22)), \
                patch('feature_registry.settings.settings_store', return_value=store):
            panel = RemarkablePanel(); self.addCleanup(panel.deleteLater)
            self.assertFalse(panel.save_button.isEnabled())
            panel.address.setText('bad host!')
            panel.save()
            store.save.assert_not_called()
            self.assertIn('IP address', panel.status.text())
            panel.address.setText('192.168.1.40')
            panel.port.setValue(2222)
            panel.save()
            store.save.assert_called_once_with(
                {('reMarkable', 'address'): '192.168.1.40', ('reMarkable', 'port'): '2222'}, scope='personal')
            # ↶ beside each field removes only that saved value.
            store.overrides.return_value = {('reMarkable', 'address'): '192.168.1.40'}
            panel.refresh()
            address_reset, port_reset = panel.resets
            self.assertTrue(address_reset.isEnabled())
            self.assertFalse(port_reset.isEnabled(), 'the port still follows the USB default')
            self.assertEqual(address_reset.accessibleName(), 'Reset Tablet address to default')
            address_reset.click()
            store.save.assert_called_with({('reMarkable', 'address'): None}, scope='personal')

    def test_endpoint_defaults_to_usb_address(self):
        from features.notebooks.config.settings import remarkable_endpoint
        with patch('commonUtils.configuration.settings.get_setting', side_effect=lambda s, k, d, **kw: d):
            self.assertEqual(remarkable_endpoint(), ('10.11.99.1', 22))

    def test_servers_list_reflects_records_and_actions(self):
        connected = Mock(connected=True, encrypted=b'x'); connected.name = 'NAS'
        saved = Mock(connected=False, encrypted=b'x'); saved.name = 'Mac'
        with patch('features.rclone.smb.desktop_servers.records', return_value=[saved, connected]):
            panel = ServersPanel(); self.addCleanup(panel.deleteLater)
            self.assertEqual(panel.list.topLevelItemCount(), 2)
            self.assertTrue(panel.empty.isHidden())
            panel.list.setCurrentItem(panel.list.topLevelItem(0))
            self.assertTrue(panel.connect_button.isEnabled())
            self.assertFalse(panel.lock_button.isEnabled())
            self.assertEqual(panel.list.topLevelItem(0).text(1), 'Not connected · credentials saved')
        with patch('features.rclone.smb.desktop_servers.records', return_value=[]):
            panel.refresh()
            self.assertFalse(panel.empty.isHidden())
            self.assertFalse(panel.forget_button.isEnabled())


if __name__ == '__main__':
    unittest.main()
