"""Reversible notebook commands independent of hosts and storage backends."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from collections import OrderedDict
from contextlib import contextmanager
from copy import copy, deepcopy
from io import BytesIO
from pathlib import Path

from .protocol import validate_action, RecoveryIncomplete
from .native_ink import WIDTH, HEIGHT, TOOLS, COLORS, notebook_ink_height
from ..documents.notebook import DESKTOP_MAX_ARCHIVE
from .brushes import (
    BRUSHES, DARK_INK_COLORS, EXPANDED_BRUSHES, EXPANDED_INK_SCALE, HIGHLIGHTS, HIGHLIGHT_IDS,
    NATIVE_HIGHLIGHTS, PALETTE, SHADERS, WIDTHS, pdf_fit_brushes,
)
from .pdf_backgrounds import PDFBackgroundsMixin
from .selection_edits import SelectionEditsMixin


MOVE_PDF_VIEWPORT = (954, 1696)


@contextmanager
def _pdf_reader(data):
    from pypdf import PdfReader
    stream = data.open('rb') if isinstance(data, Path) else BytesIO(data)
    with stream:
        yield PdfReader(stream)


class Editor(PDFBackgroundsMixin, SelectionEditsMixin):
    def __init__(self, notebook, checkpoint=lambda book: None, *, checkpoint_stroke=None, capture_clipboard=None):
        self.notebook = notebook
        self.checkpoint = checkpoint
        self.checkpoint_stroke = checkpoint_stroke
        self.capture_clipboard = capture_clipboard
        self.checkpoint_unconfirmed = False
        self.index = 0
        self.brush_colors = {}
        self.brush_intensities = {}
        self.eraser_kind = 'partial'
        self.snap_to_text = False
        self.working_brush = None
        self.undo = []
        self.redo = []
        self._selection_clipboard = []
        self._selection_ids = []
        self._backgrounds = OrderedDict()
        self._unlocked_pdf = None
        self._locked_pdf = None  # Encrypted source bytes only; never a password.
        self._pdf_geometry = (None, None)
        self._pdf_link_index = None
        self._pdf_links = (None, [])

    def expanded_pdf_layout(self):
        content = self.notebook.content
        return content.get('fileType') == 'pdf' and content.get('formatVersion') == 2 and content.get('zoomMode') == 'fitToHeight'

    def expanded_ink(self):
        return self.expanded_pdf_layout() and self.pdf_bounds() is not None

    def pdf_fit_ink_scale(self, bounds):
        content = self.notebook.content
        width, height = MOVE_PDF_VIEWPORT
        if (bounds is None or content.get('formatVersion') != 2 or content.get('zoomMode') != 'bestFit'
                or content.get('orientation', 'portrait') != 'portrait'
                or bounds['width'] * height < bounds['height'] * width):
            return None
        # The tablet stores width relative to its initial PDF fit at 227 dpi.
        # pdf_bounds uses 226 dpi for scene coordinates. Pinch zoom is display-only.
        return bounds['width'] * (227 / 226) / width

    def eraser_scale(self):
        return EXPANDED_INK_SCALE if self.expanded_ink() else 1

    def pdf_bounds(self, page_index=None, *, reader=None):
        """Place physical-size backgrounds in the original native ink units."""
        book = self.notebook
        if book.content.get('fileType') != 'pdf':
            return None
        page_index = self.index if page_index is None else page_index
        index = book.pages[page_index].record.get('redir', {}).get('value', -1)
        if index < 0:
            return None
        data = self.pdf_data()
        if data is None:
            return None
        key = (data, index)
        if self._pdf_geometry[0] != key:
            import math
            from ..remarkable.export import PDF_SCALE
            if reader is None:
                with _pdf_reader(data) as opened:
                    return self.pdf_bounds(page_index, reader=opened)
            marked_export = reader.metadata and reader.metadata.get('/LogisticsNativeUnits') == '226'
            native_layout = (book.content.get('formatVersion') == 2 and
                             book.content.get('zoomMode') in ('bestFit', 'fitToHeight'))
            if not marked_export and not native_layout:
                self._pdf_geometry = (key, None)
                return None
            # For native PDFs the legacy zoom dimensions do not describe the paper.
            page = reader.pages[index]
            width = float(page.cropbox.width) * page.user_unit / PDF_SCALE
            height = float(page.cropbox.height) * page.user_unit / PDF_SCALE
            if page.rotation % 180:
                width, height = height, width
            if any(not math.isfinite(v) or not 0 < v <= 1_000_000 for v in (width, height)):
                raise ValueError('Invalid or oversized PDF page dimensions.')
            self._pdf_geometry = (key, dict(x=(WIDTH - width) / 2, y=0, width=width, height=height))
        return self._pdf_geometry[1]

    def page_height(self):
        bounds = self.pdf_bounds()
        if self.notebook.content.get('fileType') == 'notebook':
            return notebook_ink_height(self.notebook.page(self.index))
        return max(HEIGHT, bounds['height']) if bounds else HEIGHT

    def canvas_left(self):
        # The notebook model uses the legacy center at WIDTH / 2 even when
        # imported ink extends to negative x or past WIDTH. The canvas starts
        # at its visible left edge; the archive keeps the original coordinates.
        bounds = self.pdf_bounds()
        return min(0, bounds['x']) if bounds else 0

    def canvas_stroke(self, stroke):
        payload = stroke.payload()
        left = self.canvas_left()
        if left:
            payload['points'] = [[x - left, y, pressure, width] for x, y, pressure, width in payload['points']]
        return payload

    @staticmethod
    def native_action(action, left):
        if not left:
            return action
        op = action['op']
        if op == 'erase' and 'points' in action:
            return dict(action, points=[[x + left, y, pressure] for x, y, pressure in action['points']])
        if op in ('paste-image', 'paste-cutout', 'image-transform'):
            from .native_images import validate_corners
            validate_corners(action['corners'])
            return dict(action, corners=[[x + left, y] for x, y in action['corners']])
        if op == 'transform':
            return dict(action, cx=action.get('cx', 0) + left)
        return action

    def page_previews(self, start):
        from .previews import page_previews
        data = self.pdf_data()
        if data is None:
            return page_previews(self.notebook, start)
        from base64 import b64encode
        from services.documents.pdf.document import PDFDocument
        from .previews import THUMBNAIL_EDGE

        pdf = PDFDocument(data, max_bytes=DESKTOP_MAX_ARCHIVE)
        try:
            with _pdf_reader(data) as reader, pdf.open() as renderer:
                def artwork(index):
                    if 0 <= index < renderer.count:
                        try:
                            png = renderer.render(index, edge=THUMBNAIL_EDGE)
                        except (OSError, ValueError):
                            return None
                        return 'data:image/png;base64,' + b64encode(png).decode('ascii')

                return page_previews(self.notebook, start, pdf_artwork=artwork,
                                     pdf_bounds=lambda index: self.pdf_bounds(index, reader=reader))
        finally:
            pdf.close()

    def snapshot(self):
        book = self.notebook
        pages = []
        for page in book.pages:
            item = copy(page)
            item.record = deepcopy(page.record)
            if item.ink is not None:
                item.ink = copy(item.ink)
                item.ink.strokes = list(item.ink.strokes)
                item.ink.images = list(item.ink.images)
                item.ink.image_resources = list(item.ink.image_resources)
            pages.append(item)
        return pages, dict(book.members), deepcopy(book.metadata), self.index

    def restore(self, snapshot):
        book = self.notebook
        pages, members, metadata, index = snapshot
        # Ink-only history can reuse the already published archive and page blobs.
        structure_changed = (len(book.pages) != len(pages) or book.members != members
                             or any((a.id, a.record, a.template) != (b.id, b.record, b.template)
                                    for a, b in zip(book.pages, pages)))
        book.pages, book.members, book.metadata, self.index = pages, members, metadata, index
        book.structure_dirty |= structure_changed
        book.metadata_dirty = True

    def apply(self, action):
        op = validate_action(action)
        self._selection_ids = []
        if op == 'copy-strokes':
            self._selection_clipboard = self.copy_selection(action['ids'])
            self._selection_ids = [item.id for item, _ in self._selection_clipboard]
        elif op == 'unlock-pdf':
            self.pdf_data(action['password'])
        elif op == 'page':
            index = action['index']
            if type(index) is not int or not 0 <= index < len(self.notebook.pages):
                raise ValueError('Invalid page number.')
            self.index = index
        elif op == 'undo':
            self._apply_history(self.undo, self.redo)
        elif op == 'redo':
            self._apply_history(self.redo, self.undo)
        else:
            self._apply_edit(op, action)

    @contextmanager
    def _checkpoint_transaction(self, retain, *, stroke_page=None):
        previous = self.snapshot()
        checkpoint_error = None
        try:
            yield
            if self.checkpoint_unconfirmed or stroke_page is None or self.checkpoint_stroke is None:
                self.checkpoint(self.notebook)
            else:
                self.checkpoint_stroke(self.notebook, stroke_page)
        except RecoveryIncomplete as error:
            self.checkpoint_unconfirmed = error.published is not True
            checkpoint_error = error
        except Exception:
            self.restore(previous)
            raise
        else:
            self.checkpoint_unconfirmed = False

        # Reconcile retained state before surfacing a recovery error.
        retain(previous)
        if checkpoint_error is not None:
            raise checkpoint_error

    def _apply_history(self, source, target):
        if not source:
            return

        def retain(previous):
            source.pop()
            target.append(previous)

        with self._checkpoint_transaction(retain):
            self.restore(source[-1])

    def copy_page_from(self, source, index):
        """Append a page to this live draft and make the copy undoable."""
        with self._checkpoint_transaction(self._retain_edit):
            self.notebook.copy_page(source, index)

    def _retain_edit(self, previous):
        self.undo.append(previous)
        del self.undo[:-50]
        self.redo.clear()

    def _apply_edit(self, op, action):
        selection_ids = []
        pasted_indexes = []
        clipboard = self._selection_clipboard

        def retain(previous):
            self._selection_clipboard = clipboard
            if pasted_indexes:
                # Recovery may reload the page and assign native scene IDs.
                ink = self.notebook.page(self.index)
                self._selection_ids = [getattr(ink, group)[i].id for group, i in pasted_indexes]
            else:
                self._selection_ids = selection_ids
            self._retain_edit(previous)

        with self._checkpoint_transaction(retain, stroke_page=self.index if op == 'stroke' else None):
            left = self.canvas_left()
            right = WIDTH - left
            height = self.page_height()
            action = self.native_action(action, left)
            ink = self.notebook.page(self.index)
            if op == 'cut-strokes':
                if ink.warning:
                    raise ValueError(ink.warning)
                clipboard = self.copy_selection(action['ids'])
                self.remove_selection(ink, {item.id for item, _ in clipboard})
            elif op == 'paste-strokes':
                self._paste_selection(ink, clipboard, pasted_indexes, left, right, height)
                if action.get('single_use') is True:
                    clipboard = []
            elif op == 'transform':
                self._transform_selection(ink, action, left, right, height)
                selection_ids = action['ids']
            else:
                self._edit_document(op, action, ink, left, right, height)

    def _edit_document(self, op, action, ink, left, right, height):
        if op == 'stroke':
            ink.add(action['points'], action.get('tool', 17), action.get('color', 0),
                    action.get('width', 2), action.get('layer'), page_height=height,
                    x_bounds=(left, right), x_offset=left, expanded=self.expanded_ink(),
                    pdf_fit_scale=self.pdf_fit_ink_scale(self.pdf_bounds()))
        elif op == 'paste-image':
            from .native_images import paste
            paste(self.notebook, self.index, action)
        elif op == 'paste-cutout':
            from .native_images import paste_picture
            if self.capture_clipboard is None:
                raise ValueError('Capture or copy an image first.')
            paste_picture(self.notebook, self.index, self.capture_clipboard.read(action['clipboard_id']), action)
        elif op == 'highlight-text':
            from services.documents.pdf.document import PDFDocument
            from .native_ink import MAX_HIGHLIGHT_RECTS
            key = self.background_key(self.index)
            if key is None:
                raise ValueError('Open a page with selectable PDF text.')
            text, rectangles = PDFDocument.select_text(*key, action['start'], action['end'],
                                                       max_bytes=self.notebook.max_bytes)
            if not text.strip() or not rectangles:
                raise ValueError('Drag across selectable PDF text to highlight it.')
            if len(text) > 32000 or len(rectangles) > MAX_HIGHLIGHT_RECTS:
                raise ValueError('Select a shorter range of text.')
            bounds = self.pdf_bounds()
            if bounds is None:
                with _pdf_reader(key[0]) as reader:
                    page = reader.pages[key[1]]
                    w, h = float(page.cropbox.width), float(page.cropbox.height)
                    if page.rotation % 180:
                        w, h = h, w
                scale = min(WIDTH / w, HEIGHT / h)
                bounds = dict(x=(WIDTH - w * scale) / 2, y=(HEIGHT - h * scale) / 2,
                              width=w * scale, height=h * scale)
            x, y, w, h = (bounds[k] for k in ('x', 'y', 'width', 'height'))
            ink.add_text_highlight(text, [(x + l * w, y + t * h, rw * w, rh * h)
                                         for l, t, rw, rh in rectangles], action['color'], action['layer'])
        elif op == 'image-transform':
            from .native_images import validate_corners
            validate_corners(action['corners'])
            if ink.warning:
                raise ValueError(ink.warning)
            shown = {key for key, _, visible in ink.layers if visible}
            if not any(p.id == action['id'] and p.layer in shown for p in ink.images):
                raise ValueError('Select a visible image.')
            ink.images = [type(p)(p.id, p.layer, p.resource, deepcopy(action['corners']))
                          if p.id == action['id'] else p for p in ink.images]
        elif op == 'arrange-image':
            self._arrange_image(ink, action)
        elif op == 'delete-image':
            if ink.warning:
                raise ValueError(ink.warning)
            ink.images = [p for p in ink.images if p.id != action['id']]
        elif op == 'add-layer':
            ink.add_layer(action['name'])
        elif op == 'move-layer':
            ink.move_layer(action['layer'], action['target'], after=action['after'])
        elif op == 'delete-layer':
            ink.delete_layer(action['layer'])
        elif op == 'layer-visible':
            if ink.warning:
                raise ValueError(ink.warning)
            ink.layers = [(key, name, bool(action['visible']) if key == action['layer'] else shown)
                          for key, name, shown in ink.layers]
        elif op == 'erase':
            self._erase(ink, action, left, right, height)
        else:
            self._edit_structure(op, action)

    def _edit_structure(self, op, action):
        book = self.notebook
        if op == 'add-page':
            from .templates import inherit
            current = book.pages[self.index]
            new_page = book.add_page(self.index + 1)
            self.index += 1
            if book.content.get('fileType') != 'pdf':
                inherit(book, current, new_page)
        elif op == 'template':
            from .templates import select
            select(book, self.index, action['name'], action['format'], action['visible'],
                   lock_size=action.get('fixed_size', False))
        elif op == 'update-template':
            from .templates import update_template
            page = book.pages[self.index]
            if page.id != action['page_id']:
                raise ValueError('The active page changed. Reopen the template picker to update the layout.')
            update_template(book, page)
        elif op == 'duplicate-page':
            book.copy_page(book, self.index, self.index + 1)
            self.index += 1
        elif op == 'delete-page':
            book.delete_page(self.index)
            self.index = min(self.index, len(book.pages) - 1)
        elif op == 'move-page':
            book.move_page(self.index, action['index'])
            self.index = action['index']
        elif op == 'rename':
            name = action['name'].strip()
            if not name or len(name) > 120 or any(ord(c) < 32 or c in '/\\' for c in name):
                raise ValueError('Choose a notebook name of 1–120 characters without slashes.')
            book.metadata['visibleName'] = name
            book.metadata_dirty = True
        else:
            raise ValueError('Unknown notebook command.')

    def state(self):
        from .templates import (
            CATALOG, TEMPLATE_NOTICE, TemplatePDF, artwork_background, description, fixed_size, page_artwork, settings,
            template_name, template_requires_pdf, template_updates, view_bounds,
        )
        ink = self.notebook.page(self.index)
        page = self.notebook.pages[self.index]
        paper = settings(self.notebook, page)
        preset = template_name(page.template)
        updates = template_updates(self.notebook, preset)
        pdf = self.notebook.content.get('fileType') == 'pdf'
        mapped_pdf = pdf and page.record.get('redir', {}).get('value', -1) >= 0
        artwork = page_artwork(self.notebook, page, paper)
        template_preview = None if mapped_pdf else artwork_background(artwork)
        template_available = artwork is not None and (mapped_pdf or not isinstance(artwork, TemplatePDF) or template_preview is not None)
        template_description = ('This document has fixed PDF backgrounds. Notebook template changes are unavailable.'
            if pdf else description(page.template, artwork_available=template_available))
        from .native_images import image_payloads
        locked = pdf and self.pdf_data() is None
        paper_bounds = self.pdf_bounds()
        expanded = self.expanded_pdf_layout() and paper_bounds is not None
        fit_scale = self.pdf_fit_ink_scale(paper_bounds)
        brushes = EXPANDED_BRUSHES if expanded else BRUSHES
        if fit_scale is not None:
            brushes = pdf_fit_brushes(fit_scale)
        move_paper = view_bounds([], True)
        compact_paper = move_paper
        if expanded:
            from ..remarkable.export import PDF_SCALE
            compact_paper = dict(width=MOVE_PDF_VIEWPORT[0] / PDF_SCALE, height=MOVE_PDF_VIEWPORT[1] / PDF_SCALE)
        left = self.canvas_left()
        images = image_payloads(self.notebook, self.index)
        if left:
            paper_bounds = dict(paper_bounds, x=paper_bounds['x'] - left)
            for image in images:
                image['corners'] = [[x - left, y] for x, y in image['corners']]
        from services.documents.pdf.document import PDFDocument
        return dict(stroke_clipboard=bool(self._selection_clipboard), selection_ids=self._selection_ids, links=self.page_links() if pdf and not locked else [], password_required=locked, images=images,
                    text_highlights=[item.payload(left) for item in ink.text_highlights],
                    snap_to_text=self.snap_to_text,
                    working_brush=self.working_brush,
                    can_snap_to_text=mapped_pdf and not locked and PDFDocument.can_select_text(),
                    scene_order=ink.order, page_id=page.id, name=self.notebook.name, index=self.index, count=len(self.notebook.pages),
                    width=WIDTH - 2 * left, height=self.page_height(), pdf_paper=paper_bounds, tools=TOOLS, colors=COLORS,
                    template_bounds=None if pdf else view_bounds([]),
                    template_background_bounds=artwork.bounds if isinstance(artwork, TemplatePDF) else None,
                    fit_pdf_page=paper_bounds is not None and not expanded,
                    brushes=brushes, palette=PALETTE,
                    dark_ink_colors=DARK_INK_COLORS, highlights=HIGHLIGHTS,
                    highlight_ids=HIGHLIGHT_IDS, native_highlights=NATIVE_HIGHLIGHTS,
                    shaders=SHADERS, widths=WIDTHS, eraser_scale=self.eraser_scale(),
                    strokes=[self.canvas_stroke(s) for s in ink.strokes], layers=ink.layers,
                    warning=ink.warning, template=page.template,
                    template_name=preset,
                    templates=CATALOG, template_notice=TEMPLATE_NOTICE, template_description=template_description,
                    template_settings=paper, template_editable=not pdf,
                    template_fixed_size=not pdf and fixed_size(self.notebook, page),
                    template_available=template_available,
                    template_update_pages=sum(item.template in updates for item in self.notebook.pages) if updates else 0,
                    template_requires_pdf=not pdf and template_requires_pdf(self.notebook, page, paper),
                    hidden_template_preview=template_preview if not pdf and not paper['visible'] else None,
                    move_paper=move_paper, compact_paper=compact_paper,
                    background=self.background() if mapped_pdf else template_preview if paper['visible'] else None,
                    undo=bool(self.undo), redo=bool(self.redo))
