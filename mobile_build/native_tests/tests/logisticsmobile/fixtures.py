"""Tiny generated files for native app tests; no user documents or downloads."""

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
import struct
from zipfile import ZipFile
import zlib


def png_page():
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(b'\x00\xff\x00\x00\xff')) + chunk(b'IEND', b''))


def make_books(root, *, chapter_text="", second_chapter_text="", embed_cover=False):
    epub, comic = root / 'Fixture.epub', root / 'Fixture.cbz'
    with ZipFile(epub, 'w') as archive:
        archive.writestr('mimetype', 'application/epub+zip')
        archive.writestr('META-INF/container.xml', '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="book.opf" '
                        'media-type="application/oebps-package+xml"/></rootfiles></container>')
        archive.writestr('book.opf', '<package xmlns="http://www.idpf.org/2007/opf" '
                        'xmlns:dc="http://purl.org/dc/elements/1.1/"><metadata><dc:title>Native Fixture</dc:title>'
                        '</metadata><manifest><item id="one" href="one.xhtml" media-type="application/xhtml+xml"/>'
                        '<item id="two" href="two.xhtml" media-type="application/xhtml+xml"/>'
                        + ('<item id="cover" href="cover.png" media-type="image/png" properties="cover-image"/>'
                           if embed_cover else '') + '</manifest>'
                        '<spine><itemref idref="one"/><itemref idref="two"/></spine></package>')
        archive.writestr('one.xhtml', f'<html><body><h1>Native EPUB first</h1>{chapter_text}<script>bad()</script></body></html>')
        archive.writestr('two.xhtml', f'<html><body><h1>Native EPUB second</h1>{second_chapter_text}</body></html>')
        if embed_cover:
            archive.writestr('cover.png', png_page())
    with ZipFile(comic, 'w') as archive:
        archive.writestr('page10.png', png_page())
        archive.writestr('page2.png', png_page())
    return epub, comic


# Synthetic pyzipper WinZip AES-256 fixture; contains only a memory remote.
AES_CREDENTIALS = 'UEsDBBQAAQBjACcuTV3J2bwINgAAABgAAAALAAsAZml4dHVyZS50eHQBmQcAAQBBRQMIAJ7Y0pSWyQhai4Ta0J12uXz0ODn7tWsc5tNblcWra+jflD6LxE8HzcWxhN7eUoRY9Fl3gDAmjVBLAQIUAxQAAQBjACcuTV3J2bwINgAAABgAAAALAAsAAAAAAAAAAACAAQAAAABmaXh0dXJlLnR4dAGZBwABAEFFAwgAUEsFBgAAAAABAAEARAAAAGoAAAAAAA=='


async def capture_window(app, path):
    from pathlib import Path
    from .timings import measure
    from commonUtils.testing.screenshots import capture_window as capture_native_window
    for retries in (2, 1, 0):
        try:
            return await measure(app, 'screenshot', capture_native_window(app, path), filename=Path(path).name)
        except OSError as error:
            # Android PixelCopy ERROR_TIMEOUT means the compositor could not
            # acquire a buffer. Give it another frame while keeping the screen.
            if not retries or str(error) != 'The Android window screenshot failed: PixelCopy 2.':
                raise
            await asyncio.sleep(.25)




def ios_toolbar_items(controller, *, leading=False):
    """Read public native groups, including separately pinned completion items."""
    nav = controller.navigationItem
    groups = nav.leadingItemGroups if leading else nav.trailingItemGroups
    items = [item for group in groups for item in group.barButtonItems]
    if not leading and nav.pinnedTrailingGroup is not None:
        items.extend(nav.pinnedTrailingGroup.barButtonItems)
    return items


def assert_home_creator(app):
    view = app.routes.body('home').children[0]
    creator, = view._home_primary_buttons
    assert creator.enabled and creator.control_icon == 'compose'
    assert creator.accessible_name == 'New document'
    if not app.routes.apple:
        assert creator.parent is view._destination_actions[0]
        return

    from mobile.ui.fold_layout import is_iphone_duo
    from mobile.platform.ios.toolbar import vertical_edge
    adapter = app.native_host.adapter
    controller = adapter.content_controller('home')
    if is_iphone_duo() and (vertical_edge(adapter.controller) or vertical_edge(controller)):
        assert not adapter.navigation_for('home').isNavigationBarHidden() and creator.parent is None
        item = creator._ios_action_item
        assert item in ios_toolbar_items(controller)
        assert item.isEnabled() and str(item.accessibilityLabel) == 'New document'
    else:
        assert creator in view._destination_heading_state['buttons']
        assert creator.parent is not None


async def choose_creation_type(app, extension):
    """Select the format for unattended probes of the subsequent native screens."""
    await app.choose_document_type()
    picker = app.editor_picker()
    assert hasattr(picker, 'creation_choices'), dict(active=app.active_host,
        busy=app.cloud_busy, destination=app.native_host.state.destination,
        startup=getattr(app, '_startup_in_progress', None))
    picker.creation_type.value = next(label for label, ext in picker.creation_choices if ext == extension)
