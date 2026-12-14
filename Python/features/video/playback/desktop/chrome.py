"""Docked video chrome: header, bounded picture, adjacent settings and control deck."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt
from commonUtils.ui.appearance import spacing
from commonUtils.ui.readers.reader_chrome import ReaderLabel, reader_button
from .presentation import VideoFullscreen
from .controls import CachedSlider
from ...desktop.icons import video_button


class DockedChrome:
    def build_chrome(self):
        self.backend = self.backend_factory(self)
        self.player, self.audio = self.backend.player, self.backend.audio
        body = qt.QWidget()
        self.setCentralWidget(body)
        outer = qt.QVBoxLayout(body)
        outer.setContentsMargins(*spacing.NO_MARGINS)
        outer.setSpacing(spacing.NONE)
        self.header = qt.QWidget()
        self.header_layout = qt.QHBoxLayout(self.header)
        self.header_layout.setContentsMargins(*spacing.margins(spacing.GROUP, spacing.RELAXED))
        self.header_layout.setSpacing(spacing.TIGHT)
        from services.documents.storage import document_display_name, document_sources
        identity = qt.QWidget()
        identity.setMinimumWidth(0)
        identity_layout = qt.QVBoxLayout(identity)
        identity_layout.setContentsMargins(*spacing.NO_MARGINS)
        identity_layout.setSpacing(spacing.HAIRLINE)
        self.video_title = ReaderLabel(document_display_name(self.content.provider, self.content.path))
        self.video_title.setAccessibleName('Video title')
        identity_layout.addWidget(self.video_title)
        source = qt.QHBoxLayout()
        source.setContentsMargins(*spacing.NO_MARGINS)
        source.setSpacing(5)
        private = any(getattr(item, 'private', False) for item in document_sources(self.content.provider))
        self.source_label = ReaderLabel('Cloud file' if self.content.remote else
            'Local encrypted file' if private else 'Local file', muted=True)
        source_icon = qt.QLabel()
        source_icon.setPixmap(self.style().standardIcon(qt.QStyle.StandardPixmap.SP_DriveNetIcon
            if self.content.remote else qt.QStyle.StandardPixmap.SP_DriveHDIcon).pixmap(16, 16))
        source.addWidget(source_icon)
        source.addWidget(self.source_label, 1)
        identity_layout.addLayout(source)
        self.header_layout.addWidget(identity, 1)
        self.favourite_button = self.button('Favourite file', 'heart', self.favourite_file)
        self.folder_button = self.button('Show in folder', 'folder', self.show_in_folder)
        self.header_buttons = [self.favourite_button, self.folder_button]
        if self.backend.capabilities.receivers:
            self.cast_button = self.button('Cast…', 'cast', self.show_receivers)
            self.header_buttons.append(self.cast_button)
        restricted = self.content.restricted or self.process_contexts
        for button in self.header_buttons:
            self.header_layout.addWidget(button)
        for button in (getattr(self, 'cast_button', None),):
            if button is not None:
                button.setEnabled(not restricted)
                if restricted:
                    button.setToolTip('Unavailable while session-only credentials protect playback.')
        outer.addWidget(self.header)

        self.middle = qt.QWidget()
        self.middle_layout = qt.QBoxLayout(qt.QBoxLayout.Direction.LeftToRight, self.middle)
        self.middle_layout.setContentsMargins(*spacing.NO_MARGINS)
        self.middle_layout.setSpacing(spacing.NONE)
        self.stage = qt.QWidget()
        self.stage.setMinimumSize(0, 48)
        layers = qt.QStackedLayout(self.stage)
        layers.setContentsMargins(*spacing.NO_MARGINS)
        layers.setStackingMode(qt.QStackedLayout.StackingMode.StackAll)
        self.video = self.backend.video
        self.video_viewport = qt.QScrollArea()
        self.video_viewport.setFrameShape(qt.QFrame.Shape.NoFrame)
        self.video_viewport.setMinimumSize(0, 0)
        self.video_viewport.setAlignment(qt.Qt.AlignmentFlag.AlignCenter)
        self.video_viewport.setHorizontalScrollBarPolicy(qt.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.video_viewport.setVerticalScrollBarPolicy(qt.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.video_viewport.setStyleSheet('background: black;')
        self.video_viewport.setWidget(self.video)
        layers.addWidget(self.video_viewport)
        self.overlay = qt.QWidget()
        if getattr(self.backend, 'colour_managed', False):
            self.overlay.setAttribute(qt.Qt.WidgetAttribute.WA_NativeWindow)
            self.overlay.setAttribute(qt.Qt.WidgetAttribute.WA_TranslucentBackground)
            self.overlay.setAttribute(qt.Qt.WidgetAttribute.WA_NoSystemBackground)
        captions = qt.QVBoxLayout(self.overlay)
        captions.setContentsMargins(*spacing.margins(spacing.GROUP))
        captions.addStretch(1)
        self.caption = qt.QLabel()
        self.caption.setTextFormat(qt.Qt.TextFormat.PlainText)
        self.caption.setAlignment(qt.Qt.AlignmentFlag.AlignCenter)
        self.caption.setWordWrap(True)
        self.caption.setMinimumWidth(0)
        captions.addWidget(self.caption)
        self.caption.hide()
        layers.addWidget(self.overlay)
        layers.setCurrentWidget(self.overlay)
        self.middle_layout.addWidget(self.stage, 1)
        self.build_settings_pane()
        self.middle_layout.addWidget(self.settings_pane)
        outer.addWidget(self.middle, 1)

        # Retain windowed allocations while controls are locked.
        self.dock = qt.QWidget()
        deck = qt.QStackedLayout(self.dock)
        deck.setStackingMode(qt.QStackedLayout.StackingMode.StackAll)
        deck.setContentsMargins(*spacing.NO_MARGINS)
        deck.setSpacing(spacing.NONE)
        self.chrome = qt.QWidget()
        self.chrome.setAutoFillBackground(True)
        layout = qt.QVBoxLayout(self.chrome)
        layout.setContentsMargins(*spacing.margins(spacing.GROUP, spacing.NORMAL))
        layout.setSpacing(spacing.HAIRLINE)
        self.time = qt.QLabel('0:00:00 / Duration unknown')
        self.time.setAccessibleName('Elapsed and total time')
        layout.addWidget(self.time)
        self.seek = CachedSlider(qt.Qt.Orientation.Horizontal)
        self.seek.setMinimumWidth(0)
        self.seek.setAccessibleName('Video position')
        self.seek.sliderReleased.connect(lambda: self.seek_to(self.seek.value()))
        layout.addWidget(self.seek)
        self.control_rows = qt.QGridLayout()
        self.control_rows.setContentsMargins(*spacing.NO_MARGINS)
        self.control_rows.setSpacing(spacing.HAIRLINE)
        self.transport_controls = qt.QWidget()
        transport = qt.QHBoxLayout(self.transport_controls)
        transport.setContentsMargins(*spacing.NO_MARGINS)
        transport.setSpacing(spacing.NONE)
        self.previous_video = self.button('Previous video (P)', 'previous-file', lambda: self.queue_move(-1))
        self.backward = self.button('Back 10 seconds (Left)', 'back10', lambda: self.skip(-10000))
        self.play = self.button('Play', 'play', self.toggle_play)
        self.play.setToolTip('Play (Space)')
        self.play.setMinimumSize(42, 42)
        self.forward = self.button('Forward 10 seconds (Right)', 'forward10', lambda: self.skip(10000))
        self.next_video = self.button('Next video (N)', 'next-file', lambda: self.queue_move(1))
        self.mute = self.button('Mute', 'speaker', lambda: self.audio.setMuted(not self.audio.isMuted()))
        self.mute.setCheckable(True)
        self.mute.setToolTip('Mute (M)')
        self.audio.mutedChanged.connect(self.update_mute)
        for button in (self.previous_video, self.backward, self.play, self.forward, self.next_video, self.mute):
            transport.addWidget(button)
        self.volume = qt.QSlider(qt.Qt.Orientation.Horizontal)
        self.volume.setAccessibleName('Volume')
        self.volume.setRange(0, 100)
        self.volume.setValue(round(self.audio.volume() * 100))
        self.volume.setFixedWidth(70)
        self.volume.valueChanged.connect(lambda value: self.audio.setVolume(value / 100))
        transport.addWidget(self.volume)
        transport.addStretch(1)
        self.utility_controls = qt.QWidget()
        utilities = qt.QHBoxLayout(self.utility_controls)
        utilities.setContentsMargins(*spacing.NO_MARGINS)
        utilities.setSpacing(spacing.NONE)
        self.speed_button = self.button('Playback speed', None, lambda: self.show_settings('speed'))
        self.speed_button.setToolButtonStyle(qt.Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.picture_button = self.button('Picture size', 'picture', lambda: self.show_settings('picture'))
        self.audio_button = self.button('Audio tracks and sync', 'audio', lambda: self.show_settings('audio'))
        self.subtitle_button = self.button('Subtitles', 'captions', lambda: self.show_settings('subtitles'))
        self.chapters = self.button('Chapters', 'chapters', self.show_chapters)
        self.chapter_result.connect(self.chapters_loaded)
        self.queue_button = self.button('Current folder', 'queue', lambda: self.show_settings('queue'))
        self.tools_button = self.button('Playback tools', 'more', self.show_tools)
        self.fullscreen_action = qt.QAction('Full screen', self)
        self.fullscreen_action.setCheckable(True)
        self.fullscreen = VideoFullscreen(self, self.fullscreen_action)
        self.fullscreen_action.triggered.connect(self.toggle_fullscreen)
        self.fullscreen_button = reader_button(self, 'Full screen', action=self.fullscreen_action, icon='fullscreen')
        self.fullscreen_button.setMinimumSize(36, 36)
        self.utility_buttons = (self.speed_button, self.picture_button, self.audio_button, self.subtitle_button,
                                self.chapters, self.queue_button, self.tools_button, self.fullscreen_button)
        for button in self.utility_buttons:
            utilities.addWidget(button)
        self.control_rows.addWidget(self.transport_controls, 0, 0)
        self.control_rows.addWidget(self.utility_controls, 0, 1)
        self.control_rows.setColumnStretch(0, 1)
        layout.addLayout(self.control_rows)
        feedback = qt.QHBoxLayout()
        self.status = ReaderLabel('Ready. Press Play to start.', muted=True)
        self.status.setAccessibleName('Playback status')
        feedback.addWidget(self.status, 1)
        self.undo_button = qt.QPushButton('Undo seek')
        self.undo_button.clicked.connect(self.undo_seek)
        self.undo_button.hide()
        feedback.addWidget(self.undo_button)
        self.cache_label = qt.QLabel('Cache ≈' if self.content.remote else 'Local file')
        self.cache_label.setToolTip('Approximate cached byte ranges mapped to time.' if self.content.remote else 'Available locally.')
        self.cache_label.setVisible(self.content.remote)
        feedback.addWidget(self.cache_label)
        layout.addLayout(feedback)
        # Loading/error feedback lives in the deck, never over the picture.
        self.wait_indicator = qt.QLabel('Buffering…')
        self.wait_indicator.setAccessibleName('Waiting for video data')
        feedback.insertWidget(0, self.wait_indicator)
        self.wait_indicator.hide()
        deck.addWidget(self.chrome)
        self.unlock_button = qt.QPushButton('Unlock controls (Escape)')
        self.unlock_container = qt.QWidget()
        unlock_layout = qt.QVBoxLayout(self.unlock_container)
        unlock_layout.addWidget(self.unlock_button, 0, qt.Qt.AlignmentFlag.AlignCenter)
        deck.addWidget(self.unlock_container)
        self.unlock_container.hide()
        outer.addWidget(self.dock)
        for widget in (self.chrome, self.header):
            policy = widget.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            widget.setSizePolicy(policy)
        self.action_buttons = self.utility_buttons
        self.setMinimumSize(320, 280)
        self.reflow_chrome()

    def button(self, label, icon, callback):
        return video_button(self, label, icon, callback)

    def reflow_chrome(self):
        if not hasattr(self, 'utility_controls'):
            return
        width = self.centralWidget().width()
        short_panel = width < 760 and self.height() < 400 and self.panel_name is not None
        self.utility_controls.setVisible(not short_panel)
        self.panel_selector.setVisible(short_panel)
        self.panel_title.setVisible(not short_panel)
        self.volume.setVisible(width >= 420)
        needed = self.transport_controls.sizeHint().width() + self.utility_controls.sizeHint().width() + 28
        stacked = width < needed
        self.control_rows.removeWidget(self.utility_controls)
        self.control_rows.addWidget(self.utility_controls, int(stacked), 0 if stacked else 1,
                                    qt.Qt.AlignmentFlag.AlignRight)
        self.control_rows.setColumnStretch(1, 0)
        self.chrome.layout().activate()
        deck_height = self.chrome.minimumSizeHint().height()
        self.dock.setMinimumHeight(deck_height)
        narrow = width < 760
        self.middle_layout.setDirection(qt.QBoxLayout.Direction.TopToBottom if narrow else qt.QBoxLayout.Direction.LeftToRight)
        self.settings_pane.setMinimumWidth(0 if narrow else 250)
        self.settings_pane.setMaximumWidth(16777215 if narrow else 290)
        # A menu bar inside the window (Windows, Linux) takes height from the
        # picture: very short windows and full screen leave it out (its keys
        # still work). macOS keeps its global menu bar.
        bar = self.menuBar()
        if not bar.isNativeMenuBar():
            bar.setVisible(not self.isFullScreen() and self.height() >= 400)
        menu = bar.sizeHint().height() if bar.isVisible() and not bar.isNativeMenuBar() else 0
        available = (self.height() - menu - self.header.minimumSizeHint().height() - deck_height
                     - self.stage.minimumHeight())
        self.settings_pane.setMaximumHeight(max(48, min(210, self.height() // 3, available)) if narrow else 16777215)

    def favourite_file(self):
        if not self.controls_allowed():
            return
        try:
            from ui_toolkit.qt.documents.opening.editors import favourite_document
            favourite_document(self)
            self.status.setText('Added to favourites.')
        except (OSError, ValueError, PermissionError) as error:
            self.status.setText(str(error))
