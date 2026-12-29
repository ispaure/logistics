"""Real filesystem events refresh clean tracked files without refresh feedback loops."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from unittest.mock import patch
from commonUtils.testing.stages import TestStage
from commonUtils.tests.qt_test_case import QtTestCase
from features.git.tests.desktop.fixtures import GitUIFixture

TEST_STAGE = TestStage.REGRESSION


class GitWatcherTests(GitUIFixture, QtTestCase):
    def test_linked_worktree_detects_an_external_message_only_amend(self):
        from features.git.repository.operations import Repository

        self.commit_fixture()
        self.repo.create_branch('review/topic', switch=False)
        linked = self.root / 'linked'
        self.repo.add_worktree(linked, 'review/topic')
        self.repo = Repository(linked)
        self.open()
        files = set(self.page.watch.files())
        metadata = self.repo.metadata_watch_paths(self.repo.status())
        self.assertTrue(any(path.name == 'HEAD' and str(path) in files for path in metadata))
        self.assertTrue(any(path.name == 'topic' and str(path) in files for path in metadata))
        self.repo.commit('Amended from outside Logistics', amend=True)
        # All-ref topological history can put either independent tip first.
        amended = self.repo.status().oid
        self.wait_until(lambda: self.page.snapshot.status.oid == amended,
                        message='External worktree ref change did not refresh Git')
        subjects = {commit.oid: commit.subject for commit in self.page.snapshot.commits}
        self.assertEqual(subjects[amended], 'Amended from outside Logistics')
        self.assertEqual(self.page.snapshot.status.changes, [])

    def test_clean_file_edit_refreshes_status_automatically(self):
        self.commit_fixture()
        self.open()
        file = self.repo.path / 'file.txt'
        self.assertIn(str(file.resolve()), self.page.watch.files())
        changes = []
        self.page.watch.fileChanged.connect(changes.append)
        file.write_text('first edit\n')
        # Watcher delivery and the asynchronous Git snapshot have separate budgets.
        # Slow Git processes must not masquerade as missing filesystem events.
        self.wait_until(lambda: bool(changes), message='No filesystem notification for the tracked file')
        self.wait_until(lambda: any(change.path == 'file.txt' for change in self.page.snapshot.status.changes),
                        timeout=30, message='Tracked file edit did not refresh Git status')

    def test_manual_refresh_does_not_retrigger_itself(self):
        from time import monotonic, sleep
        self.commit_fixture()
        # Make the index's stat data stale, the condition under which ordinary
        # git status would rewrite it and notify the .git directory watcher.
        # Touch before installing watchers, so genuine file-edit notifications
        # cannot be mistaken for refreshes caused by the manual snapshot.
        file = self.repo.path / 'file.txt'
        file.touch()
        index = self.repo.path / '.git' / 'index'
        original_index = index.read_bytes()
        self.open()
        with patch.object(self.page, '_job', wraps=self.page._job) as jobs:
            self.page.refresh(); self.wait()
            deadline = monotonic() + 2
            while monotonic() < deadline:
                self.app.processEvents(); sleep(.01)
            self.wait()
            # Native watchers can deliver an initial burst of notifications.
            # Verify that it settles, rather than assuming one event per edit.
            settled_jobs = jobs.call_count
            deadline = monotonic() + 2
            while monotonic() < deadline:
                self.app.processEvents(); sleep(.01)
            self.wait()
            self.assertEqual(jobs.call_count, settled_jobs,
                             [call.args[0] for call in jobs.call_args_list])
        self.assertEqual(index.read_bytes(), original_index)
        self.assertFalse(self.page.file_timer.isActive())
        self.assertFalse(self.page._refresh_pending)
