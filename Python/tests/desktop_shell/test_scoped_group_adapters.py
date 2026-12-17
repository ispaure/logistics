"""Run the same confined-layout operations through the IDE and Notes adapters."""

from pathlib import Path
from unittest.mock import patch

from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.testing.stages import TestStage
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from features.ide.desktop.workspace import ProjectWorkspace
from features.ide.projects.registrations import Project
from features.notes_library.browser.desktop.tabs import TabbedNotesLibrary

TEST_STAGE = TestStage.REGRESSION


class ScopedGroupAdapterTests(QtTestCase):
    def test_layout_selection_and_publication(self):
        app = qt.QApplication.instance() or qt.QApplication([])
        for feature in ('ide', 'notes'):
            with self.subTest(feature=feature), self.temporary_directory() as directory:
                root = Path(directory)
                names = [name + ('.py' if feature == 'ide' else '.md') for name in 'abcd']
                for name in names:
                    (root / name).write_text('a line\n' * 300)
                if feature == 'ide':
                    owner = ProjectWorkspace(Project('Scoped', directory, autosave='off'))
                    host = owner
                    move = host.drop_editor
                    close = host.close_document
                else:
                    (root / '.obsidian').mkdir()
                    owner = TabbedNotesLibrary(lambda: LocalFiles(root), 'Scoped')
                    host = owner.document_tabs
                    move = host.move
                    close = host.close_tab
                owner.resize(1800, 720)
                owner.show()
                try:
                    if feature == 'notes':
                        self.wait_until(lambda: not owner.progress.busy)
                    views = []
                    for name in names:
                        if feature == 'ide':
                            owner.open_path(root / name)
                            self.wait_until(lambda: not owner.worker and not owner.queue)
                        else:
                            child = owner.open_note(name, new_tab=True)
                            self.wait_until(lambda: child.index >= 0 and not child.progress.busy)
                        views.append(host.current)
                    app.processEvents()
                    publications = []

                    def record(*args, **kwargs):
                        publications.append((host.active_group, host.current, tuple(host.groups)))
                    if feature == 'ide':
                        owner.changed.connect(record)
                    else:
                        activate = owner.activate_document

                        def record_document(*args, **kwargs):
                            record()
                            return activate(*args, **kwargs)
                        self.enterContext(patch.object(owner, 'activate_document', side_effect=record_document))

                    self.check_moves(feature, owner, host, move, views, names, publications, app)
                    for view in views:
                        self.assertTrue(close(view))
                    self.assertEqual(len(host.groups), 1)
                    self.assertIsNone(host.current)
                    if feature == 'notes':
                        self.assertIs(host.currentWidget(), owner.welcome)
                        child = owner.open_note(names[1], new_tab=True)
                        self.wait_until(lambda: child.index >= 0 and not child.progress.busy)
                    else:
                        owner.open_path(root / names[1])
                        self.wait_until(lambda: not owner.worker and not owner.queue)
                    self.assertIsNotNone(host.current)
                    self.assertEqual(len(host.groups), 1)
                finally:
                    owner.close()

    def check_moves(self, feature, owner, host, move, views, names, publications, app):
        a, b, c, d = views
        controller = host.group_controller
        splitter = controller.splitter
        first = host.active_group
        self.assertIs(first.currentWidget(), d)
        self.assertTrue(move(a, first, 'tabs', 2))
        self.assertEqual([first.widget(i) for i in range(4)], [b, c, a, d])
        self.assertEqual(publications, [(first, d, (first,))])
        publications.clear()
        self.assertFalse(move(a, first, 'tabs', 2))
        self.assertFalse(move(a, first, 'invalid', 1))
        foreign = qt.QTabWidget()
        self.assertFalse(move(a, foreign, 'tabs', 1))
        if feature == 'notes':
            self.assertIsNone(owner.open_note(names[0], new_tab=True, group=foreign, position=0))
            self.assertEqual(foreign.count(), 0)
        self.assertEqual(publications, [])
        self.assertTrue(move(a, first, 'tabs', 0))
        self.assertEqual([first.widget(i) for i in range(4)], views)
        self.assertIs(first.currentWidget(), d)
        self.assertTrue(move(c, first, 'right'))
        right = host.active_group
        splitter.setSizes([splitter.width(), right.minimumWidth()])
        self.assertFalse(move(b, right, 'left'))
        splitter.setSizes([1000, 400])
        app.processEvents()
        before = splitter.sizes()
        publications.clear()
        self.assertTrue(move(b, first, 'left'))
        left = host.active_group
        self.assertEqual(publications, [(left, b, (left, first, right))])
        sizes = splitter.sizes()
        self.assertEqual(sizes[2], before[1])
        self.assertEqual(sum(sizes[:2]) + splitter.handleWidth(), before[0])
        self.assertLessEqual(abs(sizes[0] - sizes[1]), 1)
        self.assertIs(first.currentWidget(), d)
        publications.clear()
        self.assertFalse(move(a, right, 'left'))
        self.assertTrue(move(b, right, 'right'))
        self.assertEqual(host.groups, [first, right, left])
        self.assertEqual(splitter.sizes(), [sizes[1], sizes[2], sizes[0]])
        self.assertEqual(publications, [(left, b, (first, right, left))])
        publications.clear()
        self.assertFalse(move(b, right, 'right'))
        self.assertFalse(move(b, left, 'left'))
        self.assertEqual(publications, [])
        self.assertTrue(controller.merge(left))
        self.assertIs(right.currentWidget(), c)
        self.assertEqual([right.widget(i) for i in range(2)], [c, b])
        self.assertEqual(splitter.sizes(), [sizes[1], sizes[2] + sizes[0] + splitter.handleWidth()])
        self.assertEqual(publications, [(right, c, (first, right))])
        self.assertTrue(move(b, first, 'tabs', 1))
        self.assertEqual([first.widget(i) for i in range(3)], [a, b, d])
        self.assertIs(first.currentWidget(), b)
        self.assertIs(right.currentWidget(), c)
        if feature == 'notes':
            self.assertEqual(host.documents[b]['group'], first)
            self.assertEqual(owner.history, b.history)
            self.assertFalse(b.operation_footer.isHidden())
            self.assertTrue(c.operation_footer.isHidden())
