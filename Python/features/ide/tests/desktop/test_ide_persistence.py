"""IDE v1 migration, selective admission and multi-window round trips."""

from copy import deepcopy
import json
from pathlib import Path
from unittest.mock import patch

from commonUtils.testing.stages import TestStage
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from features.ide.desktop.page import IDEPage
from features.ide.projects.registrations import Project, ProjectStore

TEST_STAGE = TestStage.REGRESSION


class PersistenceTests(QtTestCase):
    def setUp(self):
        self.app = qt.QApplication.instance() or qt.QApplication([])
        self.directory = self.temporary_directory()
        self.root = Path(self.directory.name).resolve()
        self.path = self.root / 'workspace.json'

    def ready(self, page):
        self.wait_until(lambda: all(not view.worker and not view.queue and not view.disk_pending
                                    for view in page.views), message='Project reads are pending')
        self.app.processEvents()

    def page(self):
        page = IDEPage(store_path=self.path)
        page.resize(1500, 720)
        page.show()
        self.addCleanup(page.close)
        self.ready(page)
        return page

    def add(self, page, name):
        project = Project(name, str(self.root), autosave='off')
        page.store.projects[project.id] = project
        view = page.open_project(project)
        self.ready(page)
        return view

    def test_multi_window_roundtrip_and_opt_out(self):
        page = self.page()
        left, right, detached = [self.add(page, name) for name in ('first', 'second', 'third')]
        workspace = page.workspace
        self.assertTrue(workspace.adopt(page.dock_for(right), anchor=page.dock_for(left), placement='right'))
        window = workspace.detach_dock(page.dock_for(detached))
        path = self.root / 'sample.py'
        path.write_text('0123456789\n' * 800)
        detached.open_path(path)
        self.ready(page)
        detached.split_right()
        self.ready(page)
        one, two = (group.currentWidget() for group in detached.groups)
        for doc, start, end, scroll in ((one, 80, 40, 15), (two, 310, 360, 130)):
            cursor = doc.textCursor()
            cursor.setPosition(start)
            cursor.setPosition(end, cursor.MoveMode.KeepAnchor)
            doc.setTextCursor(cursor)
            doc.verticalScrollBar().setValue(scroll)
        detached.editors.setSizes([250, 450])
        workspace.resizeDocks([page.dock_for(left), page.dock_for(right)], [600, 900], qt.Qt.Orientation.Horizontal)
        self.ready(page)
        self.assertTrue(page.persist())
        original = json.loads(self.path.read_bytes())
        self.assertEqual(original['version'], 2)
        self.assertNotIn(str(path), json.dumps(original['topology']))
        self.assertNotIn(str(path), json.dumps(detached.project.layout['topology']))
        self.assertEqual(len(original['topology']['windows']), 2)
        self.assertTrue(page.prepare_close())
        if window.isVisible():
            window.hide()
        page.close()
        # The original screen has disconnected, and its former work area was
        # on the opposite side of the primary display at a different scale.
        checkpoint = json.loads(self.path.read_bytes())
        placement = checkpoint['topology']['windows'][1]['placement']
        placement.update(screen='f'*32, available=[-3200, 0, 3200, 1800],
                         frame=[-4200, 640, 3200, 1800], dpi=192)
        self.path.write_text(json.dumps(checkpoint))
        restored = self.page()
        self.assertEqual(len(restored.workspace.detached_windows), 1)
        reopened_window = restored.workspace.detached_windows[0]
        self.assertTrue(reopened_window.screen().availableGeometry().contains(reopened_window.frameGeometry().center()))
        recovered = restored.workspace.detached_windows[0].workspace.active_view
        self.assertEqual(recovered.project.name, 'third')
        self.assertEqual(len(recovered.groups), 2)
        for group, expected in zip(recovered.groups, ((80, 40, 15), (310, 360, 130))):
            doc = group.currentWidget()
            self.assertEqual((doc.textCursor().anchor(), doc.textCursor().position(), doc.verticalScrollBar().value()), expected)
        self.assertIs(recovered.active_group, recovered.groups[1])
        self.assertIs(recovered.groups[0].currentWidget().buffer, recovered.groups[1].currentWidget().buffer)
        widths = recovered.editors.sizes()
        previous = detached.project.layout['editors']
        target = previous[0] * sum(widths) / sum(previous)
        target = max(recovered.groups[0].minimumWidth(), min(target, sum(widths) - recovered.groups[1].minimumWidth()))
        self.assertAlmostEqual(widths[0]/sum(widths), target/sum(widths), delta=.06)
        primary = restored.workspace
        self.assertEqual(len(primary.docks), 2)
        self.assertFalse(primary.tabifiedDockWidgets(primary.docks[0]))
        self.assertTrue(restored.persist())
        outer = restored.store.topology['windows'][0]['tree']['sizes']
        old = original['topology']['windows'][0]['tree']['sizes']
        self.assertAlmostEqual(outer[0]/sum(outer), old[0]/sum(old), delta=.06)
        action = next(action for action in recovered.menus['Project'].actions() if 'Restore Detached' in action.text())
        action.trigger()
        self.assertFalse(restored.store.restore_detached)
        self.assertTrue(restored.prepare_close())
        restored.close()
        merged = self.page()
        self.assertEqual(len(merged.workspace.detached_windows), 0)
        self.assertCountEqual([view.project.name for view in merged.views], ('first', 'second', 'third'))
        self.assertTrue(merged.prepare_close())

    def test_v1_pending_missing_and_cancelled_restore(self):
        source = self.root / 'source.py'
        source.write_bytes(b'\xff\xfe\x01')
        missing = self.root / 'absent.py'
        records = [dict(path=str(path), cursor=12, scroll=5) for path in (source, missing)]
        payload = dict(version=1, projects=[dict(name='legacy', id='legacy id', root_path=str(self.root),
                       layout=dict(groups=[dict(files=records)]))], open_ids=['legacy id'], active_id='legacy id')
        self.path.write_text(json.dumps(payload))
        with patch.object(qt.QInputDialog, 'getItem', return_value=('', False)):
            page = IDEPage(store_path=self.path)
            self.addCleanup(page.close)
            self.assertTrue(page.views[0].restoring)
            self.assertTrue(page.persist())
            self.assertEqual(ProjectStore(self.path).projects['legacy id'].layout, payload['projects'][0]['layout'])
            self.ready(page)
        self.assertTrue(page.persist())
        project = ProjectStore(self.path).projects['legacy id']
        self.assertCountEqual(project.layout['unavailable'], [dict(record, group=0) for record in records])
        self.assertTrue(page.prepare_close())
        page.close()
        original = self.path.read_bytes()
        with patch.object(IDEPage, 'open_project', return_value=None):
            cancelled = IDEPage(store_path=self.path)
            self.assertFalse(cancelled.persist())
            self.assertEqual(self.path.read_bytes(), original)
            cancelled.close()

    def test_migration_keeps_records_beyond_one_launch_probe_limit(self):
        missing = [dict(path=str(self.root / f'missing-{i}'), group=0, cursor=i) for i in range(1501)]
        files = [dict(path=str(self.root / f'file-{i}'), group=0, cursor=i) for i in range(501)]
        project = Project('offline', str(self.root), layout=dict(unavailable=missing, groups=[dict(files=files)]))
        store = ProjectStore(self.path)
        store.projects[project.id] = project
        store.open_ids = [project.id]
        store.save()
        page = self.page()
        self.assertTrue(page.persist())
        restored = ProjectStore(self.path).projects[project.id].layout
        self.assertCountEqual(restored['unavailable'], missing + files)
        self.assertTrue(page.prepare_close())

    def test_encoding_retry_finishes_before_selection_and_scroll(self):
        source = self.root / 'legacy.py'
        source.write_bytes(('café = 42\n' * 500).encode('cp1252'))
        record = dict(path=str(source), cursor=160, anchor=120, scroll=80)
        project = Project('encoding', str(self.root), layout=dict(groups=[dict(files=[record])]))
        store = ProjectStore(self.path)
        store.projects[project.id] = project
        store.open_ids = [project.id]
        store.save()
        with patch.object(qt.QInputDialog, 'getItem', return_value=('cp1252', True)) as choose:
            page = self.page()
            choose.assert_called_once()
        doc = page.views[0].current
        self.assertEqual((doc.textCursor().anchor(), doc.textCursor().position()), (120, 160))
        self.assertEqual(doc.verticalScrollBar().value(), 80)
        self.assertTrue(page.prepare_close())

    def test_equal_layout_skips_publication_but_checks_for_conflicts(self):
        from features.ide.projects import registrations

        page = self.page()
        self.add(page, 'project')
        self.assertTrue(page.persist())
        store = ProjectStore(self.path)
        original = self.path.read_bytes()
        with patch.object(registrations, 'atomic_write_bytes') as write:
            store.save()
            write.assert_not_called()
        self.assertEqual(self.path.read_bytes(), original)
        self.path.write_bytes(original + b'\n')
        with self.assertRaisesRegex(OSError, 'changed in another instance'):
            store.save()
        self.assertEqual(self.path.read_bytes(), original + b'\n')
        self.path.write_bytes(original)

    def test_rejected_v2_preserves_original_and_stale_writer_cannot_replace(self):
        page = self.page()
        view = self.add(page, 'project')
        self.assertTrue(page.persist())
        from commonUtils.persistence.locking import file_lock
        stale = ProjectStore(self.path)
        with file_lock(self.path.with_name(self.path.name + '.lock')) as held:
            self.assertTrue(held)
            with self.assertRaisesRegex(OSError, 'Another instance'):
                stale.save()
            self.assertEqual(self.path.read_bytes(), stale.original)
        page.set_restore_detached(False)
        self.assertTrue(page.persist())
        latest = self.path.read_bytes()
        with self.assertRaises(OSError):
            stale.save()
        self.assertEqual(self.path.read_bytes(), latest)
        self.assertTrue(page.prepare_close())
        page.close()
        good = json.loads(latest)
        for change in ('version', 'nested', 'unavailable', 'unregistered', 'opt-out'):
            data = deepcopy(good)
            if change == 'version':
                data['topology']['version'] += 1
            elif change == 'nested':
                data['projects'][0]['layout']['topology']['version'] += 1
            elif change == 'unavailable':
                data['projects'][0]['layout']['unavailable'] = {'path': 'missing'}
            elif change == 'unregistered':
                data['open_ids'].remove(view.project.id)
            else:
                data['restore_detached'] = 'yes'
            original = json.dumps(data).encode()
            self.path.write_bytes(original)
            store = ProjectStore(self.path)
            self.assertFalse(store.projects)
            with self.assertRaises(ValueError):
                store.save()
            self.assertEqual(self.path.read_bytes(), original)
