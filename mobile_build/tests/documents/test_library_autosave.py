"""Mobile library documents save after a pause in editing, only on lasting writable storage."""

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from features.notes_library.mobile import autosave


class Editor:
    def __init__(self):
        self.dirty, self.busy, self.saves = False, False, 0
        self.edited_at = None

    def edit(self):
        self.dirty = True
        autosave.mark_edited(self)

    async def flush(self):
        pass

    async def save(self):
        self.saves += 1
        self.dirty = False
        return True


def document(editor, *, persistent=True, writable=True):
    browser = SimpleNamespace(library=SimpleNamespace(writable=writable),
                              access=SimpleNamespace(policy=SimpleNamespace(persistent=persistent)),
                              valid=lambda: True, notice=SimpleNamespace(text=''))
    return SimpleNamespace(browser=browser, embedded=editor)


class MobileAutosaveTests(unittest.TestCase):
    def run_loop(self, shown, editor, script):
        async def main():
            with patch.object(autosave, 'CHECK', 0.01), patch.object(autosave, 'QUIET', 0.05):
                loop = asyncio.ensure_future(autosave.autosave_while_shown(shown, editor))
                await script()
                shown.embedded = None
                await asyncio.wait_for(loop, 1)
        asyncio.run(main())

    def test_saves_after_a_pause_not_while_editing(self):
        editor = Editor()
        shown = document(editor)

        async def script():
            for _ in range(8):
                editor.edit()
                await asyncio.sleep(0.02)
            self.assertEqual(editor.saves, 0, 'No save while edits keep coming')
            await asyncio.sleep(0.15)
            self.assertEqual(editor.saves, 1)
        self.run_loop(shown, editor, script)

    def test_session_only_or_read_only_storage_never_autosaves(self):
        for options in (dict(persistent=False), dict(writable=False)):
            editor = Editor()
            shown = document(editor, **options)

            async def script():
                editor.edit()
                await asyncio.sleep(0.15)
            self.run_loop(shown, editor, script)
            self.assertEqual(editor.saves, 0, options)

    def test_a_failed_save_waits_for_the_next_edit(self):
        editor = Editor()
        shown = document(editor)
        attempts = []

        async def failing():
            attempts.append(1)
            raise OSError('Disk full')
        editor.save = failing

        async def script():
            editor.edit()
            await asyncio.sleep(0.2)
            self.assertEqual(len(attempts), 1)
            self.assertEqual(shown.browser.notice.text, 'Disk full')
            editor.edit()
            await asyncio.sleep(0.2)
            self.assertEqual(len(attempts), 2)
        self.run_loop(shown, editor, script)


if __name__ == '__main__':
    unittest.main()
