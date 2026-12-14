"""Offscreen Qt tests with real repositories and asynchronous UI lifecycle."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from unittest.mock import patch

from commonUtils.ui import pyside as qt
from commonUtils.tests.qt_test_case import QtTestCase


from features.git.tests.desktop.fixtures import GitUIFixture


class GitUIOperationsTests(GitUIFixture, QtTestCase):
    def test_subtree_help_exit_129_still_opens_dialog(self):
        self.commit_fixture(); self.open()
        with patch('features.git.repository.desktop.tools.FormDialog.submitted', return_value=False) as accepted:
            self.page.repository_tools.subtree_dialog(); self.wait()
            if 'unavailable' in self.page.status.text(): self.skipTest('git subtree not installed')
            accepted.assert_called_once()

    def test_edit_remote_reads_and_prefills_current_url(self):
        self.repo.remote_add('origin', '/example/remote.git')
        self.open()
        captured = []
        def submitted(dialog):
            captured.extend(edit.text() for edit in dialog.findChildren(qt.QLineEdit))
            return False
        with patch('features.git.repository.desktop.commands.forms.FormDialog.submitted', submitted):
            self.page.remote_dialog('origin'); self.wait()
        self.assertIn('/example/remote.git', captured)

    def test_open_uninitialized_submodule_keeps_parent_repository_and_draft(self):
        self.commit_fixture()
        root = self.repo.path
        (root / 'child').mkdir()
        (root / '.gitmodules').write_text('[submodule "child"]\n\tpath = child\n\turl = ../child.git\n')
        self.repo.run(['update-index', '--add', '--cacheinfo', '160000,' + self.repo.status().oid + ',child'])
        self.open()
        self.page.changes.message.setPlainText('Keep this draft')
        self.page.repository_tools.open_submodule('child')
        self.wait()
        self.assertIn('Initialize the submodule before opening', self.page.status.text())
        self.assertEqual(self.page.path, root.resolve())
        self.assertEqual(self.page.changes.message.toPlainText(), 'Keep this draft')
