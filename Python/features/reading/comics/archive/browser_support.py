"""Project-owned browser behavior contributed by CBZFile objects."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.filesystem import BrowserPanel, BrowserDetails
from commonUtils.archives.zip_access import ArchivePasswordError
from features.reading.comics.archive.locked_preview import locked_preview
from services.documents.zip_passwords import FolderArchivePasswords, configured_password


local_thumbnail_passwords = FolderArchivePasswords()


def folder_fields(item, stats):
    return (('Comics', f"{stats.extension_counts.get('cbz', 0):,}"),)


class ComicBrowserMixin:
    browser_has_thumbnail = True

    def browser_panels(self):
        return (BrowserPanel('comics.metadata', 'Comic Metadata', self._comic_details),)

    def _comic_details(self):
        from ..reader.pages import load_preview
        try:
            document, cover, error = load_preview(self.path)
        except ArchivePasswordError:
            return BrowserDetails((('Archive', 'Locked'),), locked_preview((360, 500)),
                                  'Encrypted comic. Open the reader or Edit Metadata to enter its password.')
        values = []
        for field, label in (('Series', 'Series'), ('Writer', 'Author'), ('Volume', 'Volume'),
                             ('Number', 'Issue'), ('Count', 'Issues'), ('Title', 'Title'),
                             ('Publisher', 'Publisher'), ('Year', 'Year'), ('Summary', 'Description')):
            try:
                value = document.info.get_field(field)
            except ValueError:
                value = ''
            if value:
                values.append((label, value))
        return BrowserDetails(tuple(values), cover, error, document)

    def browser_thumbnail(self, size):
        from ..metadata.comic_document import ComicDocument
        from ..reader.pages import ComicPages

        def lookup(path):
            return local_thumbnail_passwords.resolve(path.absolute(), configured_password)

        try:
            pages = ComicPages(self.path, ComicDocument(self.path, password_lookup=lookup))
            self._reading_pages = tuple(pages.pages)
            self._reading_revisions = pages.progress_pages
            return pages.cover(size)
        except ArchivePasswordError:
            return locked_preview(size)

    def browser_thumbnail_badge(self):
        from ..reader.reading_state import ReadingState, remember_position
        if not remember_position():
            return ''
        return ReadingState(self.path).badge(getattr(self, '_reading_pages', None),
                                             revisions=getattr(self, '_reading_revisions', None))
