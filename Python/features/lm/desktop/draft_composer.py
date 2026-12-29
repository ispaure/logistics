"""LM page draft composer: chrome styling, height fitting, image drops and screenshot drafts."""

from math import ceil

from commonUtils.ui import pyside as qt
from commonUtils.ui.appearance.typography import point_size
from ..conversations.desktop.composer import Composer
from ..conversations.desktop.image_view import ScreenshotView
from ..conversations.screenshots import encode_screenshot, MAX_IMAGES


class DraftComposerMixin:
    """Composer behaviour for ``LMPage``; list it before ``QWidget`` in the bases."""

    def apply_chrome(self):
        palette = qt.QApplication.palette()
        border = palette.color(qt.QPalette.ColorRole.Mid).name()
        base = palette.color(qt.QPalette.ColorRole.Base).name()
        accent = palette.color(qt.QPalette.ColorRole.Highlight).name()
        font = self.styling.font('reading')
        family = font.family().replace('\\', '\\\\').replace('"', '\\"')
        self.composer_frame.setStyleSheet(f'QFrame#lmComposerFrame {{ background: {base}; border: 1px solid {border}; border-radius: 20px; }}')
        muted = palette.color(qt.QPalette.ColorRole.PlaceholderText).name()
        self.disclaimer.setStyleSheet(f'color: {muted}; font-size: {point_size(max(6, self.styling.values["ui_font_size_int"] - .75))}pt;')
        self.composer.setStyleSheet(f'QPlainTextEdit {{ background: transparent; border: none; padding: 8px; font-family: "{family}"; font-size: {font.pointSizeF()}pt; }}')
        self.composer.document().setDefaultFont(font)
        self.send_button.setStyleSheet(f'QToolButton {{ border: 1px solid {border}; border-radius: 15px; background: {accent}; }} QToolButton:disabled {{ background: {base}; }}')
        self.model.setStyleSheet('QComboBox { border: none; background: transparent; padding: 2px 4px; }')
        self.model.refresh_name()
        self.transcript.setFrameShape(qt.QFrame.Shape.NoFrame)
        self.search.setStyleSheet(f'QLineEdit {{ border: 1px solid {border}; border-radius: 8px; padding: 7px; }}')
        self.fit_composer()

    def fit_composer(self):
        if getattr(self, '_fitting_composer', False):
            return
        self._fitting_composer = True
        try:
            editor = self.composer
            document = editor.document()
            # Hidden editors can retain their old viewport size until Qt lays out.
            chrome = max(0, editor.height() - editor.viewport().height())
            minimum = 2 * editor.fontMetrics().lineSpacing() + 2 * document.documentMargin() + chrome
            # The draft overlays the transcript, with matching scroll padding below messages.
            available = min(self.height(), self.message_surface.height())
            dock_chrome = max(0, self.composer_dock.sizeHint().height() - editor.height())
            maximum = max(minimum, available // 2 - dock_chrome)
            height = document.documentMargin() + chrome
            block = document.begin()
            while block.isValid() and height < maximum:
                # Force layout of wrapped/off-screen blocks, not just paragraph counts.
                height += document.documentLayout().blockBoundingRect(block).height()
                block = block.next()
            # Qt needs a little rounding slack to fit the last full text line.
            height = ceil(min(maximum, max(minimum, height + 2)))
            if editor.height() != height:
                editor.setFixedHeight(height)
            dock_height = max(self.composer_dock.height(), self.composer_dock.sizeHint().height())
            self.transcript.set_bottom_inset(dock_height + 8)
            self.update_jump_latest(self.transcript.follow_bottom)
        finally:
            self._fitting_composer = False

    def update_jump_latest(self, following):
        self.jump_latest.setHidden(following)
        if not following:
            self.jump_latest.adjustSize()
            top = self.composer_dock.mapTo(self.message_surface, qt.QPoint()).y()
            x = (self.composer_dock.width() - self.jump_latest.width()) // 2
            self.jump_latest.move(max(0, x), max(0, top - self.jump_latest.height() - 6))
            self.jump_latest.raise_()

    def eventFilter(self, watched, event):
        if event.type() in (qt.QEvent.Type.Resize, qt.QEvent.Type.LayoutRequest):
            if hasattr(self, 'composer_fit_timer'):
                self.composer_fit_timer.start()
        return super().eventFilter(watched, event)

    def dragEnterEvent(self, event):
        if Composer.image_source(event.mimeData()) and (self.data is None or self.lease is not None):
            Composer.accept_image_drop(event)
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        self.dragEnterEvent(event)

    def dropEvent(self, event):
        if Composer.image_source(event.mimeData()) and (self.data is None or self.lease is not None):
            self.composer.insertFromMimeData(event.mimeData())
            Composer.accept_image_drop(event)
        else:
            event.ignore()

    def paste_screenshot(self, image):
        if self.data is None:
            self.conversations.new_conversation()
        if self.data is None or self.lease is None:
            return
        try:
            if len(self.draft_images) >= MAX_IMAGES:
                raise ValueError('Attach at most four screenshots per message.')
            self.draft_images.append(encode_screenshot(image))
        except ValueError as error:
            self.status.setText(str(error))
            return
        self.refresh_draft_images()
        self.changed()
        self.status.setText('Screenshot attached. Add a message or send it directly; image input requires a vision-capable model.')

    def remove_screenshot(self, key):
        self.draft_images = [image for image in self.draft_images if image['id'] != key]
        self.refresh_draft_images()
        self.changed()

    def refresh_draft_images(self):
        while self.image_draft_layout.count():
            item = self.image_draft_layout.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        for image in self.draft_images:
            card = qt.QWidget()
            layout = qt.QVBoxLayout(card)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(ScreenshotView(image, card, preview=True))
            remove = qt.QPushButton('Remove')
            remove.setAccessibleName('Remove screenshot')
            remove.clicked.connect(lambda checked=False, key=image['id']: self.remove_screenshot(key))
            layout.addWidget(remove)
            self.image_draft_layout.addWidget(card)
        self.image_draft_layout.addStretch()
        self.image_drafts.setVisible(bool(self.draft_images))
