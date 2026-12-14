"""Library settings on mobile: choosing where pasted and added files are saved."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage
import json
import unittest

from mobile_build.tests.support import notes as fixtures
from features.notes_library.mobile.library_sessions import open_library_session

TEST_STAGE = TestStage.REGRESSION


class NotesLibrarySettingsTests(unittest.TestCase):
    setUp = fixtures.set_up_vault
    run_async = fixtures.run_async

    def test_attachment_folder_is_chosen_from_the_library_and_saved_with_it(self):
        from features.notes_library.files.attachments import attachments_for
        from features.notes_library.mobile.settings_form import BESIDE, IN_FOLDER, show_library_settings

        async def exercise():
            (self.vault / 'Media' / 'Pasted').mkdir(parents=True)
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            self.assertTrue(await show_library_settings(owner))
            view = owner.file_action_view
            form = view.content
            choice, folder, choose, save = form.children[3], form.children[4], form.children[5], form.children[8]
            self.assertEqual(choice.value, BESIDE)
            self.assertFalse(choose.enabled)
            choice.value = IN_FOLDER
            choice.on_change()
            self.assertTrue(choose.enabled)
            self.assertEqual(folder.text, 'attachments')
            await choose.on_press()
            chooser = owner.folder_chooser
            await chooser.browser.on_open_folder({'path': 'Media'})
            await chooser.browser.on_open_folder({'path': 'Media/Pasted'})
            await chooser.view.primary.on_press()
            # Back on the settings form, with the folder chosen.
            self.assertIs(owner.file_action_view, view)
            self.assertEqual(folder.text, 'Media/Pasted')
            await save.on_press()
            stored = json.loads((self.vault / '.noteslibrary' / 'settings.json').read_text())
            self.assertEqual(stored, {'attachmentFolder': 'Media/Pasted'})
            self.assertEqual(attachments_for(owner.library, 'Vault/Home.md'), 'Vault/Media/Pasted')
            self.assertIsNone(owner.file_action_view)

            # Next to the note again.
            await show_library_settings(owner)
            form = owner.file_action_view.content
            choice, save = form.children[3], form.children[8]
            self.assertEqual(choice.value, IN_FOLDER)
            choice.value = BESIDE
            choice.on_change()
            await save.on_press()
            stored = json.loads((self.vault / '.noteslibrary' / 'settings.json').read_text())
            self.assertEqual(stored, {'attachmentFolder': './'})
            self.assertEqual(attachments_for(owner.library, 'Vault/Projects/Plan.MD'), 'Vault/Projects')
            owner.dispose()

        self.run_async(exercise())


if __name__ == '__main__':
    unittest.main()
