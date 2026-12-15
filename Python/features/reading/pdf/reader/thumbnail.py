"""PDF page thumbnails on light or dark paper.

Dark paper inverts the page as the notebook editor inverts a PDF behind its
ink. Mobile ships no image library, so the inversion is drawn by the native
PDF renderer itself: the page is copied with white paper beneath it and a
white ``Difference`` fill above it, the same blend notebook thumbnails use for
their PDF backgrounds (``features/notebooks/documents/thumbnail.py``).
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from io import BytesIO

from services.documents.pdf.document import MAX_PDF, PDFDocument

_INVERT = '/PaperInvert'


def pdf_thumbnail(data, edge, *, dark=False, page=0):
    """PNG bytes of one page. A PDF that cannot be rewritten stays light."""
    if dark:
        PDFDocument.check_size(data, MAX_PDF)
        try:
            data, page = dark_page(data, page), 0
        except Exception:  # noqa: BLE001 - pypdf raises many types; the light page still shows
            pass
    return PDFDocument.render_page(data, page, edge=edge)


def dark_page(data, index=0):
    """A one-page PDF of page ``index`` on inverted paper."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    reader = PdfReader(BytesIO(data))
    if reader.is_encrypted:
        raise ValueError('Encrypted PDFs keep light thumbnails.')
    writer = PdfWriter()
    page = writer.add_page(reader.pages[index])
    box = page.mediabox
    width, height = float(box.width), float(box.height)
    fill = f'{float(box.left):g} {float(box.bottom):g} {width:g} {height:g} re f'

    def sheet(commands, states=None):
        # Merged content keeps its own coordinates; the sheet's box only sizes it.
        layer = writer.add_blank_page(width, height)
        if states:
            layer[NameObject('/Resources')][NameObject('/ExtGState')] = states
        stream = DecodedStreamObject()
        stream.set_data(commands.encode('ascii'))
        layer[NameObject('/Contents')] = writer._add_object(stream)
        return layer

    paper = sheet(f'q 1 g {fill} Q')
    invert = sheet(f'q {_INVERT} gs 1 g {fill} Q', DictionaryObject({
        NameObject(_INVERT): DictionaryObject({NameObject('/BM'): NameObject('/Difference')})}))
    page.merge_page(paper, over=False)
    page.merge_page(invert)
    # Keep only the inverted page.
    for _ in range(len(writer.pages) - 1):
        writer.remove_page(1)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()
