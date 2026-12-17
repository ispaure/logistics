"""Storage-neutral mobile reader/editor adapter over one resource provider."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path

from commonUtils.runtime.resources.content import ProviderContent
from commonUtils.runtime.streams import read_up_to
from services.documents.mobile_reading import DocumentReadCapabilities
from services.documents.storage import DocumentPolicy, DocumentResource, document_writable


class ProviderDocuments:
    def __init__(self, provider):
        self.provider = provider

    @property
    def privacy_gate(self):
        return getattr(self.provider, 'privacy_gate', None)

    def capture_access(self, key):
        capture = getattr(self.provider, 'capture_access', None)
        if capture is not None:
            return capture(key)
        from services.documents.storage import check_document_access
        return lambda: check_document_access(self.provider)

    @property
    def document_capabilities(self):
        declared = getattr(self.provider, 'document_capabilities', None)
        if declared is not None:
            return declared
        policy = DocumentPolicy.for_provider(self.provider)
        return DocumentReadCapabilities(not policy.persistent, document_writable(self.provider),
                                        not policy.persistent, self.offline)

    @property
    def offline(self):
        return not getattr(self.provider, 'remote_storage', False)

    def archive_content(self, provider, key, *, password, cancelled):
        return ProviderContent(provider, key, password=password, cancelled=cancelled)

    @staticmethod
    def text_reader(key, content, data):
        from features.text_editor.documents.text_sessions import TextReader
        if len(data) > 1024 * 1024:
            raise ValueError('Text editing is limited to 1 MiB.')
        return TextReader(Path(key).name, data, key=key, revision=content.expected)

    def open(self, key, *, password='', cancelled=lambda: False, read_provider=None):
        from commonUtils.archives.zip_access import ArchivePasswordError
        read_provider = self.provider if read_provider is None else read_provider
        content = self.archive_content(read_provider, key, password=password, cancelled=cancelled)
        try:
            from services.documents.raster.document import IMAGE_EXTENSIONS, ImageReader
            suffix = Path(key).suffix.lower()
            if suffix in IMAGE_EXTENSIONS:
                from services.documents.raster.validation import VIEWER_READ_LIMIT
                with content.open(key) as stream:
                    data = read_up_to(stream, VIEWER_READ_LIMIT, cancelled=cancelled)
                try:
                    reader = ImageReader(Path(key).name, data, content)
                except ValueError as error:
                    # These suffixes previously opened as text when their content allowed it.
                    if suffix in {'.png', '.jpg', '.jpeg', '.webp'} or len(data) > 1024 * 1024:
                        raise
                    try:
                        reader = self.text_reader(key, content, data)
                    except ValueError:
                        raise error from None
            elif suffix not in {'.pdf', '.epub', '.cbz', '.zip'}:
                with content.open(key) as stream:
                    data = read_up_to(stream, 1024 * 1024 + 1, cancelled=cancelled)
                reader = self.text_reader(key, content, data)
            else:
                from services.documents.readers import PrivateReader
                try:
                    reader = PrivateReader(Path(key).name, source=content, path=key)
                except ArchivePasswordError:
                    configured = getattr(read_provider, 'archive_password', None)
                    if password or configured is None:
                        raise
                    password = configured(key, cancelled=cancelled)
                    if not password:
                        raise
                    content.close()
                    content = self.archive_content(read_provider, key, password=password, cancelled=cancelled)
                    reader = PrivateReader(Path(key).name, source=content, path=key)
            reader.source = content
            reader.key, reader.revision, reader.document_revision = key, content.expected, content.expected
            reader.password = password
            reader.read_only = not document_writable(self.provider, reader)
            content.check()
            return reader
        except BaseException as error:
            if isinstance(error, ArchivePasswordError):
                error.document_revision = content.expected
            content.close()
            raise

    def save(self, reader, text, *, cancelled=lambda: False):
        if not reader.editable or not document_writable(self.provider, reader):
            raise PermissionError('This document is read-only.')
        source = reader.source
        source.check()
        data = reader.text_snapshot.encode(text)
        # The retained source's provider preserves its original credential grant.
        return DocumentResource.publish(source.provider, source.path, data,
            max_bytes=1024 * 1024, expected_revision=source.expected, cancelled=cancelled,
            after_publish=lambda revision: self.open(source.path))

    def save_metadata(self, reader, changes, *, cancelled=lambda: False):
        if not document_writable(self.provider, reader):
            raise PermissionError('This document is read-only.')
        if reader.kind == '.epub':
            from features.reading.epub import mutations
            document = reader.book
        else:
            from features.reading.comics.metadata import mutations
            document = reader.comic
        member, data = mutations.metadata_plan(document, changes)
        source = reader.source
        source.check()
        replace = getattr(source.provider, 'replace_archive_members', None)
        if replace is not None:
            replace(source.path, {member: data}, expected_revision=source.expected,
                    password=reader.password, cancelled=cancelled)
        else:
            _replace_local_metadata(source, mutations, member, data, reader.password or None, cancelled)
        from commonUtils.runtime.operations import MutationIncomplete, MutationResult
        try:
            return self.open(source.path, password=reader.password)
        except Exception as error:
            raise MutationIncomplete('Metadata was saved, but the document could not reopen. Keep your draft.',
                                     MutationResult(destination_published=True)) from error


def _replace_local_metadata(source, mutations, member, data, password, cancelled):
    from os import fsync
    from shutil import copymode
    from tempfile import TemporaryDirectory
    from commonUtils.archives.zip_access import archive_manifest, open_archive
    from commonUtils.runtime.resources.local import LocalFiles
    from commonUtils.runtime.streams.progress import ReadingProvider
    from services.documents.collection_drive import with_local_save_policy
    from services.documents.storage import document_transaction

    provider = source.provider
    if isinstance(provider, ReadingProvider):
        provider = provider.provider
    if (not isinstance(provider, LocalFiles) or type(provider)._physical is not LocalFiles._physical
            or provider.storage_namespace != 'local' or not DocumentPolicy.for_provider(provider).persistent):
        raise PermissionError('This storage does not support archive metadata edits.')
    provider = with_local_save_policy(provider)
    target = provider.root / provider.relative(source.path)
    with TemporaryDirectory(prefix='.metadata-', dir=target.parent) as directory:
        staged = Path(directory) / target.name
        expected = None

        def stage():
            nonlocal expected
            with source.open(source.path) as stream, open_archive(stream, password=password) as original:
                protection = password if any(member.flag_bits & 1 for member in original.infolist()) else None
                with open_archive(staged, 'x', password=protection) as output:
                    expected = mutations.rewrite_metadata(original, output, member, data, cancelled=cancelled)

        def verify():
            if archive_manifest(staged, password=password, cancelled=cancelled) != expected:
                raise ValueError('Archive content verification failed. The original was preserved.')
            with staged.open('r+b') as stream:
                copymode(target, staged)
                fsync(stream.fileno())

        document_transaction(stage=stage, verify=verify, validate=source.check,
            publish=lambda: provider.replace_created(staged, source.path, source.expected),
            cleanup=lambda: staged.unlink(missing_ok=True), cancelled=cancelled)
