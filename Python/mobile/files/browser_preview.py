"""Mobile domain previews over provider streams; shared widgets own presentation."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import base64
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from zipfile import BadZipFile, ZipFile
from commonUtils.archives.zip_access import ArchivePasswordError
from commonUtils.runtime.operations import check_cancelled
from contextlib import closing
from commonUtils.runtime.resources.content import ProviderContent
from commonUtils.runtime.resources.local import LocalFiles
from services.documents.zip_passwords import FolderArchivePasswords, inherited_remote_password


from services.documents.raster.pipeline import IMAGE_EXTENSIONS as DIRECT_IMAGE_SUFFIXES
ARCHIVE_SUFFIXES = frozenset({'.zip', '.cbz', '.epub'})
PREVIEW_SUFFIXES = DIRECT_IMAGE_SUFFIXES | ARCHIVE_SUFFIXES | {'.pdf', '.rmdoc'}


@dataclass(frozen=True)
class PaperThumbnails:
    """Whether notebook and PDF thumbnails are drawn on dark paper."""
    notebook: bool = False
    pdf: bool = False


def dark_paper_thumbnails(app):
    """The paper appearance choices for notebooks and PDFs, resolved for thumbnails."""
    from services.documents.paper_appearance import dark_paper, mobile_appearance
    choices = {kind: mobile_appearance(app.preferences, kind) for kind in ('notebook', 'pdf')}
    system = _system_dark(app) if 'system' in choices.values() else False
    return PaperThumbnails(**{kind: dark_paper(value, app_dark=system) for kind, value in choices.items()})


def dark_notebook_thumbnails(app):
    return dark_paper_thumbnails(app).notebook


def _system_dark(app):
    backend = type(app._impl).__module__
    if backend.startswith('toga_iOS.'):
        window = getattr(app, '_main_window', None)
        native = getattr(getattr(window, '_impl', None), 'native', None)
        traits = getattr(native, 'traitCollection', None)
        return getattr(traits, 'userInterfaceStyle', None) == 2
    if backend.startswith('toga_android.'):
        from ..ui.appearance.theme import native_theme_configuration
        return native_theme_configuration(app) == 0x20
    return False


def refresh_notebook_thumbnails(app):
    """Redraw notebook and PDF thumbnails after a paper or app appearance change."""
    dark = dark_paper_thumbnails(app)
    browsers = set(getattr(app, '_preview_file_browsers', ()))
    browsers.add(getattr(app, 'file_browser', None))
    for browser in browsers - {None}:
        browser.refresh_notebook_thumbnails(dark)
    for media in tuple(getattr(app, '_notebook_card_media', ())):
        media.refresh_notebook_thumbnails(dark)


@lru_cache(maxsize=1)
def local_image_bridge():
    # The descriptor/image bridge works even with Connections disabled or locked.
    from features.rclone.remote.mobile.cloud_bridge import CloudClient
    return CloudClient()


class LocalThumbnails:
    """An offline provider snapshot, scoped to the browser's access and revision."""
    def __init__(self, provider, client, password, *, dark_notebooks=False):
        self.provider, self.client, self.password = provider, client, password
        self.dark_notebooks = dark_notebooks
        capabilities = getattr(provider, 'document_capabilities', None)
        self.private = getattr(provider, 'private', False)
        self._archive_passwords = FolderArchivePasswords()
        self.enabled = (isinstance(provider, LocalFiles)
                        and not getattr(provider, 'remote_storage', False)
                        and (not self.private or (getattr(capabilities, 'offline', False)
                             and not getattr(capabilities, 'remote', False)
                             and callable(getattr(provider, 'thumbnail', None)))))
        self.thumbnail, self.details = callbacks(provider, client, password, archive_passwords=self._archive_passwords)

    def clear_passwords(self):
        self._archive_passwords.clear()

    def supports(self, entry):
        return (self.enabled and not entry.container and entry.revision is not None
                and not entry.payload.get('cached') and entry.suffix.lower() in PREVIEW_SUFFIXES)

    def can_publish(self):
        if self.private:
            try:
                self.provider.check()
            except (OSError, ValueError):
                self.clear_passwords()
                return False
        return self.enabled

    def load(self, row, size, cancelled):
        try:
            return self._load(row, size, cancelled)
        except (ArchivePasswordError, BadZipFile, OSError, ValueError):
            return b''

    def _load(self, row, size, cancelled):
        from services.documents.storage import DocumentResource, document_operation
        path = row['path']
        suffix = Path(path).suffix.lower()
        if (not self.enabled or row.get('directory') or row.get('cached')
                or row.get('revision') is None or suffix not in PREVIEW_SUFFIXES):
            return b''
        check_cancelled(cancelled)
        provider = self.provider
        with document_operation(provider, cancelled):
            if not self.private:
                from commonUtils.filesystem.network import is_network_location
                if is_network_location(provider.transfer_location(path)):
                    return b''
            if provider.entry(path)['revision'] != row['revision']:
                return b''
            if suffix in {'.pdf', '.rmdoc'}:
                from services.documents.pdf.document import MAX_PDF
                with DocumentResource(provider, path, max_bytes=MAX_PDF, independent=False) as resource:
                    data = resource.read(cancelled=cancelled)
                # ``dark_notebooks`` is a PaperThumbnails, or a bool for notebooks only.
                paper = self.dark_notebooks
                if suffix == '.rmdoc':
                    from features.notebooks.documents.thumbnail import notebook_thumbnail
                    data = notebook_thumbnail(data, max(size), cancelled=cancelled,
                                              dark=getattr(paper, 'notebook', bool(paper)))
                else:
                    from features.reading.pdf.reader.thumbnail import pdf_thumbnail
                    data = pdf_thumbnail(data, max(size), dark=getattr(paper, 'pdf', False))
            else:
                data = self.thumbnail(row, size, cancelled)
            check_cancelled(cancelled)
            return data if provider.entry(path)['revision'] == row['revision'] else b''


