"""Python and Go share public synthetic protocol fixtures, without real credentials."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import base64
import ctypes
import json
from pathlib import Path
import unittest
from unittest.mock import Mock

from commonUtils.archives.zip_access import ArchivePasswordError
from features.rclone.remote.mobile.bridge_protocol import (
    ACTIONS, decode_envelope, mirror_info, mirror_progress, request_limit_bytes,
)
from features.rclone.remote.mobile.cloud_bridge import CloudClient, CredentialBusyError
from features.rclone.credentials.mobile.state import NativeCredentialState
from features.rclone.transfers.download_recovery import RestartRequired

BRIDGE = Path(__file__).resolve().parents[6] / 'mobile_build/rclone_bridge'


class BridgeProtocolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = json.loads((BRIDGE / 'protocol_contract.json').read_text(encoding='utf-8'))

    def test_action_names_match_the_shared_fixture(self):
        self.assertEqual(self.fixture['schema'], 1)
        self.assertEqual(ACTIONS, set(self.fixture['actions']))

    def test_shared_cases_preserve_wire_fields_and_decode_native_envelopes(self):
        errors = {
            'archive_password': ArchivePasswordError,
            'credentials_busy': CredentialBusyError,
            'download_range_unavailable': RestartRequired,
            'remote_file_not_found': FileNotFoundError,
        }
        for case in self.fixture['cases']:
            with self.subTest(case=case['name']):
                action = case['action']
                values = case['request'].copy()
                if case.get('setup') == 'credential_zip':
                    values['package'] = base64.b64encode((BRIDGE / values['package']).read_bytes()).decode('ascii')
                reply = self.fixture['replies'][case['reply']]
                client = CloudClient.__new__(CloudClient)
                client.credential_state = NativeCredentialState()
                client.publish_credentials = Mock()
                payload = ctypes.create_string_buffer(json.dumps(reply).encode('utf-8'))
                client.call, client.free = Mock(return_value=ctypes.addressof(payload)), Mock()

                if action not in ACTIONS:
                    with self.assertRaisesRegex(ValueError, 'Unsupported'):
                        client.request(action, **values)
                    client.call.assert_not_called()
                    client.free.assert_not_called()
                    continue
                if reply['ok']:
                    self.assertEqual(client.request(action, **values), reply.get('result'))
                else:
                    expected_error = errors[reply['error_code']] if 'error_code' in reply else ValueError
                    with self.assertRaises(expected_error) as raised:
                        client.request(action, **values)
                    self.assertIs(type(raised.exception), expected_error)

                client.call.assert_called_once()
                wire_action, wire_request = client.call.call_args.args
                self.assertEqual(wire_action, action.encode('ascii'))
                self.assertEqual(json.loads(wire_request), values)
                client.free.assert_called_once_with(ctypes.addressof(payload))
                if 'credential_state' in reply:
                    client.publish_credentials.assert_called_once_with(action, values, reply['credential_state'])
                else:
                    client.publish_credentials.assert_not_called()

    def test_mutating_credential_reply_can_fall_back_to_legacy_vault_info(self):
        reply = self.fixture['replies']['import']
        imported = reply['result']
        info = {key: value for key, value in reply['credential_state'].items() if key != 'epoch'}
        payloads = [ctypes.create_string_buffer(json.dumps(reply).encode('utf-8')) for reply in (
            {'ok': True, 'result': imported}, {'ok': True, 'result': info}
        )]
        client = CloudClient.__new__(CloudClient)
        client.credential_state = NativeCredentialState()
        client.call = Mock(side_effect=[ctypes.addressof(payload) for payload in payloads])
        client.free = Mock()
        client.publish_credentials = Mock()

        self.assertEqual(client.request('import', package_name='Contract.zip'), imported)
        self.assertEqual([call.args[0] for call in client.call.call_args_list], [b'import', b'vault_info'])
        self.assertEqual(client.free.call_count, 2)
        client.publish_credentials.assert_called_once_with('import', {'package_name': 'Contract.zip'}, info)

    def test_malformed_envelope_still_frees_the_native_response(self):
        for data in (b'[]', b'{"ok":1}', b'bad JSON'):
            client = CloudClient.__new__(CloudClient)
            payload = ctypes.create_string_buffer(data)
            client.call = Mock(return_value=ctypes.addressof(payload))
            client.free = Mock()
            with self.assertRaises(ValueError):
                client.request('vault_info')
            client.free.assert_called_once()

    def test_false_response_is_a_valid_envelope_and_unknown_actions_never_call_native(self):
        self.assertEqual(decode_envelope(b'{"ok":false,"error":"fixture"}')['error'], 'fixture')
        client = CloudClient.__new__(CloudClient)
        client.call = Mock()
        with self.assertRaisesRegex(ValueError, 'Unsupported'):
            client.request('not-an-action')
        client.call.assert_not_called()

    def test_busy_response_without_optional_error_text_is_typed_and_freed(self):
        client = CloudClient.__new__(CloudClient)
        payload = ctypes.create_string_buffer(b'{"ok":false,"error_code":"credentials_busy"}')
        client.call = Mock(return_value=ctypes.addressof(payload))
        client.free = Mock()
        with self.assertRaisesRegex(CredentialBusyError, 'Credentials are in use'):
            client.request('import')
        client.free.assert_called_once()

    def test_request_limits_match_shared_contract_including_intentional_native_differences(self):
        limits = self.fixture['request_limits']
        self.assertLessEqual(limits['overrides'].keys(), ACTIONS)
        for action in sorted(ACTIONS):
            with self.subTest(action=action):
                limit = limits['overrides'].get(action)
                expected = limits['default'] if limit is None else limit['python']
                self.assertEqual(request_limit_bytes(action), expected)
                if limit is not None:
                    self.assertEqual(bool(limit.get('difference')), limit['python'] != limit['native'])

    def test_typed_operations_refuse_malformed_results_at_the_boundary(self):
        for value in (None, {}, {'identity': 'a' * 64, 'cipher_identity': '', 'crypt': 1, 'prefix': ''}):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, 'mirror_info'):
                    mirror_info(Mock(request=Mock(return_value=value)), 'Remote', '')
        with self.assertRaisesRegex(ValueError, 'mirror_progress'):
            mirror_progress(Mock(request=Mock(return_value=dict(phase='Copying', done=True, total=2))), 'run')

    def test_active_progress_files_are_bounded_and_validate_names_and_counters(self):
        row = dict(name='Photos/Maples.jpg', bytes=128, size=1024)
        for rows in ([row] * 11, [dict(row, bytes=-1)], [dict(row, size=True)],
                     [dict(row, name=None)], [dict(row, name='é' * 2049)]):
            with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, 'mirror_progress'):
                mirror_progress(Mock(request=Mock(return_value=dict(phase='Transferring', done=128, total=1024, active_files=rows))), 'run')
        rows = [dict(row, name=f'Photos/Maples-{index}.jpg') for index in range(10)]
        result = mirror_progress(Mock(request=Mock(return_value=dict(phase='Transferring', done=128, total=1024, active_files=rows))), 'run')
        self.assertEqual(result['active_files'], rows)

    def test_malformed_success_result_frees_native_response_before_reporting_error(self):
        client = CloudClient.__new__(CloudClient)
        payload = ctypes.create_string_buffer(b'{"ok":true,"result":{"phase":"Copying","done":false,"total":3}}')
        client.call = Mock(return_value=ctypes.addressof(payload))
        client.free = Mock()
        with self.assertRaisesRegex(ValueError, 'mirror_progress'):
            client.request('mirror_progress', run='synthetic')
        client.free.assert_called_once()

    def test_credential_diagnostics_never_include_exception_text_or_secrets(self):
        from features.rclone.credentials.diagnostics import report_failure
        from unittest.mock import patch
        try:
            raise ValueError('synthetic-secret-token')
        except ValueError as error:
            with patch('commonUtils.runtime.diagnostics.log') as log:
                report_failure('restore saved credentials', error)
        text = str(log.call_args)
        self.assertIn('ValueError', text)
        self.assertIn('test_credential_diagnostics', text)
        self.assertNotIn('synthetic-secret-token', text)

    def test_diagnostic_sink_failure_cannot_replace_the_credential_error(self):
        from features.rclone.credentials.diagnostics import report_failure
        from unittest.mock import patch
        with patch('commonUtils.runtime.diagnostics.log', side_effect=OSError('log unavailable')):
            report_failure('restore saved credentials', ValueError('synthetic-secret-token'))
