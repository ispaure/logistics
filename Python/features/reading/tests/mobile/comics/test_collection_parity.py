"""Collection forms retire private metadata on host navigation and suspension."""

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
from types import SimpleNamespace
import unittest

from mobile.app.application import LogisticsMobile
from features.reading.comics.metadata.comicinfo import ComicInfoXML
from features.reading.comics.metadata.mobile.editor import metadata_editor
from features.reading.comics.metadata.mobile.form_values import values
from features.reading.comics.metadata.mobile.private_batch import PrivateCollectionBatch
from services.session_auth import ResumePassword


class CollectionPrivacyUITests(unittest.TestCase):
    def test_navigation_suspend_and_credentials_retire_private_forms_and_callbacks(self):
        with TemporaryDirectory() as directory:
            LogisticsMobile.storage_root = Path(directory)
            try:
                app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
            finally:
                LogisticsMobile.storage_root = None
            async def exercise():
                for retirement in ['navigate', 'suspend', 'credentials']:
                    doc = SimpleNamespace(info=ComicInfoXML.from_bytes(b'<ComicInfo><Writer>Private writer</Writer></ComicInfo>'))
                    valid = [True]
                    plan = PrivateCollectionBatch(valid=lambda: valid[0], open_reader=None, revision=None, publish=None)
                    plan.privacy_gate = ResumePassword('synthetic-session-password')
                    plan.documents = [doc]
                    async def save(changes):
                        self.fail('A retired form must not publish')
                    view = metadata_editor([values(doc)], save=save, back=lambda w: None, cancel=lambda w: None,
                                           choices={'Writer': ['Private suggestion']}, width=300)
                    editor = view.metadata_editor
                    editor.open('Credits')
                    plan.view = view
                    app.private_comic_batch = plan
                    app.show_view(view, destination='files', route='private-comic-batch')
                    field = editor.rows['Writer'].control
                    self.assertEqual(field.values, ['Private writer'])
                    editor.fields['Writer'].value = 'Private writer, Edited'
                    self.assertTrue(editor.changes())
                    self.assertTrue(app.screen_privacy.sensitive())
                    if retirement == 'navigate':
                        app.show_settings()
                    elif retirement == 'suspend':
                        app.release_disposable_resources()
                    else:
                        valid[0] = False
                        app.screen_privacy.retire_stale()
                    self.assertTrue(plan.closed)
                    self.assertEqual(field.values, [])
                    self.assertEqual(editor.fields, {})
                    self.assertEqual(editor.choices, {}, 'Suggestions leave with the batch')
                    self.assertEqual(plan.documents, [])
                    await editor.save_changes()
                    self.assertNotIn('Private writer', (app.private_root / 'workspace.json').read_text())
            try:
                app.loop.run_until_complete(exercise())
            finally:
                app.main_window.close()
                close_loop(app.loop)
