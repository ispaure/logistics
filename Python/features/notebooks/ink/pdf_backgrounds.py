"""PDF notebook source decryption, rendered page-background cache and page links for the editor."""

from pathlib import Path

from ..documents.notebook import DESKTOP_MAX_ARCHIVE


PDF_BACKGROUND_BYTES = 12 * 1024 * 1024
PDF_BACKGROUND_PAGES = 3


class PDFBackgroundsMixin:
    """Editor behaviour for a notebook's PDF member; the editor owns the cache state."""

    def background_key(self, page_index):
        book = self.notebook
        if book.content.get('fileType') != 'pdf' or not 0 <= page_index < len(book.pages):
            return None
        index = book.pages[page_index].record.get('redir', {}).get('value', -1)
        data = self.pdf_data() if index >= 0 else None
        return (data, index) if data is not None else None

    @staticmethod
    def render_background(key):
        from base64 import b64encode
        from services.documents.pdf.document import PDFDocument

        data, index = key
        return 'data:image/png;base64,' + b64encode(
            PDFDocument.render_page(data, index, max_bytes=DESKTOP_MAX_ARCHIVE)).decode('ascii')

    def cached_background(self, key):
        return self._backgrounds.get(key)

    def cache_background(self, key, image, *, keep=None):
        if keep is not None and key != keep:
            # Lookahead cannot evict the page already being displayed.
            if len(image) + len(self._backgrounds.get(keep, '')) > PDF_BACKGROUND_BYTES:
                return
        self._backgrounds[key] = image
        self._backgrounds.move_to_end(key)
        while len(self._backgrounds) > 1 and (len(self._backgrounds) > PDF_BACKGROUND_PAGES or
                sum(map(len, self._backgrounds.values())) > PDF_BACKGROUND_BYTES):
            oldest = next(candidate for candidate in self._backgrounds if candidate not in (keep, key))
            del self._backgrounds[oldest]

    def background(self):
        key = self.background_key(self.index)
        if key is None:
            return None
        image = self.cached_background(key)
        if image is None:
            image = self.render_background(key)
            self.cache_background(key, image)
        else:
            self._backgrounds.move_to_end(key)
        return image

    def pdf_data(self, password=None):
        """Decrypt solely for rendering; retain encrypted source bytes on Save."""
        from io import BytesIO
        from pypdf import PdfReader, PdfWriter
        if self.notebook.content.get('fileType') != 'pdf':
            self._locked_pdf = None
            return None
        data = self.notebook.members[self.notebook.id + '.pdf']
        if isinstance(data, Path):
            return data  # Large views validate encryption at extraction.
        if self._locked_pdf is not None and self._locked_pdf != data:
            self._locked_pdf = None
        if password is None and self._locked_pdf is not None:
            return None
        # Structural recovery re-reads unchanged members into fresh byte objects.
        # Keep the session unlock only for identical encrypted PDF contents.
        if self._unlocked_pdf and self._unlocked_pdf[0] == data:
            return self._unlocked_pdf[1]
        from ..documents.pdf_crypto import enable_aes
        enable_aes()
        reader = PdfReader(BytesIO(data))
        if not reader.is_encrypted:
            self._locked_pdf = None
            self._unlocked_pdf = (data, data)
            return data
        if not reader.decrypt(password if password is not None else ''):
            if password is not None:
                raise ValueError('Incorrect PDF password. Try again.')
            self._locked_pdf = data
            return None
        self._locked_pdf = None
        writer = PdfWriter(clone_from=reader)
        output = BytesIO()
        writer.write(output)
        self._unlocked_pdf = (data, output.getvalue())
        return self._unlocked_pdf[1]

    def page_links(self):
        from services.documents.pdf.links import PDFLinkIndex
        data = self.pdf_data()
        if data is None or isinstance(data, Path):
            return []
        pages = self.notebook.pages
        source = pages[self.index].record.get('redir', {}).get('value', -1)
        if source < 0:
            return []
        targets = {}
        for i, page in enumerate(pages):
            targets.setdefault(page.record.get('redir', {}).get('value', -1), i)
        if self._pdf_link_index is None or self._pdf_link_index.data is not data:
            self._pdf_link_index = PDFLinkIndex(data)
            self._pdf_links = (None, [])
        if self._pdf_links[0] != source:
            self._pdf_links = (source, self._pdf_link_index.safe_page_links(source))
        return [dict(rect=link['rect'], index=targets[link['index']])
                for link in self._pdf_links[1] if link['index'] in targets]

    def prepare_pdf(self):
        """Warm the current page's PDF metadata before mounting the canvas."""
        self.pdf_data()
        self.page_links()
