"""Check the Google Play destination and the reviewed bundle upload alongside Firebase."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from commonUtils.runtime.streams import file_sha256
from logistics_build import distribute_prepared
from mobile_build.deployment import play_deploy


class PlayDeployTests(unittest.TestCase):
    def test_destination_is_the_configured_package_and_track(self):
        target, notes = play_deploy.destination()
        self.assertEqual(target, {'package_name': play_deploy.android.BUNDLE, 'track': 'internal'})
        self.assertIsInstance(notes, str)

    def test_destination_refuses_a_package_other_than_the_android_build(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'play-distribution.json').write_text(json.dumps({'package_name': 'other.app', 'track': 'internal'}))
            with patch.object(play_deploy, 'ROOT', root), self.assertRaisesRegex(ValueError, 'does not match'):
                play_deploy.destination()

    def test_firebase_companion_refuses_other_source_or_provider(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'payload').mkdir()
            (root / 'payload/source.json').write_text(json.dumps({'fingerprint': 'a'}))
            report = root / 'firebase.json'
            for record, message in ((dict(provider='TestFlight', bundle_id=play_deploy.android.BUNDLE), 'Firebase'),
                                    (dict(provider='Firebase', bundle_id=play_deploy.android.BUNDLE,
                                          source={'fingerprint': 'b'}, build=7, version='1'), 'different source')):
                report.write_text(json.dumps(record))
                with self.subTest(message=message), patch.object(play_deploy, 'ROOT', root), \
                        self.assertRaisesRegex(ValueError, message):
                    play_deploy.from_firebase(report)

    def test_journey_companion_drops_explicit_version_code(self):
        from logistics_build.manager_journeys import _without_version
        self.assertEqual(_without_version(('py', '-m', 'x', '--build-only', '--version-code', '9')),
                         ('py', '-m', 'x', '--build-only'))

    def reviewed_report(self, root, *, changed=False):
        bundle = root / 'Logistics-play.aab'
        bundle.write_bytes(b'bundle')
        (root / 'release-notes.txt').write_text('Try the inbox\n')
        report = root / 'prepared.json'
        report.write_text(json.dumps(dict(provider='Google Play', aab=str(bundle), aab_sha256=file_sha256(bundle),
                                          destination={'package_name': play_deploy.android.BUNDLE, 'track': 'internal'})))
        if changed:
            bundle.write_bytes(b'changed after review')
        approved = json.dumps([dict(original_path=str(report.resolve()), sha256=file_sha256(report))])
        return report, {'BUILD_MANAGER_APPROVED_PLAN': 'plan', 'BUILD_MANAGER_APPROVED_ARTIFACTS': approved}

    def test_reviewed_bundle_uploads_to_its_track_with_release_notes(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            report, environment = self.reviewed_report(root)
            client = Mock()
            client.upload.return_value = {'versionCode': 7, 'status': 'completed'}
            play = Mock(PlayClient=Mock(return_value=client))
            with patch.dict('os.environ', environment), \
                    patch('mobile_build.deployment.play_client.google_play', return_value=play), \
                    patch.object(play_deploy, 'service_account', return_value={}):
                receipt = distribute_prepared.distribute(report, root / 'receipt.json')
            client.upload.assert_called_once_with(root / 'Logistics-play.aab', notes='Try the inbox', track='internal')
            self.assertEqual((receipt['provider'], receipt['status'], receipt['remote']['versionCode']),
                             ('Google Play', 'completed', 7))

    def test_changed_bundle_is_refused_before_any_attempt(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            report, environment = self.reviewed_report(root, changed=True)
            with patch.dict('os.environ', environment), self.assertRaisesRegex(ValueError, 'Reviewed bundle changed'):
                distribute_prepared.distribute(report, root / 'receipt.json')
            self.assertFalse((root / 'receipt.attempt.json').exists())


if __name__ == '__main__':
    unittest.main()
