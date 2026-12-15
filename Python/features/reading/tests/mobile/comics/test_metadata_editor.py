"""The mobile comic metadata editor groups fields like Settings and reviews changes before saving."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION

import asyncio
import unittest

import toga

from features.reading.comics.metadata import field_groups
from features.reading.comics.metadata.comicinfo import ComicInfoXML
from features.reading.comics.metadata.mobile.editor import KEEP_EACH, metadata_editor


def snapshot(**values):
    fields = {field: '' for field in ComicInfoXML.FIELDS if field != 'PageCount'}
    fields.update(values)
    return fields


def texts(widget):
    if isinstance(widget, (toga.Label, toga.Button)):
        yield widget.text
    content = getattr(widget, 'content', None)
    for child in ([content] if isinstance(widget, toga.ScrollContainer) and content is not None
                  else getattr(widget, 'children', ())):
        yield from texts(child)


class MetadataEditorTests(unittest.TestCase):
    def editor(self, snapshots, width=390, **kwargs):
        async def save(changes):
            self.saved.append(changes)
            return 'Saved.'
        self.saved = []
        kwargs.setdefault('save', save)
        return metadata_editor(snapshots, back=lambda *args, **kw: None, width=width, height=800,
                               **kwargs).metadata_editor

    def test_every_field_has_one_category(self):
        fields = [field for field in ComicInfoXML.FIELDS if field != 'PageCount']
        placed = [field for _, group in field_groups.categories(fields) for field in group]
        self.assertCountEqual(placed, fields)
        self.assertNotIn('Other', dict(field_groups.categories(fields)))

    def test_narrow_windows_list_categories_and_wide_windows_show_them_beside_fields(self):
        editor = self.editor([snapshot(Title='One')])
        self.assertFalse(editor.wide)
        self.assertIs(editor.detail.content, editor.menu, 'A phone opens on the category list')
        editor.open('Title & series')
        self.assertIn('All categories', list(texts(editor.detail)))
        self.assertIn('Title', list(texts(editor.detail)))
        editor.resize(1000, 800)
        self.assertTrue(editor.wide)
        self.assertEqual(len(editor.body.children), 2, 'Categories beside their fields')
        self.assertIs(editor.sidebar.content, editor.menu)
        self.assertEqual(editor.page, 'Title & series')
        self.assertNotIn('All categories', list(texts(editor.detail)))
        editor.resize(390, 800)
        self.assertEqual(len(editor.body.children), 1)

    def test_choices_show_mixed_values_and_keep_them_until_changed(self):
        editor = self.editor([snapshot(Manga='No'), snapshot(Manga='Yes')])
        editor.open('Genre & rating')
        manga = editor.rows['Manga'].control.select
        self.assertEqual(manga.value, KEEP_EACH)
        manga.value = 'Yes (right to left)'
        self.assertEqual(editor.changes(), {'Manga': 'YesAndRightToLeft'})
        manga.value = KEEP_EACH
        self.assertEqual(editor.changes(), {})

    def test_review_lists_each_change_and_saves_only_after_it(self):
        editor = self.editor([snapshot(Title='One', Series='Saga'), snapshot(Title='Two', Series='Saga')])
        editor.fields['Series'].value = 'Saga Deluxe'
        editor.fields['Title'].value = 'Same title'
        self.assertEqual(self.saved, [], 'Editing writes nothing')
        self.assertEqual(editor.review_button.text, 'Review changes (2)')
        editor.review()
        shown = list(texts(editor.detail))
        self.assertIn('Title & series · Series', shown)
        self.assertIn('Before: Saga', shown)
        self.assertIn('After: Saga Deluxe', shown)
        self.assertIn('Before: different in each comic', shown)
        self.assertIn('Save to 2 comics', shown)
        editor.undo('Title')
        self.assertNotIn('Title & series · Title', list(texts(editor.detail)), 'Undo works from the review')
        asyncio.run(editor.save_changes())
        self.assertEqual(self.saved, [{'Series': 'Saga Deluxe'}])
        self.assertEqual(editor.changes(), {})
        self.assertEqual(editor.fields['Series'].value, 'Saga Deluxe')

    def test_a_failed_save_keeps_every_edit(self):
        async def fail(changes):
            raise OSError('disk full')
        editor = self.editor([snapshot(Title='One')], save=fail)
        editor.fields['Title'].value = 'Two'
        editor.review()
        asyncio.run(editor.save_changes())
        self.assertEqual(editor.changes(), {'Title': 'Two'})
        self.assertIn('edits retained', editor.status.text.replace('\n', ' '))
        self.assertEqual(editor.page, 'review')

    def test_suggestions_include_the_comics_being_edited(self):
        editor = self.editor([snapshot(Writer='Ann Lee'), snapshot(Writer='Bo Kim')], choices={'Writer': ['Cy']})
        self.assertEqual(editor.choices['Writer'], ['Ann Lee', 'Bo Kim', 'Cy'])


if __name__ == '__main__':
    unittest.main()
