"""Desktop notebook creation using the same generated template catalog as mobile."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt
from commonUtils.ui.settings.forms import settings_form
from ...documents.notebook import DESKTOP_MAX_ARCHIVE, Notebook
from ...ink.templates import CATALOG, FORMATS, TEMPLATE_NOTICE, TemplatePDF, catalog_artwork, description, preview_svg


class NotebookSetup(qt.QDialog):
    def __init__(self, parent=None, *, name='Notebook', fixed_name=False):
        super().__init__(parent)
        self.setWindowTitle('New notebook')
        self.setMinimumWidth(390)
        layout = qt.QVBoxLayout(self)
        form = settings_form()
        self.name = qt.QLineEdit(name)
        self.name.setMaxLength(120)
        self.name.setReadOnly(fixed_name)
        self.template = qt.QComboBox()
        for key, label in CATALOG.items():
            self.template.addItem(label, key)
        self.paper_format = qt.QComboBox()
        for key, label in FORMATS.items():
            self.paper_format.addItem(label, key)
        form.addRow('Notebook name', self.name)
        form.addRow('First page template', self.template)
        form.addRow('Template size', self.paper_format)
        layout.addLayout(form)
        self.preview = qt.QLabel()
        self.preview.setFixedSize(180, 220)
        self.preview.setAlignment(qt.Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.preview, alignment=qt.Qt.AlignmentFlag.AlignHCenter)
        self.description = qt.QLabel()
        self.description.setWordWrap(True)
        layout.addWidget(self.description)
        hint = qt.QLabel('Change any page later in Page Template. New pages inherit the current page’s template.')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        notice = qt.QLabel(TEMPLATE_NOTICE)
        notice.setWordWrap(True)
        layout.addWidget(notice)
        self.buttons = qt.QDialogButtonBox(qt.QDialogButtonBox.StandardButton.Cancel)
        self.create = self.buttons.addButton('Create notebook', qt.QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.template.currentIndexChanged.connect(self.update_preview)
        self.paper_format.currentIndexChanged.connect(self.update_preview)
        self.name.textChanged.connect(lambda: self.create.setEnabled(bool(self.name.text().strip())))
        self.update_preview()

    def update_preview(self):
        name = self.template.currentData()
        paper_format = self.paper_format.currentData()
        self.description.setText(description(name))
        artwork = catalog_artwork(name, paper_format)
        if isinstance(artwork, TemplatePDF):
            from commonUtils.ui.pyside.raster import raster_pixmap
            image = raster_pixmap(artwork.preview)
            self.preview.setPixmap(image.scaled(self.preview.size(), qt.Qt.AspectRatioMode.KeepAspectRatio,
                                                qt.Qt.TransformationMode.SmoothTransformation))
        else:
            self._set_svg_preview(preview_svg(name, paper_format))
        self.layout().activate()
        self.adjustSize()

    def _set_svg_preview(self, artwork):
        from PySide6.QtSvg import QSvgRenderer
        renderer = QSvgRenderer(artwork.encode())
        size = renderer.defaultSize().scaled(self.preview.size(), qt.Qt.AspectRatioMode.KeepAspectRatio)
        image = qt.QPixmap(size)
        image.fill(qt.Qt.GlobalColor.white)
        painter = qt.QPainter(image)
        renderer.render(painter)
        painter.end()
        self.preview.setPixmap(image)

    def notebook(self):
        return Notebook.new(self.name.text().strip(), template=self.template.currentData(),
                            paper_format=self.paper_format.currentData(), max_bytes=DESKTOP_MAX_ARCHIVE)


def choose_new_notebook(parent=None, *, name='Notebook', fixed_name=False):
    dialog = NotebookSetup(parent, name=name, fixed_name=fixed_name)
    try:
        return dialog.notebook() if dialog.exec() == qt.QDialog.DialogCode.Accepted else None
    finally:
        dialog.deleteLater()
