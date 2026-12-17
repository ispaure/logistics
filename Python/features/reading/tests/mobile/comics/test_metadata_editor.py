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
        kwargs.setdefault('back', lambda *args, **kw: None)
        return metadata_editor(snapshots, width=width, height=800,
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
        self.assertEqual(editor.heading.text, 'Title & series')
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

    def test_wide_editor_opens_first_category_and_back_returns_to_reader(self):
        from unittest.mock import Mock
        back = Mock()
        editor = self.editor([snapshot(Title='One')], width=900, back=back)
        self.assertEqual(editor.page, 'Title & series')
        self.assertIn('Title', list(texts(editor.detail)))
        self.assertIsNone(editor.review_button.parent)
        editor.fields['Title'].value = 'Two'
        self.assertEqual(editor.review_button.accessible_name, 'Review changes')
        editor.review()
        self.assertEqual(editor.review_button.accessible_name, 'Save')
        self.assertIsNone(editor.sidebar.parent)
        asyncio.run(editor.leave())
        self.assertIs(editor.sidebar.parent, editor.body)
        self.assertEqual(editor.page, 'Title & series')
        back.assert_not_called()
        editor.undo('Title')
        self.assertIsNone(editor.review_button.parent)
        asyncio.run(editor.leave())
        back.assert_called_once()

    def test_review_lists_each_change_and_saves_only_after_it(self):
        editor = self.editor([snapshot(Title='One', Series='Saga'), snapshot(Title='Two', Series='Saga')])
        editor.fields['Series'].value = 'Saga Deluxe'
        editor.fields['Title'].value = 'Same title'
        self.assertEqual(self.saved, [], 'Editing writes nothing')
        self.assertTrue(editor.review_button.enabled)
        editor.review()
        shown = list(texts(editor.detail))
        self.assertIn('Title & series', shown)
        self.assertIn('Series', shown)
        self.assertIn('Before: Saga', shown)
        self.assertIn('After: Saga Deluxe', shown)
        self.assertIn('Before: different in each comic', shown)
        self.assertEqual(editor.heading.text, 'Review changes')
        editor.undo('Title')
        self.assertNotIn('Title', list(texts(editor.detail)), 'Undo works from the review')
        asyncio.run(editor.save_changes())
        self.assertEqual(self.saved, [{'Series': 'Saga Deluxe'}])
        self.assertEqual(editor.changes(), {})
        self.assertEqual(editor.fields['Series'].value, 'Saga Deluxe')

    def test_batch_review_tabs_show_shared_edits_and_save_all_categories(self):
        editor = self.editor([snapshot(Title='One', Writer='Alice'), snapshot(Title='Two', Writer='Bob')], width=900)
        self.assertEqual(editor.title, 'Edit 2 comics')
        editor.fields['Title'].value = 'Common title'
        editor.fields['Writer'].value = 'Carol'
        editor.fields['Notes'].value = 'Common note'
        editor.review()
        self.assertEqual(editor.review_category, 'Title & series')
        visible = [title for title, (button, _) in editor.category_rows.items()
                   if button._category_row.parent is editor.menu]
        self.assertEqual(visible, ['Title & series', 'Credits', 'Notes'])
        credits, _ = editor.category_rows['Credits']
        credits.on_press()
        shown = list(texts(editor.detail))
        self.assertIn('Writer', shown)
        self.assertIn('Before: different in each comic', shown)
        self.assertIn('After: Carol', shown)
        self.assertNotIn('Title', shown)

        editor.resize(390, 800)
        self.assertIn('After: Common title', list(texts(editor.detail)))
        self.assertIn('After: Carol', list(texts(editor.detail)))
        editor.resize(900, 800)
        self.assertEqual(editor.review_category, 'Credits')
        editor.undo('Writer')
        self.assertEqual(editor.review_category, 'Title & series')
        self.assertIsNone(credits._category_row.parent)
        asyncio.run(editor.commit())
        self.assertEqual(self.saved, [{'Title': 'Common title', 'Notes': 'Common note'}])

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

    def test_back_retraces_categories_and_confirms_only_when_leaving_the_editor(self):
        from unittest.mock import AsyncMock, Mock
        confirm = AsyncMock(side_effect=[False, True])
        back = Mock()
        editor = self.editor([snapshot(Title='One'), snapshot(Title='Two')], back=back,
                             confirm_discard=confirm)
        editor.open('Title & series')
        editor.fields['Title'].value = 'Replacement'
        editor.fields['Title'].value = ''
        self.assertEqual(editor.changes(), {'Title': ''})
        self.assertEqual(editor.rows['Title'].label.text, 'Title *')
        editor.review()
        asyncio.run(editor.leave())
        self.assertEqual(editor.page, 'Title & series')
        asyncio.run(editor.leave())
        self.assertIsNone(editor.page)
        self.assertIs(editor.detail.content, editor.menu)
        confirm.assert_not_awaited()
        asyncio.run(editor.leave())
        back.assert_not_called()
        self.assertEqual(editor.changes(), {'Title': ''})
        asyncio.run(editor.leave())
        back.assert_called_once()
        self.assertEqual(editor.changes(), {})

    def test_suggestions_include_the_comics_being_edited(self):
        editor = self.editor([snapshot(Writer='Ann Lee'), snapshot(Writer='Bo Kim')], choices={'Writer': ['Cy']})
        self.assertEqual(editor.choices['Writer'], ['Ann Lee', 'Bo Kim', 'Cy'])


if __name__ == '__main__':
    unittest.main()
