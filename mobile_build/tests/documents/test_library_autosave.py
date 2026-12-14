"""Mobile library documents save after a pause in editing, only on lasting writable storage."""

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from features.notes_library.document.mobile import autosave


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


class MobileSaveCheckmarkTests(unittest.TestCase):
    """The library's Save checkmark follows the shared save rule."""

    def browser(self, embedded, *, persistent=False, writable=True):
        from features.notes_library.browser.mobile.browser import NotesLibraryBrowser
        synced = []
        fake = SimpleNamespace(
            library=SimpleNamespace(writable=writable),
            access=SimpleNamespace(policy=SimpleNamespace(persistent=persistent)),
            embedded=embedded, valid=lambda: True, neural_view_showing=False,
            save_button=SimpleNamespace(enabled=False), view=object(),
            host=SimpleNamespace(sync_document_bar=synced.append))
        fake.save_shown = lambda: NotesLibraryBrowser.save_shown(fake)
        fake.refresh_save = lambda: NotesLibraryBrowser.refresh_save(fake)
        fake.native_note_buttons = lambda: NotesLibraryBrowser.native_note_buttons(fake)
        fake.host.apple, fake.links_button = True, 'links'
        return fake, synced

    def test_checkmark_shows_once_edited_where_the_library_does_not_save_itself(self):
        editor = Editor()
        editor.browser = None
        browser, synced = self.browser(editor)
        editor.browser = browser
        browser.refresh_save()
        self.assertEqual(browser.native_note_buttons(), [])
        editor.edit()   # mark_edited refreshes at once
        self.assertEqual(browser.native_note_buttons(), [browser.save_button])
        self.assertTrue(browser.save_button.enabled)
        self.assertEqual(len(synced), 1)
        editor.dirty = False
        browser.refresh_save()
        self.assertEqual(browser.native_note_buttons(), [])
        self.assertEqual(len(synced), 2)

    def test_no_checkmark_where_documents_save_themselves_or_cannot_be_written(self):
        for options in (dict(persistent=True), dict(writable=False)):
            editor = Editor()
            editor.dirty = True
            browser, synced = self.browser(editor, **options)
            browser.refresh_save()
            self.assertEqual(browser.native_note_buttons(), [], options)
            self.assertEqual(synced, [], options)

    def test_page_turns_alone_and_file_previews_show_no_checkmark(self):
        quiet = Editor()
        quiet.dirty, quiet.quiet = True, True
        preview = SimpleNamespace(kind='file', dirty=True)
        for embedded in (quiet, preview, None):
            browser, _ = self.browser(embedded)
            self.assertFalse(browser.save_shown())
