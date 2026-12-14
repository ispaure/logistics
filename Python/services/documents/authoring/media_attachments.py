"""Verified, non-replacing attachment copies for ordinary local Markdown drafts."""

import logging
import posixpath
import re
from dataclasses import dataclass
from hashlib import sha256
from pathlib import PurePosixPath
from types import SimpleNamespace
from urllib.parse import quote, unquote, urlsplit
from uuid import uuid4

from commonUtils.runtime.operations import check_cancelled
from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.runtime.resources.provider import capabilities
from commonUtils.runtime.streams import copy_stream, stream_signature
from services.documents.storage import DocumentPolicy, check_document_access, document_transaction

IMAGE_LIMIT = 8 * 1024 * 1024
VIDEO_LIMIT = 128 * 1024 * 1024
IMAGE_TYPES = {'.png': 'png', '.jpg': 'jpeg', '.jpeg': 'jpeg', '.gif': 'gif', '.webp': 'webp'}
VIDEO_TYPES = {'.mov', '.mp4', '.m4v'}
CHUNK_SIZE = 65536
LABEL = 'Add image or video…'
STALE = 'The document or editing position changed. Choose Add image or video again.'


def writable_destination(provider):
    access, policy = capabilities(provider), DocumentPolicy.for_provider(provider)
    return (isinstance(provider, LocalFiles) and provider.storage_namespace == 'local'
            and policy.persistent and policy.writable and access.create and access.rename and access.delete)


def bounded_copy(source, output, limit, *, cancelled):
    bounded = _BoundedInput(source, limit, cancelled)
    copy_stream(bounded, output, cancelled=cancelled)
    if not bounded.size:
        raise ValueError('The selected file is empty.')


class _BoundedInput:
    def __init__(self, stream, limit, cancelled):
        self.stream, self.limit, self.cancelled = stream, limit, cancelled
        self.size, self.digest = 0, sha256()

    def read(self, count):
        check_cancelled(self.cancelled)
        chunk = self.stream.read(min(count, self.limit - self.size + 1))
        self.size += len(chunk)
        if self.size > self.limit:
            raise ValueError(f'This attachment exceeds the {self.limit // (1024 * 1024)} MiB size limit.')
        self.digest.update(chunk)
        return chunk


@dataclass(frozen=True)
class Attachment:
    provider: object
    note: str
    path: str
    revision: object
    label: str
    image: bool

    @property
    def url(self):
        """A relative link from the note (``./photo.png``, ``../attachments/photo.png``)."""
        relative = posixpath.relpath(self.path, posixpath.dirname(self.note) or '.')
        relative = quote(relative, safe='/')
        return relative if relative.startswith('../') else './' + relative

    @property
    def markdown(self):
        label = re.sub(r'([\\\[\]`*_<>!|~&])', r'\\\1', self.label)
        return ('!' if self.image else '') + f'[{label}]({self.url})'

    def referenced(self, text):
        return self.url.removeprefix('./') in text or PurePosixPath(self.path).name in unquote(text)

    def remove(self):
        try:
            self.provider.remove_empty(self.path, self.revision)
        except FileNotFoundError:
            pass


def _verify_media(provider, path, suffix, size, cancelled):
    if suffix in IMAGE_TYPES:
        from commonUtils.formats.image_headers import gif_header, image_header
        with provider.open(path) as stream:
            data = stream.read(IMAGE_LIMIT + 1)
        header = (gif_header if suffix == '.gif' else image_header)(data, max_bytes=IMAGE_LIMIT)
        if header.format != IMAGE_TYPES[suffix] or (header.animated and header.format != 'gif'):
            raise ValueError('This image format does not match its filename or cannot be displayed.')
        if max(header.width, header.height) > 8192 or header.width * header.height > 16_000_000:
            raise ValueError('Image dimensions exceed the mobile 16-megapixel limit.')
    else:
        from features.video.tracks.chapters import read_media_bounds
        source = SimpleNamespace(path='attachment' + suffix, size=size, open=lambda: provider.open(path),
                                 check_access=lambda: check_document_access(provider))
        if not read_media_bounds(source, cancelled=cancelled).video:
            raise ValueError('Choose an MP4, MOV or M4V file with a supported video track.')


