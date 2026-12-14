"""Synthetic cache-only comic opened in a transient reader session for native probes."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION


async def fixture_reader(app, output, *, pages=1, right_to_left=False):
    """A cache-only comic and transient session; never an ordinary library import."""
    import struct
    import zlib
    from zipfile import ZipFile
    from commonUtils.runtime.resources.documents import LocalDocuments
    from mobile.libraries.imported_books import LibraryStore
    from mobile.reading.reader_sessions import ReaderController
    from mobile.reading.library_reader_controls import ReaderUI
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)
    width, height = 768, 1024
    pixels = (b'\x00' + b'\xe0\xe8\xf0\xff' * width) * height
    png = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0))
           + chunk(b'IDAT', zlib.compress(pixels)) + chunk(b'IEND', b''))
    archive = output / 'layout-fixture.cbz'
    with ZipFile(archive, 'w') as stream:
        for index in range(pages):
            stream.writestr(f'page{index:03}.png', png)
        if right_to_left:
            stream.writestr('ComicInfo.xml', '<ComicInfo><Manga>YesAndRightToLeft</Manga></ComicInfo>')
    store = LibraryStore(output / 'fixture-library')
    record = store.import_book(LocalDocuments(), archive)
    session = app.workspace.open('library', record['id'], 'comic', 'Layout check', transient=True)
    manager = app.reader_manager()
    owner = ReaderController(manager, session)
    manager.controllers[session.id] = owner
    owner.show_library()
    owner.library_store = store
    # Bypass the normal controller's persistent-import classification.
    await ReaderUI.open_book(owner, record['id'])
    return owner
