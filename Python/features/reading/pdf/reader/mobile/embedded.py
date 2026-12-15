"""The parts another feature's screen uses to show a PDF inline: the page bar and the continuous scroll.

Found through ``services.documents.embedded_readers`` (kind ``pdf``, platform ``mobile``).
"""

from .continuous import PDFScroll, page_ratios, render_page
from .page_bar import PDFPageBar

__all__ = ('PDFPageBar', 'PDFScroll', 'page_ratios', 'render_page')
