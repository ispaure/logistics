"""Lend the PDF reader to other features' screens through the shared document layer.

Notes Library shows PDFs inline in its file preview with this reader; it finds
it in ``services.documents.embedded_readers`` and never imports this feature.
"""

from services.documents import embedded_readers

DESKTOP_READER = 'features.reading.pdf.reader.desktop.reader_view:PDFReaderView'
MOBILE_READER = 'features.reading.pdf.reader.mobile.embedded'


def install():
    embedded_readers.provide('pdf', 'desktop', DESKTOP_READER)
    embedded_readers.provide('pdf', 'mobile', MOBILE_READER)