def reference_thumbnail(app, reference, client, size, cancelled, *, dark_notebooks=False):
    from .item_commands import _resolve_reference

    check_cancelled(cancelled)
    item, release = _resolve_reference(app, reference)
    try:
        return LocalThumbnails(item.provider, client, '', dark_notebooks=dark_notebooks).load(
            item.validate(), size, cancelled)
    finally:
        release()


def callbacks(provider, client, password='', *, archive_passwords=None):
    if archive_passwords is None:
        archive_passwords = FolderArchivePasswords()

    def source(row, cancelled, password=password):
        return ProviderContent(provider, row['path'], password=password, cancelled=cancelled)

    def configured_password(path, cancelled):
        if getattr(provider, 'private', False):
            configured = getattr(provider, 'archive_password', None)
            capabilities = getattr(provider, 'document_capabilities', None)
            if configured is not None and getattr(capabilities, 'credential_bound', False):
                return configured(path, cancelled=cancelled)
            return None

        def read_config(candidate, *, limit):
            check_cancelled(cancelled)
            with provider.open(candidate) as stream:
                return stream.read(limit + 1)

        return inherited_remote_password(path, read_config)

    def render_thumbnail(row, size, cancelled, password):
        check_cancelled(cancelled)
        suffix = Path(row['path']).suffix.lower()
        native_thumbnail = getattr(provider, 'thumbnail', None)
        if native_thumbnail is not None:
            member = ''
            if suffix in ARCHIVE_SUFFIXES:
                with closing(source(row, cancelled, password)) as content:
                    if suffix == '.epub':
                        from features.reading.epub.package import EPUBBook
                        member = EPUBBook(row['path'], source=content).cover_path()
                    else:
                        from features.reading.comics.collection.pages import PAGE_TYPES
                        from features.reading.comics.reader.pages import comic_page_names
                        # A cover needs only archive headers. Reader metadata
                        # and unsupported pages elsewhere need not suppress it.
                        with content.open_archive(row['path']) as archive:
                            member = next((name for name in comic_page_names(archive)
                                           if Path(name).suffix.lower() in PAGE_TYPES), None)
                            bridge = getattr(provider, 'client', client)
                            if (member and getattr(provider, 'private', False)
                                    and getattr(bridge, 'supports_streaming', False)):
                                # Decode the selected page from the same scoped archive.
                                # This avoids reopening the encrypted path for a second
                                # native archive traversal and keeps plaintext in memory.
                                if archive.getinfo(member).file_size > 16 * 1024 * 1024:
                                    return b''
                                data = archive.read(member)
                                check_cancelled(cancelled)
                                reply = bridge.request('image_thumbnail', data=base64.b64encode(data).decode(),
                                                       width=size[0], height=size[1])
                                return base64.b64decode(reply['data'], validate=True)
                if not member:
                    return b''
            return native_thumbnail(row['path'], size, member=member, password=password, cancelled=cancelled)
        bridge = client if getattr(client, 'supports_streaming', False) else local_image_bridge()
        if suffix in DIRECT_IMAGE_SUFFIXES:
            with provider.open(row['path']) as stream:
                data = bridge.request('file_thumbnail', fd=stream.fileno(), width=size[0], height=size[1])
        else:
            # Ordinary ZIP/EPUB cover bytes also stay in memory.
            member_data = None
            if suffix in {'.zip', '.cbz'}:
                from features.reading.comics.collection.pages import page_names
                with provider.open(row['path']) as stream, ZipFile(stream) as archive:
                    protected = any(info.flag_bits & 1 for info in archive.infolist())
                    if protected and not password:
                        raise ArchivePasswordError('Archive password required.')
                    pages = page_names(archive)
                    if pages and archive.getinfo(pages[0]).file_size <= 8 * 1024 * 1024:
                        if protected:
                            reply = bridge.request('file_archive', fd=stream.fileno(),
                                                   member=pages[0], password=password)
                            member_data = base64.b64decode(reply['data'], validate=True)
                        else:
                            member_data = archive.read(pages[0])
            elif suffix == '.epub':
                from features.reading.epub.package import EPUBBook
                with closing(source(row, cancelled, password)) as content:
                    book = EPUBBook(row['path'], source=content)
                    cover = book.cover_path()
                    if cover is not None:
                        member_data = book.read(cover)
            if not member_data:
                return b''
            if len(member_data) > 8 * 1024 * 1024:
                return b''
            check_cancelled(cancelled)
            data = bridge.request('image_thumbnail', data=base64.b64encode(member_data).decode(),
                                  width=size[0], height=size[1])
        check_cancelled(cancelled)
        return base64.b64decode(data['data'], validate=True)

    def thumbnail(row, size, cancelled):
        try:
            return render_thumbnail(row, size, cancelled, password)
        except ArchivePasswordError:
            path = provider.relative(row['path'])
            suffix = Path(path).suffix.lower()
            if password or (suffix != '.cbz' and (suffix != '.zip' or not getattr(provider, 'private', False))):
                raise
            resolved = archive_passwords.resolve(path, lambda key: configured_password(key, cancelled),
                                                 cancelled=cancelled)
            if not resolved:
                raise
            return render_thumbnail(row, size, cancelled, resolved)

    def details(row, cancelled):
        check_cancelled(cancelled)
        suffix = Path(row['path']).suffix.lower()
        fields = []
        if suffix in {'.zip', '.cbz', '.epub'}:
            if getattr(provider, 'private', False):
                from services.documents.readers import PrivateReader
                with closing(source(row, cancelled)) as content:
                    reader = PrivateReader(Path(row['path']).name, source=content, path=row['path'])
                    if reader.book:
                        fields = [('Title', reader.book.title), ('Author', ', '.join(reader.book.values('creator')))]
                    else:
                        fields = [('Pages', len(reader.pages))]
                        fields += [(field, reader.comic.info.get_field(field)) for field in ('Title', 'Series', 'Writer', 'Publisher', 'Summary') if reader.comic.info.get_field(field)]
            elif suffix == '.epub':
                from features.reading.epub.package import EPUBBook
                with closing(source(row, cancelled)) as content:
                    book = EPUBBook(row['path'], source=content)
                    fields = [('Title', book.title), ('Author', ', '.join(book.values('creator')))]
            else:
                from features.reading.comics.metadata.comic_document import ComicDocument
                document = ComicDocument(provider.root / row['path'], source=provider, password=password or None)
                fields = [(field, document.info.get_field(field)) for field in ('Title', 'Series', 'Writer', 'Publisher', 'Summary') if document.info.get_field(field)]
        check_cancelled(cancelled)
        return fields
    return thumbnail, details
