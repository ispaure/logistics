"""Check credential refresh, Home control updates and metadata reuse."""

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
from features.rclone.credentials.mobile.presentation import CredentialWorkflow
"""Credential publication updates retained Home controls and uses published metadata."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, IsolatedAsyncioTestCase
from unittest.mock import Mock, patch

from features.rclone.remote.mobile.browser_view import CloudUI
from features.rclone.transfers.mobile.transfers_screen import MirrorUI
from mobile.app.application import LogisticsMobile
from mobile.documents.workspace import Session


class HomeCredentialRefreshTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        LogisticsMobile.storage_root = Path(directory.name)
        self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
        self.app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
        self.addCleanup(close_loop, self.app.loop)
        self.addCleanup(self.app.main_window.close)
        self.app.cloud_client = SimpleNamespace(package_records=(), cancel=Mock())
        self.source = dict(type='remote', remote='Cloud', identity='a' * 64, key='note.md')
        self.session = Session('recent', 'file-reference', 'reference', 'markdown', 'note.md')
        self.app.recent_documents.remember_file(self.session, self.source)
        self.app.refresh_hub('home')

    def test_unlock_and_lock_update_same_native_buttons_and_home_root(self):
        app = self.app
        root = app.home_content
        button = app.hub_controller()._home_recent_buttons[0]
        caption = button._source_caption
        self.assertEqual(caption._source_caption_state[0][-1][0], 'storage_crypt')
        app.cloud_client.package_records = (dict(package_name='Saved.zip', saved=True, remotes=['Cloud'], identities={'Cloud': 'a' * 64}, crypt_identities={}),)
        app.refresh_hub('home')
        self.assertIs(app.home_content, root)
        self.assertIs(app.hub_controller()._home_recent_buttons[0], button)
        self.assertIs(button._source_caption, caption)
        self.assertEqual(caption._source_caption_state[0][-1][0], 'storage_unlocked')
        app.cloud_client.package_records = ()
        app.refresh_hub('home')
        self.assertIs(app.home_content, root)
        self.assertEqual(caption._source_caption_state[0][-1][0], 'storage_crypt')

    def test_changed_history_and_notices_still_rebuild_home(self):
        app = self.app
        root = app.home_content
        self.session.title = 'renamed.md'
        app.recent_documents.remember_file(self.session, self.source)
        app.refresh_hub('home')
        self.assertIsNot(app.home_content, root)
        self.assertEqual(app.hub_controller()._home_recent_buttons[0].text, 'renamed.md')
        root = app.home_content
        app.workspace.error = 'Recovery needs attention'
        app.refresh_hub('home')
        self.assertIsNot(app.home_content, root)

    def test_unlock_action_changes_still_rebuild_home(self):
        root = self.app.home_content
        with patch.object(CloudUI, 'home_unlock_candidates', return_value=[('key', {})]):
            self.app.refresh_hub('home')
        self.assertIsNot(self.app.home_content, root)


class CredentialMetadataPreparationTests(TestCase):
    def test_local_discovery_uses_published_identity_without_bridge_call(self):
        with TemporaryDirectory() as directory:
            base = Path(directory)
            identity = 'a' * 64
            folder = base / identity
            folder.mkdir()
            (folder / 'encrypted.bin').write_bytes(b'ciphertext')
            client = SimpleNamespace(package_records=(dict(crypt_identities={'Secret': identity}),), request=Mock())
            app = SimpleNamespace(app=SimpleNamespace(feature_enabled=lambda name: name == 'rclone'),
                cloud_client=client, cloud_crypt_remotes={'Secret'}, private_root=base,
                rclone_ui=SimpleNamespace(visible_remotes=lambda names: names))
            roots = {}
            with patch('features.rclone.transfers.mobile.transfers_screen.collection_path', return_value=base):
                locations = MirrorUI.existing_crypt_locations(app, roots=roots)
            self.assertEqual(locations, {'Secret - Encrypted Copy': 'Secret'})
            self.assertEqual(roots, {'Secret - Encrypted Copy': ('Secret', identity)})
            client.request.assert_not_called()

    def test_unchanged_association_does_not_rewrite_preferences(self):
        association = dict(zip='Saved.zip', remotes=['Cloud'], session_only=False)
        preferences = SimpleNamespace(values={'remote_packages': json.dumps([association])}, save=Mock())
        app = SimpleNamespace(preferences=preferences)
        CredentialWorkflow(app).remember_credential_association('Saved.zip', ['Cloud'], session_only=False)
        preferences.save.assert_not_called()
        CredentialWorkflow(app).remember_credential_association('Saved.zip', ['Changed'], session_only=False)
        preferences.save.assert_called_once()

class PublishedCryptMetadataTests(TestCase):
    def test_crypt_names_use_published_metadata_without_threaded_bridge_query(self):
        import asyncio
        from unittest.mock import AsyncMock
        client = SimpleNamespace(package_records=(dict(crypt_identities={'Secret': 'a' * 64}),),
            crypt_remotes=Mock(side_effect=AssertionError('redundant bridge query')))
        app = SimpleNamespace(cloud_client=client, active_host=True, retained_packages=lambda: None,
            refresh_hub_crypt_locations=AsyncMock(), refresh_cloud_remote_help=Mock())
        asyncio.run(CredentialWorkflow(app)._load_crypt_remote_names())
        self.assertEqual(app.cloud_crypt_remotes, {'Secret'})
        client.crypt_remotes.assert_not_called()
        app.refresh_hub_crypt_locations.assert_awaited_once()


class CredentialFreshnessTests(IsolatedAsyncioTestCase):
    async def test_late_crypt_lookup_cannot_replace_new_generation_metadata(self):
        from unittest.mock import AsyncMock
        client = SimpleNamespace(generation=1, package_records=())
        def lookup():
            client.generation = 2
            return ['Obsolete']
        client.crypt_remotes = lookup
        app = SimpleNamespace(cloud_client=client, active_host=True, cloud_crypt_remotes={'Current'},
            retained_packages=Mock(), refresh_hub_crypt_locations=AsyncMock(), refresh_cloud_remote_help=Mock())
        self.assertFalse(await CredentialWorkflow(app)._load_crypt_remote_names())
        self.assertEqual(app.cloud_crypt_remotes, {'Current'})
        app.retained_packages.assert_not_called()
        app.refresh_cloud_remote_help.assert_not_called()

    async def test_restore_rechecks_generation_after_metadata_preparation(self):
        from unittest.mock import AsyncMock
        from features.rclone.credentials.loading import CredentialResult
        client = SimpleNamespace(generation=1)
        async def metadata():
            client.generation = 2
        app = SimpleNamespace(cloud_client=client, active_host=True, cloud_busy=False,
            set_cloud_busy=Mock(), _load_crypt_remote_names=metadata, set_loaded_remote_names=Mock(),
            _publish_restored_connections=Mock())
        result = CredentialResult('Original.zip', ('Original',), True, 1)
        with patch('features.rclone.credentials.mobile.presentation.native_service'), \
             patch('features.rclone.credentials.mobile.presentation.run_credentials', new=AsyncMock(return_value=result)):
            await CredentialWorkflow(app).restore_cloud(initial=True)
        app.set_loaded_remote_names.assert_not_called()
        app._publish_restored_connections.assert_not_called()
        app.set_cloud_busy.assert_called_once_with(False)

    async def test_late_restore_preserves_current_status_and_busy_owner(self):
        from unittest.mock import AsyncMock
        from features.rclone.credentials.loading import CredentialResult

        for change in ('host', 'client', 'generation'):
            for outcome in ('success', 'restore error', 'metadata error'):
                with self.subTest(change=change, outcome=outcome):
                    client = SimpleNamespace(generation=1)
                    app = SimpleNamespace(cloud_client=client, active_host=True, cloud_busy=True,
                        cloud_status=SimpleNamespace(value='Current'), set_cloud_busy=Mock(),
                        set_loaded_remote_names=Mock(), _publish_restored_connections=Mock())

                    def replace():
                        if change == 'host':
                            app.active_host = False
                        elif change == 'client':
                            app.cloud_client = SimpleNamespace(generation=2)
                        else:
                            client.generation += 1

                    async def restore(*args, **kwargs):
                        if outcome == 'restore error':
                            replace()
                            raise OSError('synthetic restore failure')
                        client.generation = 2
                        return CredentialResult('Saved.zip', ('Cloud',), True, 2)

                    async def metadata():
                        replace()
                        if outcome == 'metadata error':
                            raise OSError('synthetic metadata failure')

                    app._load_crypt_remote_names = AsyncMock(side_effect=metadata)
                    with patch('features.rclone.credentials.mobile.presentation.native_service'), \
                         patch('features.rclone.credentials.mobile.presentation.run_credentials', new=restore), \
                         patch('features.rclone.credentials.mobile.presentation.report_failure'):
                        await CredentialWorkflow(app).restore_cloud(initial=True)
                    self.assertEqual(app.cloud_status.value, 'Current')
                    self.assertEqual(app._cloud_restore_error, '')
                    app.set_loaded_remote_names.assert_not_called()
                    app._publish_restored_connections.assert_not_called()
                    if change == 'generation':
                        app.set_cloud_busy.assert_called_once_with(False)
                    else:
                        app.set_cloud_busy.assert_not_called()

    async def test_late_metadata_failure_preserves_current_folder_error(self):
        from unittest.mock import AsyncMock

        for stage in ('retain', 'hub'):
            for change in ('host', 'client', 'generation'):
                with self.subTest(stage=stage, change=change):
                    client = SimpleNamespace(generation=1, package_name='Saved.zip',
                        package_records=(dict(package_name='Saved.zip', crypt_identities={'Cloud': 'synthetic'},
                            document_cache_id='key'),))
                    cache = SimpleNamespace(items={'key': {'zip': 'Saved.zip'}}, update_crypt_remotes=Mock())
                    app = SimpleNamespace(cloud_client=client, active_host=True, folder_hub_error='Current',
                        retained_packages=lambda: cache if stage == 'retain' else None,
                        refresh_cloud_remote_help=Mock())

                    async def fail(*args, **kwargs):
                        if change == 'host':
                            app.active_host = False
                        elif change == 'client':
                            app.cloud_client = SimpleNamespace(generation=2)
                        else:
                            client.generation += 1
                        raise OSError('synthetic metadata failure')

                    app.refresh_hub_crypt_locations = fail if stage == 'hub' else AsyncMock()
                    with patch('features.rclone.credentials.mobile.presentation.native_service'), \
                         patch('features.rclone.credentials.mobile.presentation.run_credentials', new=fail):
                        self.assertFalse(await CredentialWorkflow(app)._load_crypt_remote_names())
                    self.assertEqual(app.folder_hub_error, 'Current')
                    app.refresh_cloud_remote_help.assert_not_called()

    async def test_import_rechecks_generation_before_preferences_or_retention(self):
        from unittest.mock import AsyncMock
        from features.rclone.credentials.loading import CredentialResult
        client = SimpleNamespace(generation=1)
        selected = SimpleNamespace(name='Original.zip')
        async def metadata(*, valid):
            self.assertTrue(valid())
            client.generation = 2
            self.assertFalse(valid())
        app = SimpleNamespace(cloud_client=client, active_host=True, cloud_busy=False,
            navigation_generation=1,
            cloud_password=SimpleNamespace(value='synthetic'), cloud_remember=SimpleNamespace(value=False),
            cloud_import_message=SimpleNamespace(text=''), set_cloud_busy=Mock(),
            clear_private_reader=lambda: True, clear_private_catalog=Mock(), retained_packages=Mock(),
            cloud_status=SimpleNamespace(value=''))
        # Publishing flushes the document lists' pending writes first.
        lists = SimpleNamespace(flush_writes=Mock())
        app.app = SimpleNamespace(credential_document_lists=lists)
        workflow = CredentialWorkflow(app)
        workflow.state.cloud_pending_zip = selected
        workflow._load_crypt_remote_names = metadata
        workflow.remember_loaded_packages = Mock()
        result = CredentialResult('Original.zip', ('Original',), False, 1)
        with patch('features.rclone.credentials.mobile.workflow.native_service'), \
             patch('features.rclone.credentials.mobile.workflow.run_credentials', new=AsyncMock(return_value=result)):
            await workflow.import_cloud_package()
        workflow.remember_loaded_packages.assert_not_called()
        # Only the read of the package's saved state before loading; nothing is retained after.
        app.retained_packages.assert_called_once_with()
        lists.flush_writes.assert_called_once_with()
        self.assertNotIn('Import failed', app.cloud_status.value)
        self.assertIs(workflow.state.cloud_pending_zip, selected)
        self.assertEqual(app.cloud_password.value, '')
        app.set_cloud_busy.assert_called_with(False, refresh_credentials=False)


class RetainedCredentialWorkflowTests(IsolatedAsyncioTestCase):
    async def test_wrong_package_refreshes_loaded_remotes_without_resuming_connection(self):
        from unittest.mock import AsyncMock
        from features.rclone.credentials.loading import CredentialResult
        from features.rclone.credentials.mobile.loading import NativeCredentialLoad
        from features.rclone.credentials.mobile.workflow import CredentialLoadWorkflow
        client = SimpleNamespace(generation=2)
        view = Mock()
        view.current.return_value = True
        view.refresh_kinds = AsyncMock()
        workflow = CredentialLoadWorkflow(view)
        workflow.load = AsyncMock(return_value=CredentialResult('Other.zip', ('Other',), False, 2))
        with self.assertRaisesRegex(ValueError, 'does not match'):
            await workflow.unlock(client, NativeCredentialLoad(None, None, False), 'synthetic',
                                  package='Other.zip', navigation=1, generation=1, remote='Expected')
        view.remotes_loaded.assert_called_once_with(['Other'])
        view.loaded.assert_not_called()
