"""Self-contained EPUB fixtures; no downloaded or user books are required."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import struct
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED
import zlib


def make_book(path, *, version='3.0', nav=True):
    package = f'''<?xml version="1.0" encoding="UTF-8"?>
    <package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/"
       xmlns:custom="urn:books-test" version="{version}" unique-identifier="book-id">
      <metadata><dc:identifier id="book-id">urn:test:book</dc:identifier>
        <dc:title id="title">Sample Book</dc:title><dc:creator id="author">One Author</dc:creator>
        <dc:language>en</dc:language><dc:subject>Fiction</dc:subject>
        <meta property="file-as" refines="#author">Author, One</meta>
        <meta property="custom:keep">Preserve me</meta><!-- custom comment --></metadata>
      <manifest><item id="one" href="Text/one.xhtml" media-type="application/xhtml+xml"/>
        <item id="two" href="Text/two.xhtml" media-type="application/xhtml+xml"/>
        <item id="nav" href="nav.xhtml" properties="{'nav' if nav else ''}" media-type="application/xhtml+xml"/>
        <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/></manifest>
      <spine toc="ncx"><itemref idref="one"/><itemref idref="two"/></spine>
    </package>'''
    with ZipFile(path, 'w', compression=ZIP_DEFLATED) as archive:
        archive.comment = b'keep archive comment'
        archive.writestr('mimetype', b'application/epub+zip', compress_type=ZIP_STORED)
        archive.writestr('META-INF/container.xml', '''<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
          <rootfiles><rootfile full-path="OPS/book.opf" media-type="application/oebps-package+xml"/></rootfiles></container>''')
        archive.writestr('OPS/book.opf', package)
        archive.writestr('OPS/nav.xhtml', '''<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
          <body><nav epub:type="toc"><ol><li><a href="Text/one.xhtml">First chapter</a>
          <ol><li><a href="Text/one.xhtml#nested">Nested section</a></li></ol></li>
          <li><a href="Text/two.xhtml">Second chapter</a></li></ol></nav></body></html>''')
        archive.writestr('OPS/toc.ncx', '''<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap>
          <navPoint><navLabel><text>NCX first</text></navLabel><content src="Text/one.xhtml"/>
          <navPoint><navLabel><text>NCX nested</text></navLabel><content src="Text/one.xhtml#nested"/></navPoint></navPoint>
          <navPoint><navLabel><text>NCX second</text></navLabel><content src="Text/two.xhtml"/></navPoint></navMap></ncx>''')
        archive.writestr('OPS/Text/one.xhtml', '''<html xmlns="http://www.w3.org/1999/xhtml"><head><style>body{color:red}</style>
          <script>danger()</script></head><body style="color:red;font-size:2px"><h1>First chapter</h1><p>HELLO world.</p>
          <h2 id="nested">Nested section</h2><p>More text.</p><a href="two.xhtml">Next</a></body></html>''')
        archive.writestr('OPS/Text/two.xhtml', '''<html xmlns="http://www.w3.org/1999/xhtml"><body><h1>Second chapter</h1>
          <p>Another chapter.</p></body></html>''')
        archive.writestr('OPS/unknown.dat', b'untouched\x00bytes')
    return path


def isolate_appearance(test, folder):
    """Popup controls save settings; tests must never write real user overrides."""
    from unittest.mock import patch
    from commonUtils.configuration.layered import LayeredSettings
    from features.reading.config import settings as reader_settings
    shared = LayeredSettings(folder / 'shared-defaults.ini', folder / 'shared-personal.ini')
    books = LayeredSettings(folder / 'books-defaults.ini', folder / 'books-personal.ini')
    shared.defaults.write_text('[Styling]\nreading_font_family_str =\nreading_font_size_int = 15\n')
    books.defaults.write_text('[Reader]\ntheme_mode = sepia\nline_spacing_int = 150\nreading_width_int = 820\n')
    stores = patch.object(reader_settings, 'appearance_store', side_effect=lambda key: shared if key.startswith('font_') else books)
    stores.start(); test.addCleanup(stores.stop)
    def read(section, key, fallback, **kwargs):
        value = (shared if section == 'Styling' else books).values().get((section, key), fallback)
        return int(value) if type(fallback) is int else value
    values = patch.object(reader_settings, 'get_setting', side_effect=read)
    values.start(); test.addCleanup(values.stop)
    return shared, books


def png_page():
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(b'\x00\xff\x00\x00\xff')) + chunk(b'IEND', b''))
