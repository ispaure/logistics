"""Paint filename changes as plain text with changed spans in bold."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from difflib import SequenceMatcher
from commonUtils.ui import pyside as qt


PREVIEW_FORMATS_ROLE = qt.Qt.ItemDataRole.UserRole + 1


def preview_details(original, proposed):
    opcodes = () if original == proposed else SequenceMatcher(
        None, original, proposed, autojunk=False).get_opcodes()
    removed = [original[start:end] for kind, start, end, _, _ in
               opcodes if kind == 'delete']
    tooltip = proposed + ('\nRemoved: ' + ' · '.join(removed) if removed else '')

    # QStyledItemDelegate displays newlines as line separators.
    displayed = proposed.replace('\n', '\u2028')
    if displayed != proposed:
        opcodes = SequenceMatcher(None, original, displayed, autojunk=False).get_opcodes()
    formats = []
    for kind, _, _, start, end in opcodes:
        if kind not in ('insert', 'replace') or start == end:
            continue
        span = qt.QTextLayout.FormatRange()
        # QTextLayout positions count UTF-16 units, including emoji surrogate pairs.
        span.start = len(displayed[:start].encode('utf-16-le')) // 2
        span.length = len(displayed[start:end].encode('utf-16-le')) // 2
        span.format.setFontWeight(qt.QFont.Weight.Bold)
        formats.append(span)
    return tooltip, tuple(formats)


def set_rename_preview(item, proposed):
    if item.text(1) == proposed:
        return
    tooltip, formats = preview_details(item.text(0), proposed)
    item.setText(1, proposed)
    item.setToolTip(1, tooltip)
    item.setData(1, PREVIEW_FORMATS_ROLE, formats)


class RenamePreviewDelegate(qt.QStyledItemDelegate):
    def paint(self, painter, option, index):
        styled = qt.QStyleOptionViewItem(option)
        self.initStyleOption(styled, index)
        text = styled.text
        styled.text = ''
        style = styled.widget.style() if styled.widget else qt.QApplication.style()
        style.drawControl(qt.QStyle.ControlElement.CE_ItemViewItem, styled, painter, styled.widget)
        rect = style.subElementRect(qt.QStyle.SubElement.SE_ItemViewItemText, styled, styled.widget)
        layout = qt.QTextLayout(text, styled.font)
        layout.setFormats(index.data(PREVIEW_FORMATS_ROLE) or ())
        settings = qt.QTextOption()
        settings.setWrapMode(qt.QTextOption.WrapMode.NoWrap)
        layout.setTextOption(settings)
        layout.beginLayout()
        line = layout.createLine()
        if line.isValid(): line.setLineWidth(rect.width())
        layout.endLayout()
        painter.save()
        painter.setClipRect(rect)
        selected = bool(styled.state & qt.QStyle.StateFlag.State_Selected)
        painter.setPen(styled.palette.color(qt.QPalette.ColorRole.HighlightedText if selected
                                            else qt.QPalette.ColorRole.Text))
        layout.draw(painter, qt.QPointF(rect.left(), rect.top() + (rect.height()-layout.boundingRect().height())/2))
        painter.restore()
