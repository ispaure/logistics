"""Confirmed managed-document deletion preserves cancellation and neighboring drafts."""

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
from unittest.mock import AsyncMock, patch

from mobile.app.application import LogisticsMobile
from mobile.hubs.recent_documents import RecentDocuments


class DocumentDeletionTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        LogisticsMobile.storage_root = Path(self.directory.name)
        self.app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
        self.app.show_documents()

    def tearDown(self):
        self.app.main_window.close()
        close_loop(self.app.loop)
        LogisticsMobile.storage_root = None
        self.directory.cleanup()

    def delete(self, owner, answer='delete'):
        with patch.object(self.app.main_window, 'dialog', new=AsyncMock(return_value=answer)) as dialog:
            result = self.app.loop.run_until_complete(self.app.request_delete_document(owner.session.id))
        return result, dialog

    def test_cancel_keeps_unsaved_document_and_recent_entry(self):
        app = self.app
        app.editor.value = 'Unsaved content'
        owner = app.editor_view
        result, dialog = self.delete(owner, 'cancel')
        self.assertFalse(result)
        self.assertIn('unsaved changes will be lost', dialog.call_args.args[0].message)
        self.assertIn(owner.session.id, app.workspace.sessions)
        self.assertEqual(app.store.open(owner.document.id).text, 'Unsaved content')
        self.assertIn(owner.document.id, [item['resource'] for item in app.recent_documents.items])

    def test_delete_removes_recovery_history_and_import_identity_keeps_neighbor(self):
        app = self.app
        app.new_document(extension='md')
        owner = app.editor_view
        app.editor.value = '# Unsaved'
        app.show_preview()
        self.assertIn('Delete document…', dict(owner.actions.actions))
        self.assertIn('Delete document…', dict(owner.preview_actions.actions))
        self.assertIn(owner.preview_actions_button, owner.preview_box._native_reader_buttons())
        from mobile.documents.resource_imports import ResourceImports
        app.resource_imports = ResourceImports(app.private_root)
        source = app.private_root / 'original.md'
        source.write_text('original')
        app.resource_imports.remember(source, 'managed-text', owner.document.id)
        app.new_document()
        neighbor = app.editor_view
        app.editor.value = 'Keep this draft'
        self.assertTrue(self.delete(owner)[0])
        self.assertNotIn(owner.session.id, app.workspace.sessions)
        self.assertFalse(app.store.path(owner.document.id, '.data').exists())
        self.assertFalse(app.store.path(owner.document.id, '.json').exists())
        self.assertNotIn(owner.document.id, [item['resource'] for item in RecentDocuments(app.private_root).items])
        self.assertIsNone(app.resource_imports.find(source))
        self.assertEqual(source.read_text(), 'original')
        self.assertIs(app.editor_view, neighbor)
        self.assertEqual(neighbor.document.text, 'Keep this draft')

    def test_empty_untitled_requires_confirmation_and_leaves_empty_workspace(self):
        owner = self.app.editor_view
        self.assertFalse(owner.document.modified)
        self.assertFalse(self.delete(owner, False)[0])
        self.assertTrue(self.delete(owner)[0])
        self.assertFalse(self.app.workspace.sessions)
        self.assertIsNone(self.app.current)
        self.assertEqual(self.app.store.documents(), ([], []))

    def test_failed_delete_keeps_open_buffer(self):
        owner = self.app.editor_view
        self.app.editor.value = 'Retain me'
        with patch.object(self.app.store, 'delete', side_effect=OSError('read-only')):
            self.assertFalse(self.delete(owner)[0])
        self.assertIn(owner.session.id, self.app.workspace.sessions)
        self.assertEqual(owner.document.text, 'Retain me')
        self.assertEqual(self.app.store.open(owner.document.id).text, 'Retain me')
        self.assertIn('read-only', owner.status.text)

    def test_delete_returns_to_refreshed_origin_before_background_inventory_finishes(self):
        app = self.app
        def texts(view):
            values = [getattr(view, 'text', None)]
            content = getattr(view, 'content', None)
            if content is not None:
                values.extend(texts(content))
            for child in view.children:
                values.extend(texts(child))
            return values
        for destination in ('home', 'documents'):
            with self.subTest(destination=destination):
                app.show_home() if destination == 'home' else app.show_documents_hub()
                app.new_document()
                owner = app.editor_view
                name = 'Delete from ' + destination + '.txt'
                owner.document.name = name
                app.store.checkpoint(owner.document)
                # Build the root while this document is present, then open its
                # reader over that retained root, as a Recent row would do.
                app.show_home() if destination == 'home' else app.show_documents_hub()
                if destination == 'documents':
                    app.document_view_buttons['Recent'].on_press()
                self.assertIn(name, texts(app.routes.roots[destination]))
                app.show_documents(resume=True)
                observed = []
                original = app.routes.render
                def render(target):
                    if not app.routes.screens[target] and target == destination:
                        observed.append(texts(app.routes.roots[target]))
                        self.assertNotIn(name, observed[-1])
                    return original(target)
                with patch.object(app.routes, 'render', side_effect=render):
                    self.assertTrue(self.delete(owner)[0])
                self.assertEqual(app.native_host.state.destination, destination)
                self.assertTrue(observed)
                self.assertTrue(all(name not in rows for rows in observed))
                self.assertNotIn(owner.document.id, [record.id for record in app.store.cached_summaries()])
                task = getattr(app, '_document_refresh_task', None)
                if task is not None:
                    app.loop.run_until_complete(task)

    def test_close_or_delete_from_other_tab_retires_hidden_editor_and_preview(self):
        app = self.app
        for destination, other in (('home', 'documents'), ('documents', 'home')):
            for preview in (False, True):
                for action in ('close', 'delete'):
                    with self.subTest(destination=destination, preview=preview, action=action):
                        app.show_home() if destination == 'home' else app.show_documents_hub()
                        origin = app.routes.body(destination)
                        app.new_document(extension='md' if preview else 'txt')
                        app.show_documents(resume=True, edit=not preview)
                        owner = app.editor_view
                        key = owner.session.id
                        self.assertEqual(app.visible_reader(), key)
                        app.routes.return_to(other)
                        self.assertIsNone(app.visible_reader())
                        if action == 'delete':
                            self.assertTrue(self.delete(owner)[0])
                        else:
                            self.assertTrue(app.request_close_session(key))
                        self.assertNotIn(key, app.workspace.sessions)
                        self.assertNotIn(key, app.text_views)
                        self.assertEqual(app.routes.screens[destination], [])
                        app.routes.return_to(destination)
                        self.assertIs(app.body, origin)
                        self.assertIsNone(app.visible_reader())
                        self.assertFalse(app._document_tabs_hidden)
                        self.assertEqual(app.store.path(owner.document.id, '.json').exists(), action == 'close')

    def test_deleting_current_document_resumes_neighbor_without_recreating_recovery(self):
        app = self.app
        neighbor = app.editor_view
        app.editor.value = 'Neighbor'
        app.new_document(extension='md')
        owner = app.editor_view
        app.editor.value = '# Delete me'
        app.show_preview()
        self.assertTrue(self.delete(owner)[0])
        self.assertIs(app.editor_view, neighbor)
        self.assertFalse(app.store.path(owner.document.id, '.json').exists())
        self.assertNotIn(owner.document.id, [item['resource'] for item in RecentDocuments(app.private_root).items])

    def test_new_window_while_confirming_blocks_deletion(self):
        app = self.app
        owner = app.editor_view
        hosts = dict(app.scene_manager.owners.hosts)
        async def open_window(dialog):
            app.scene_manager.owners.hosts['another-window'] = object()
            return 'delete'
        try:
            with patch.object(app.main_window, 'dialog', new=AsyncMock(side_effect=open_window)):
                self.assertFalse(app.loop.run_until_complete(app.request_delete_document(owner.session.id)))
            self.assertIn(owner.session.id, app.workspace.sessions)
            self.assertTrue(app.store.path(owner.document.id, '.json').exists())
            self.assertIn('other app windows', owner.status.text)
        finally:
            app.scene_manager.owners.hosts.clear()
            app.scene_manager.owners.hosts.update(hosts)

    def test_changed_owner_while_confirmation_open_is_not_deleted(self):
        app = self.app
        owner = app.editor_view
        async def close_while_confirming(dialog):
            app.close_session(owner.session.id)
            return 'delete'
        with patch.object(app.main_window, 'dialog', new=AsyncMock(side_effect=close_while_confirming)):
            self.assertFalse(app.loop.run_until_complete(app.request_delete_document(owner.session.id)))
        self.assertTrue(app.store.path(owner.document.id, '.json').exists())
