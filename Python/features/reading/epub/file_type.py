"""Feature-owned EPUB type; browser activation is supplied by Books."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.filesystem.files import File


class EPUBFile(File):
    """An EPUB archive, with metadata read lazily by the Books feature."""
    def open_book(self):
        from .package import EPUBBook
        return EPUBBook(self.path)

    browser_has_thumbnail = True

    def browser_panels(self):
        from commonUtils.filesystem import BrowserPanel
        return (BrowserPanel('books.metadata', 'Book Metadata', self._book_details),)

    def _book_details(self):
        from commonUtils.filesystem import BrowserDetails
        from features.reading.library.metadata_editor.desktop.cover_preview import cover_thumbnail
        book = self.open_book()
        fields = [('Title', book.title)]
        for key, label in (('creator', 'Author'), ('language', 'Language'), ('publisher', 'Publisher'),
                           ('date', 'Published'), ('subject', 'Tags'), ('description', 'Description')):
            values = book.values(key)
            if values:
                fields.append((label, '\n'.join(values)))
        cover, message = cover_thumbnail(book, (960, 1320))
        return BrowserDetails(tuple(fields), cover, message)

    def browser_thumbnail(self, size):
        from features.reading.library.metadata_editor.desktop.cover_preview import cover_thumbnail
        book = self.open_book()
        self._reading_spine = tuple(book.spine)
        self._reading_revision = book.progress_revision
        return cover_thumbnail(book, size)[0]

    def browser_thumbnail_badge(self):
        from ..config.settings import defaults
        from .reader.reading_state import ReadingState
        if not defaults()['remember']:
            return ''
        return ReadingState(self.path).badge(getattr(self, '_reading_spine', None),
                                             revision=getattr(self, '_reading_revision', None))