def copy_attachment(provider, note, expected, selected, *, cancelled, folder=None):
    """Copy an opened picker stream through document staging and verify its bytes.

    The copy goes next to the note, or into ``folder`` (an existing folder of
    the same storage, such as a Notes Library's attachment folder).
    """
    if not writable_destination(provider):
        raise PermissionError('Add image or video requires a writable ordinary local folder.')
    note = provider.relative(note)
    parent = posixpath.dirname(note) if folder is None else provider.relative(folder)
    stage_path = posixpath.join(parent, '.logistics-attachment-' + uuid4().hex)
    picker, reference = selected
    with picker.open(reference) as (name, stream):
        if (not name or name.startswith('.') or '/' in name or '\\' in name
                or any(ord(char) < 32 or ord(char) == 127 for char in name)):
            raise ValueError('The attachment needs a visible, valid filename.')
        path = PurePosixPath(name)
        suffix = path.suffix.lower()
        if suffix not in IMAGE_TYPES and suffix not in VIDEO_TYPES:
            raise ValueError('Choose a PNG, JPEG, GIF, WebP, MP4, MOV or M4V file.')
        source = _BoundedInput(stream, IMAGE_LIMIT if suffix in IMAGE_TYPES else VIDEO_LIMIT, cancelled)
        staged = None
        attachment = None

        def validate():
            check_document_access(provider)
            if provider.entry(note)['revision'] != expected:
                raise ValueError(STALE)

        def stage():
            nonlocal staged
            provider.create_file(stage_path, source, cancelled=cancelled)
            staged = provider.entry(stage_path)['revision']

        def verify():
            with provider.open(stage_path) as incoming:
                size, digest = stream_signature(incoming, cancelled=cancelled, max_bytes=source.limit)
            if not size or size != source.size or digest != source.digest.hexdigest():
                raise ValueError('Attachment verification failed.')
            _verify_media(provider, stage_path, suffix, source.size, cancelled)
            if provider.entry(stage_path)['revision'] != staged:
                raise ValueError('Attachment staging changed during verification.')

        def publish():
            nonlocal staged, attachment
            for index in range(1, 1001):
                name_at_destination = name if index == 1 else f'{path.stem} ({index}){path.suffix}'
                target = posixpath.join(parent, name_at_destination)
                check_cancelled(cancelled)
                try:
                    provider.rename(stage_path, target)
                except FileExistsError:
                    continue
                published = provider.entry(target)['revision']
                if published[:4] != staged[:4]:
                    raise ValueError('The attachment changed during publication.')
                staged = None
                attachment = Attachment(provider, note, target, published, name, suffix in IMAGE_TYPES)
                return
            raise ValueError('Choose an attachment with a different filename.')

        def cleanup():
            if staged is not None:
                try:
                    provider.remove_empty(stage_path, staged)
                except FileNotFoundError:
                    pass

        document_transaction(stage=stage, verify=verify, validate=validate, publish=publish,
                             cleanup=cleanup, cancelled=cancelled)
        return attachment


class _PastedPicker:
    """The picker interface ``copy_attachment`` reads, over pasted bytes."""

    def __init__(self, name, data):
        self.name, self.data = name, data

    def open(self, reference):
        from contextlib import contextmanager
        from io import BytesIO

        @contextmanager
        def opened():
            yield self.name, BytesIO(self.data)
        return opened()


def save_pasted(provider, note, expected, picture, *, cancelled, folder=None):
    """Save a pasted picture (a ``PastedFile``) like a picked one: staged, verified,
    never replacing a file, next to the note or in ``folder``."""
    return copy_attachment(provider, note, expected, (_PastedPicker(picture.name, picture.data), None),
                           cancelled=cancelled, folder=folder)


class AttachmentDraft:
    """Retain undo/redo assets until save or retirement, then relinquish ownership."""

    def __init__(self):
        self.pending = []
        self.busy = False
        self.generation = 0

    def saved(self, text):
        self.pending[:] = [asset for asset in self.pending if not asset.referenced(text)]

    def retire(self):
        assets, self.pending = self.pending, []
        for asset in assets:
            try:
                # Keep anything another writer saved or altered. Never scan or
                # sweep assets from other drafts or application runs.
                try:
                    with asset.provider.open(asset.note) as stream:
                        data = stream.read(8 * 1024 * 1024 + 1)
                    if len(data) > 8 * 1024 * 1024:
                        continue
                    from commonUtils.persistence.text import decode_bytes
                    text = decode_bytes(data).text
                except FileNotFoundError:
                    text = ''
                if not asset.referenced(text):
                    asset.remove()
            except (OSError, ValueError):
                logging.getLogger(__name__).warning('A draft attachment was left in its document folder.')


def relative_video(note, target):
    parsed = urlsplit(target)
    name = unquote(parsed.path)
    if (parsed.scheme or parsed.netloc or parsed.query or parsed.fragment
            or not name.startswith('./') or '/' in name[2:] or '\\' in name
            or name[2:].startswith('.') or PurePosixPath(name).suffix.lower() not in VIDEO_TYPES):
        return None
    return posixpath.join(posixpath.dirname(note), name[2:])


def preview_video_links(html, note):
    """Route supported sibling video links through the host preview delegate."""
    from html import unescape

    def route(match):
        target = unescape(match[1])
        if relative_video(note, target) is not None:
            return 'href="?attachment=' + quote(target, safe='') + '"'
        return match[0]

    return re.sub(r'href="([^"]*)"', route, html)
