"""Incremental conversation bubbles with native, selectable Markdown bodies."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui.appearance.typography import point_size
import math
from datetime import datetime
from commonUtils.ui import pyside as qt
from commonUtils.ui.appearance.colors import black_or_white_text
from commonUtils.ui.appearance.styling import styling
from commonUtils.ui.markdown.presentation import ACCENT, MarkdownBrowser, style_document, monospace_family, blend
from .image_view import ScreenshotView
from ...agent.desktop.changes import EditedFilesCard
from ...desktop.icons import action_button, set_chat_icon
from .user_message import set_user_document
from ui_toolkit.qt.documents.protection.clipboard import clipboard_blocked, guarded


def message_palette(user=False):
    palette = qt.QPalette(qt.QApplication.palette())
    role = qt.QPalette.ColorRole
    if user:
        accent = palette.color(role.Link)
        text = qt.QColor(black_or_white_text(accent.getRgbF()[:3]))
        for key, color in ((role.Base, accent), (role.Window, accent),
                           (role.Text, text), (role.WindowText, text),
                           (role.PlaceholderText, blend(accent, text, .8))):
            palette.setColor(key, color)
    return palette


class MessageBrowser(MarkdownBrowser):
    def __init__(self, parent=None, *, literal_prose=False):
        super().__init__(parent)
        self.literal_prose = literal_prose
        self.source = None
        self._appearance = None
        self.code_buttons = []
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setVerticalScrollBarPolicy(qt.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(qt.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setFrameShape(qt.QFrame.Shape.NoFrame)
        self.setSizePolicy(qt.QSizePolicy.Policy.Expanding, qt.QSizePolicy.Policy.Fixed)
        self.horizontalScrollBar().valueChanged.connect(self.position_code_buttons)
        self.verticalScrollBar().valueChanged.connect(self.position_code_buttons)
        styling().changed.connect(self.refresh_font)
        theme = getattr(qt.QApplication.instance(), '_commonutils_theme', None)
        if theme is not None:
            theme.changed.connect(self.refresh_font)
        self.refresh_font()

    def loadResource(self, kind, url):
        return qt.QByteArray()

    def update_reading_width(self):
        # Bubbles keep their fixed document margin. The inherited centered
        # reading column would only apply after resizes, so streamed text would
        # alternate between full width and a narrow column on each update.
        pass

    def refresh_font(self):
        font = styling().font('reading')
        appearance = (font.key(), monospace_family(), qt.QApplication.palette().cacheKey())
        if appearance == self._appearance:
            return
        self._appearance = appearance
        palette = message_palette(self.literal_prose)
        self.setPalette(palette)
        family = font.family().replace('\\', '\\\\').replace('"', '\\"')
        stylesheet = f'QTextBrowser {{ background: transparent; border: none; color: {palette.color(qt.QPalette.ColorRole.Text).name()}; font-family: "{family}"; font-size: {font.pointSizeF()}pt; }}'
        if self.styleSheet() != stylesheet:
            self.setStyleSheet(stylesheet)
        if self.document().defaultFont() != font:
            self.document().setDefaultFont(font)
        if self.source is not None:
            self.set_source(self.source, force=True)

    def set_source(self, source, *, force=False):
        if source == self.source and not force:
            return
        self.source = source
        cursor = self.textCursor()
        position, anchor = cursor.position(), cursor.anchor()
        # Discard controls before Qt replaces frames and emits layout/scroll signals.
        for frame, button in self.code_buttons:
            button.hide()
            button.deleteLater()
        self.code_buttons.clear()
        document = self.document()
        self._load_source(document, source)
        if not isinstance(document.rootFrame(), qt.QTextFrame):
            # Some Qt bindings can reuse a stale QObject wrapper when Markdown
            # replaces the root frame. Keep the old document alive while rebuilding.
            replacement = qt.QTextDocument(self)
            replacement.setDefaultFont(document.defaultFont())
            replacement.setDefaultStyleSheet(document.defaultStyleSheet())
            self._load_source(replacement, source)
            self.setDocument(replacement)
            document = replacement
        style_document(document, message_palette(self.literal_prose), callouts={})
        document.setDocumentMargin(8)
        self.rebuild_code_buttons()
        cursor = qt.QTextCursor(document)
        end = document.characterCount() - 1
        cursor.setPosition(min(anchor, end))
        cursor.setPosition(min(position, end), qt.QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(cursor)
        self.fit_height()

    def _load_source(self, document, source):
        if self.literal_prose:
            set_user_document(document, source)
        else:
            document.setMarkdown(source, qt.QTextDocument.MarkdownFeature.MarkdownDialectGitHub |
                                 qt.QTextDocument.MarkdownFeature.MarkdownNoHTML)

    def rebuild_code_buttons(self):
        def visit(parent):
            for frame in parent.childFrames():
                # Reading frames are code panels, accent-marked quotes or tables.
                # Qt clears the original code-block flags when inserting frames.
                if not isinstance(frame, qt.QTextTable) and not frame.format().hasProperty(ACCENT):
                    button = action_button('Copy code', lambda checked=False, frame=frame: self.copy_code(frame),
                                           'copy', size=16, parent=self.viewport())
                    set_chat_icon(button, 'copy', message_palette(self.literal_prose).color(qt.QPalette.ColorRole.Text))
                    button.setAutoRaise(False)
                    button.adjustSize()
                    self.code_buttons.append((frame, button))
                    # Reserve a header row even for code without a language label.
                    fmt = frame.frameFormat()
                    palette = message_palette(self.literal_prose)
                    fmt.setBackground(blend(palette.color(qt.QPalette.ColorRole.Base),
                                            palette.color(qt.QPalette.ColorRole.Text), .08))
                    fmt.setPadding(max(fmt.padding(), button.height() + 4))
                    frame.setFrameFormat(fmt)
                    button.show()
                visit(frame)

        visit(self.document().rootFrame())

    def copy_code(self, frame):
        if clipboard_blocked():
            return
        cursor = qt.QTextCursor(self.document())
        cursor.setPosition(frame.firstPosition())
        cursor.setPosition(frame.lastPosition(), qt.QTextCursor.MoveMode.KeepAnchor)
        qt.QApplication.clipboard().setText(cursor.selectedText().replace('\u2029', '\n'))

    def position_code_buttons(self):
        layout = self.document().documentLayout()
        for frame, button in self.code_buttons:
            rect = layout.frameBoundingRect(frame).translated(-self.horizontalScrollBar().value(),
                                                             -self.verticalScrollBar().value())
            right = min(rect.right(), self.viewport().width())
            button.move(round(right - button.width() - 6), round(rect.top() + 6))

    def fit_height(self):
        self.document().setTextWidth(max(80, self.viewport().width()))
        height = math.ceil(self.document().size().height()) + 4
        if self.horizontalScrollBar().isVisible():
            height += self.horizontalScrollBar().height()
        if self.height() != height:
            self.setFixedHeight(height)
        self.position_code_buttons()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_height()


class Bubble(qt.QFrame):
    speak_requested = qt.Signal()
    retry_requested = qt.Signal()
    changes_requested = qt.Signal(str, str)
    undo_requested = qt.Signal(str)
    edit_requested = qt.Signal(str, str)

    def __init__(self, entry, parent=None):
        super().__init__(parent)
        self.role = entry['role']
        self.setObjectName('userBubble' if self.role == 'user' else 'assistantBubble')
        layout = qt.QVBoxLayout(self)
        layout.setContentsMargins(10, 7, 10, 7)
        layout.setSpacing(2)
        self.label = qt.QLabel()
        self.label.setForegroundRole(qt.QPalette.ColorRole.PlaceholderText)
        self.label.setTextFormat(qt.Qt.TextFormat.PlainText)
        styling().bind(self.label, 'ui')
        header = qt.QHBoxLayout()
        header.addWidget(self.label)
        self.label.setVisible(self.role == 'user')
        self.work_button = qt.QToolButton()
        self.work_button.setAutoRaise(True)
        self.work_button.setCheckable(True)
        self.work_button.setVisible(self.role == 'assistant')
        self.work_button.setAccessibleName('Response activity and server reasoning')
        header.addWidget(self.work_button)
        header.addStretch()
        self.copy_button = action_button('Copy message as written',
            guarded(lambda: qt.QApplication.clipboard().setText(self.browser.source or '')), 'copy', size=16)
        self.browser = MessageBrowser(self, literal_prose=self.role == 'user')
        self.error = qt.QLabel()
        self.error.setTextFormat(qt.Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        self.error.setForegroundRole(qt.QPalette.ColorRole.PlaceholderText)
        layout.addLayout(header)
        self.reasoning_browser = None
        self.reasoning_manual = False
        if self.role == 'assistant':
            self.reasoning_browser = MessageBrowser(self)
            self.reasoning_browser.setAccessibleName('Reasoning returned by the server')
            self.reasoning_browser.hide()
            self.work_button.toggled.connect(self.reasoning_browser.setVisible)
            self.work_button.toggled.connect(lambda checked: self.update_activity())
            self.work_button.clicked.connect(lambda: setattr(self, 'reasoning_manual', True))
            layout.addWidget(self.reasoning_browser)
            separator = qt.QFrame()
            separator.setFixedHeight(1)
            separator.setStyleSheet('background: palette(mid); border: none;')
            layout.addWidget(separator)
        layout.addWidget(self.browser)
        self.images_box = qt.QWidget()
        self.images_layout = qt.QVBoxLayout(self.images_box)
        self.images_layout.setContentsMargins(0, 0, 0, 0)
        self.image_ids = None
        self.images = []
        layout.addWidget(self.images_box)
        layout.addWidget(self.error)
        self.changes_card = EditedFilesCard(self)
        self.changes_card.file_requested.connect(lambda path: self.changes_requested.emit(entry['id'], path))
        self.changes_card.edit_requested.connect(lambda path: self.edit_requested.emit(entry['id'], path))
        self.changes_card.undo_requested.connect(lambda: self.undo_requested.emit(entry['id']))
        layout.addWidget(self.changes_card)
        footer = qt.QHBoxLayout()
        footer.setSpacing(4)
        footer.addWidget(self.copy_button)
        self.copy_button.setVisible(self.role != 'user')
        self.speak_button = action_button('Read answer aloud', self.speak_requested, 'speaker', size=16)
        self.speak_button.setCheckable(True)
        self.speak_button.setVisible(self.role == 'assistant')
        footer.addWidget(self.speak_button)
        self.retry_button = action_button('Retry / Regenerate last response', self.retry_requested, 'refresh', size=16)
        self.retry_button.hide()
        self.retry_button.setEnabled(False)
        footer.addWidget(self.retry_button)
        if self.role == 'user':
            footer.addStretch()
        self.timestamp = qt.QLabel()
        self.timestamp.setTextFormat(qt.Qt.TextFormat.PlainText)
        footer.addWidget(self.timestamp)
        if self.role != 'user':
            footer.addStretch()
        layout.addLayout(footer)
        styling().changed.connect(self.refresh_chrome)
        theme = getattr(qt.QApplication.instance(), '_commonutils_theme', None)
        if theme is not None:
            theme.changed.connect(self.refresh_chrome)
        self.refresh_chrome()
        self.update_entry(entry)
        self.work_timer = qt.QTimer(self)
        self.work_timer.setInterval(1000)
        self.work_timer.timeout.connect(self.update_activity)
        if self.role == 'assistant' and entry['status'] == 'streaming':
            self.work_timer.start()

    def update_activity(self):
        entry = self._entry
        if self.role != 'assistant':
            return
        elapsed = entry.get('elapsed_seconds')
        if entry['status'] == 'streaming':
            try:
                created = datetime.fromisoformat(entry.get('created', '')).astimezone()
                elapsed = max(0, (datetime.now().astimezone() - created).total_seconds())
            except (ValueError, TypeError):
                elapsed = 0
        if elapsed is None:
            text = 'Response' if entry['status'] == 'complete' else entry['status'].capitalize()
        else:
            minutes, seconds = divmod(int(elapsed), 60)
            duration = f'{minutes}m {seconds}s' if minutes else f'{seconds}s'
            prefix = {'streaming': 'Working ·', 'complete': 'Worked for', 'cancelled': 'Stopped after',
                      'failed': 'Failed after', 'interrupted': 'Interrupted after'}[entry['status']]
            text = f'{prefix} {duration}'
        has_reasoning = bool(entry.get('reasoning'))
        self.work_button.setText(text + (' ⌄' if self.work_button.isChecked() else ' ›') if has_reasoning else text)
        self.work_button.setEnabled(has_reasoning)
        self.work_button.setToolTip('Show or hide reasoning returned by the server. Duration includes the whole response.'
                                   if has_reasoning else 'Total response time. This server returned no separate reasoning text.')

    def refresh_chrome(self):
        # Local stylesheets can retain the previous Base palette; always obtain
        # theme colors from the application, rather than sampling the bubble.
        palette = message_palette(self.role == 'user')
        self.setPalette(palette)
        muted = palette.color(qt.QPalette.ColorRole.PlaceholderText).name()
        stylesheet = f'color: {muted}; font-size: {point_size(6.75)}pt;'
        if self.timestamp.styleSheet() != stylesheet:
            self.timestamp.setStyleSheet(stylesheet)
        background = palette.color(qt.QPalette.ColorRole.Base).name()
        stylesheet = f'QFrame#userBubble {{ background: {background}; border-radius: 12px; }}'
        if self.role == 'user' and self.styleSheet() != stylesheet:
            self.setStyleSheet(stylesheet)
        self.label.setPalette(palette)

    def matches_entry(self, entry):
        # The session mutates entries and nested undo records in place. The
        # card and image IDs already retain the applied nested state.
        return (entry == self._entry and entry.get('changes', []) == self.changes_card.records
                and [image['id'] for image in entry.get('images', [])] == self.image_ids)

    def update_entry(self, entry):
        self._entry = entry.copy()
        self.speak_button.setEnabled(self.role == 'assistant' and entry['status'] != 'streaming' and bool(entry['content'].strip()))
        if self.reasoning_browser is not None:
            reasoning = entry.get('reasoning', '')
            self.reasoning_browser.set_source(reasoning)
            if not self.reasoning_manual:
                self.work_button.setChecked(bool(reasoning) and entry['status'] == 'streaming' and not entry['content'])
            self.reasoning_browser.setVisible(bool(reasoning) and self.work_button.isChecked())
            if hasattr(self, 'work_timer'):
                self.work_timer.start() if entry['status'] == 'streaming' else self.work_timer.stop()
        self.update_activity()
        name = 'You' if self.role == 'user' else 'Assistant'
        self.label.setText(name if entry['status'] == 'complete' else f'{name} · {entry["status"]}')
        try:
            created = datetime.fromisoformat(entry.get('created', '')).astimezone()
            self.timestamp.setText(created.strftime('%b %d · %H:%M'))
            self.timestamp.setToolTip(created.strftime('%Y-%m-%d %H:%M:%S %Z'))
        except (TypeError, ValueError):
            self.timestamp.clear()
        error = entry.get('error', '')
        self.error.setText(error)
        self.error.setVisible(bool(error))
        self.browser.set_source(entry['content'])
        self.changes_card.update_changes(entry.get('changes', []))
        images = entry.get('images', [])
        ids = [image['id'] for image in images]
        if ids != self.image_ids:
            while self.images_layout.count():
                item = self.images_layout.takeAt(0)
                item.widget().hide()
                item.widget().deleteLater()
            self.images = [ScreenshotView(image, self.images_box) for image in images]
            for image in self.images:
                self.images_layout.addWidget(image)
            self.image_ids = ids
        self.images_box.setVisible(bool(images))


class ConversationView(qt.QScrollArea):
    speech_error = qt.Signal(str)
    retry_requested = qt.Signal()
    changes_requested = qt.Signal(str, str)
    undo_requested = qt.Signal(str)
    edit_requested = qt.Signal(str, str)
    following_changed = qt.Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(qt.QFrame.Shape.NoFrame)
        self.setObjectName('conversationPanel')
        self.setStyleSheet('QScrollArea#conversationPanel { background: palette(base); border: 1px solid palette(mid); border-radius: 8px; }')
        self.body = qt.QWidget()
        self.body.setBackgroundRole(qt.QPalette.ColorRole.Base)
        self.body.setAutoFillBackground(True)
        self.box = qt.QVBoxLayout(self.body)
        self.box.setContentsMargins(12, 8, 12, 8)
        self.box.setSpacing(12)
        self.box.addStretch()
        self.setWidget(self.body)
        self.viewport().setBackgroundRole(qt.QPalette.ColorRole.Base)
        self.bubbles = {}
        self.rows = {}
        self.key = None
        self.latest_assistant = None
        self.follow_bottom = True
        self.retry_enabled = False
        self.speech = None
        self.verticalScrollBar().rangeChanged.connect(self._range_changed)
        self.verticalScrollBar().valueChanged.connect(self._scrolled)
        # Measure after the message browsers have applied their new fonts.
        styling().changed.connect(self._fit_bubbles, qt.Qt.ConnectionType.QueuedConnection)
        styling().changed.connect(self.refresh_surface)
        theme = getattr(qt.QApplication.instance(), '_commonutils_theme', None)
        if theme is not None:
            theme.changed.connect(self.refresh_surface)
        self.refresh_surface()

    def refresh_surface(self):
        palette = qt.QPalette(qt.QApplication.palette())
        self.body.setPalette(palette)
        self.viewport().setPalette(palette)

    def set_bottom_inset(self, height):
        height = max(8, height)
        if self.box.contentsMargins().bottom() != height:
            self.box.setContentsMargins(12, 8, 12, height)

    def viewportEvent(self, event):
        if (event.type() == qt.QEvent.Type.Resize and event.size().width() != event.oldSize().width()
                and hasattr(self, 'bubbles')):
            self._fit_bubbles()
        return super().viewportEvent(event)

    def _fit_bubbles(self):
        available = max(100, self.viewport().width() - 24)
        for bubble in self.bubbles.values():
            self._fit_bubble(bubble, available)

    @staticmethod
    def _fit_bubble(bubble, available):
        # Message browsers fit their height when the source or geometry changes.
        if bubble.role == 'user':
            text = bubble.browser.document().toPlainText()
            metrics = bubble.browser.fontMetrics()
            natural = max((metrics.horizontalAdvance(line) for line in text.splitlines()), default=0) + 40
            if bubble.images:
                natural = max(natural, 440)
            bubble.setFixedWidth(min(round(available * .75), max(120, natural)))
        else:
            bubble.setMaximumWidth(round(available * .95))

    def _scrolled(self, value):
        self._set_following(value >= self.verticalScrollBar().maximum() - 12)

    def _set_following(self, following):
        if following != self.follow_bottom:
            self.follow_bottom = following
            self.following_changed.emit(following)

    def follow_latest(self):
        self._set_following(True)
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _range_changed(self, low, high):
        if self.follow_bottom:
            bar = self.verticalScrollBar()
            bar.blockSignals(True)
            bar.setValue(high)
            bar.blockSignals(False)

    def loadResource(self, kind, url):
        return qt.QByteArray()

    def sync(self, data, *, entry=None):
        key = data['id'] if data else None
        if entry is not None and key == self.key:
            bubble = self.bubbles.get(entry['id'])
            if bubble is not None:
                return self._update_bubble(bubble, entry)

        changed = key != self.key
        if changed:
            self.stop_speech()
            self._set_following(True)
            for row in self.rows.values():
                self.box.removeWidget(row)
                row.hide()
                row.deleteLater()
            self.bubbles.clear()
            self.rows.clear()
            self.key = key
            self.latest_assistant = None
        valid = set()
        latest = None
        for entry in data['messages'] if data else []:
            message_id = entry['id']
            valid.add(message_id)
            if entry['role'] == 'assistant':
                latest = message_id
            bubble = self.bubbles.get(message_id)
            if bubble is None:
                self._append_bubble(entry)
                changed = True
            elif self._update_bubble(bubble, entry):
                changed = True
        if latest != self.latest_assistant:
            if self.latest_assistant is not None:
                button = self.bubbles[self.latest_assistant].retry_button
                button.hide()
                button.setEnabled(False)
            self.latest_assistant = latest
            if latest is not None:
                button = self.bubbles[latest].retry_button
                button.setEnabled(self.retry_enabled)
                button.show()
            changed = True
        if self.speech is not None and self.speech.active is not None and self.speech.active not in valid:
            self.stop_speech()
        for message_id in self.rows.keys() - valid:
            row = self.rows.pop(message_id)
            self.box.removeWidget(row)
            row.hide()
            row.deleteLater()
            self.bubbles.pop(message_id)
            changed = True
        return changed

    def _append_bubble(self, entry):
        row = qt.QWidget(self.body)
        layout = qt.QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        bubble = Bubble(entry, row)
        bubble.speak_requested.connect(lambda key=entry['id']: self.toggle_speech(key))
        bubble.retry_requested.connect(self.retry_requested)
        bubble.changes_requested.connect(self.changes_requested)
        bubble.edit_requested.connect(self.edit_requested)
        bubble.undo_requested.connect(self.undo_requested)
        if entry['role'] == 'user':
            layout.addStretch(1)
        layout.addWidget(bubble, 0 if entry['role'] == 'user' else 1)
        self.box.insertWidget(self.box.count() - 1, row)
        self.bubbles[entry['id']] = bubble
        self.rows[entry['id']] = row
        self._fit_bubble(bubble, max(100, self.viewport().width() - 24))
        self._update_change_actions(bubble)

    def _update_bubble(self, bubble, entry):
        if bubble.matches_entry(entry):
            return False
        bubble.update_entry(entry)
        if bubble.role == 'user':
            self._fit_bubble(bubble, max(100, self.viewport().width() - 24))
        self._update_change_actions(bubble)
        return True

    def _update_change_actions(self, bubble):
        card = bubble.changes_card
        if card.records and card.actions_enabled != self.retry_enabled:
            card.set_actions_enabled(self.retry_enabled)

    def set_retry_enabled(self, enabled):
        if enabled == self.retry_enabled:
            return
        self.retry_enabled = enabled
        if self.latest_assistant is not None:
            self.bubbles[self.latest_assistant].retry_button.setEnabled(enabled)
        for bubble in self.bubbles.values():
            self._update_change_actions(bubble)

    def clear(self):
        self.sync(None)

    def toggle_speech(self, key):
        bubble = self.bubbles.get(key)
        if bubble is None or not bubble.speak_button.isEnabled():
            return
        if self.speech is None:
            from .answer_speech import AnswerSpeech
            self.speech = AnswerSpeech(self)
            self.speech.changed.connect(self.speech_changed)
            self.speech.error.connect(self.speech_error)
        # Read the rendered answer only, excluding Markdown delimiters and reasoning.
        self.speech.toggle(key, bubble.browser.document().toPlainText())

    def speech_changed(self, active):
        for key, bubble in self.bubbles.items():
            reading = key == active
            bubble.speak_button.setChecked(reading)
            set_chat_icon(bubble.speak_button, 'speaker_stop' if reading else 'speaker')
            label = 'Stop reading answer' if reading else 'Read answer aloud'
            bubble.speak_button.setToolTip(label)
            bubble.speak_button.setAccessibleName(label)

    def stop_speech(self):
        if self.speech is not None:
            self.speech.stop()
