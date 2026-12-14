"""Desktop overlays and playback intent, independent of provider transport threads."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from time import monotonic

from commonUtils.ui import pyside as qt
from PySide6.QtMultimedia import QMediaPlayer
from commonUtils.ui.readers.reader_chrome import ReaderFullscreen

from ...decoders.desktop.backend import AUDIO_ONLY_MESSAGE, AUDIO_SWITCH_ERROR, VIDEO_WITHOUT_AUDIO


class VideoFullscreen(ReaderFullscreen):
    """Temporarily lift the player out of its document pane, preserving its slot."""
    def __init__(self, owner, action):
        self._active = self._leaving = False
        super().__init__(owner, action)
        owner.installEventFilter(self)

    def window(self):
        return self.owner

    def toggle(self):
        if self.owner.isFullScreen():
            self.leave()
            return
        self._parent = self.owner.parentWidget()
        self._flags = self.owner.windowFlags()
        self._geometry = self.owner.saveGeometry()
        self._index = self._parent.layout().indexOf(self.owner) if self._parent is not None else -1
        if self._parent is not None:
            self._parent.layout().removeWidget(self.owner)
            self.owner.setParent(None, qt.Qt.WindowType.Window)
        self._active = True
        super().toggle()
        self.owner.fullscreen_layout(True)
        self.owner.show_controls()

    def leave(self):
        if not self._active or self._leaving:
            return
        self._leaving = True
        super().leave()
        self.owner.fullscreen_layout(False)
        parent = getattr(self, '_parent', None)
        if parent is not None:
            self.owner.setParent(parent, self._flags)
            parent.layout().insertWidget(self._index, self.owner)
        else:
            self.owner.restoreGeometry(self._geometry)
        self.owner.show()
        self._active = self._leaving = False
        self.sync()

    def eventFilter(self, watched, event):
        result = super().eventFilter(watched, event)
        if (event.type() == qt.QEvent.Type.WindowStateChange and self._active
                and not self._leaving and not self.owner.isFullScreen()):
            qt.QTimer.singleShot(0, self.leave)
        return result

    def sync(self):
        super().sync()
        if hasattr(self.owner, 'fullscreen_button'):
            self.owner.fullscreen_button.setAccessibleName(self.action.text())


class PlaybackPresentation:
    def fullscreen_layout(self, active):
        # In fullscreen the picture owns the entire viewport. Controls overlay
        # it while visible and hide without leaving a reserved black gutter.
        if active:
            outer = self.header.parentWidget().layout()
            outer.removeWidget(self.header)
            outer.removeWidget(self.dock)
            self.overlay.layout().insertWidget(0, self.header)
            self.overlay.layout().addWidget(self.dock)
            self.close_settings()
        else:
            self.overlay.layout().removeWidget(self.header)
            self.overlay.layout().removeWidget(self.dock)
            body = self.middle.parentWidget()
            body.layout().insertWidget(0, self.header)
            body.layout().addWidget(self.dock)
        self.header.show()
        self.chrome.show()
        self.reflow_chrome()

    def build_presentation(self):
        self.requested_play = False
        self.network_hold = False
        self.switching_audio = False
        self.network_waits = set()
        self.last_frame = self.last_clock = monotonic()
        self.last_audio = 0
        self.have_frame = False
        self.controls_locked = False
        self.keyboard_focus = False
        self.frame_position = 0
        self.presented_once = False
        self.watch_timer = qt.QTimer(self)
        self.watch_timer.setInterval(250)
        self.watch_timer.timeout.connect(self.watch_playback)
        self.watch_timer.start()
        self.hide_timer = qt.QTimer(self)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.setInterval(3000)
        self.hide_timer.timeout.connect(self.hide_controls)
        self.player.videoSink().videoFrameChanged.connect(self.frame_presented)
        if hasattr(self.player, 'renderedProgress'):
            self.player.renderedProgress.connect(self.render_progress)
        if hasattr(self.player, 'audioSwitchChanged'):
            self.player.audioSwitchChanged.connect(self.audio_switch_changed)
        if hasattr(self.player, 'audioProgress'):
            self.player.audioProgress.connect(self.audio_progress)
        if hasattr(self.player, 'audioOnlyChanged'):
            self.player.audioOnlyChanged.connect(self.audio_only_changed)
        if hasattr(self.player, 'videoOnlyChanged'):
            self.player.videoOnlyChanged.connect(self.video_only_changed)
        self.network_wait.connect(self.network_waiting)
        self.overlay.setMouseTracking(True)
        self.overlay.installEventFilter(self)
        self.overlay.setFocusPolicy(qt.Qt.FocusPolicy.StrongFocus)
        self.unlock_button.clicked.connect(lambda: self.lock_controls(False))
        self.seek.sliderPressed.connect(self.show_controls)
        qt.QApplication.instance().installEventFilter(self)
        from .lifecycle import DesktopLifecycle
        self.lifecycle = DesktopLifecycle(self)

    def frame_presented(self, frame):
        if self.closing:
            return
        if not frame.isValid():
            self.have_frame = False
            return
        self.have_frame = True
        if not hasattr(self.player, 'renderedProgress'):
            self.render_progress()

    def render_progress(self):
        if self.closing or not self.have_frame or self.switching_audio:
            return
        self.last_frame = monotonic()
        self.frame_position = self.player.position()
        self.clear_playback_wait()

    def audio_progress(self):
        if not self.closing and not self.switching_audio:
            self.last_audio = monotonic()
            if self.status.text() == VIDEO_WITHOUT_AUDIO:
                self.status.setText('Playing.')
            self.clear_playback_wait()

    def clear_playback_wait(self):
        self.has_playback_output = True
        self.open_deadline = None
        if not self.network_hold:
            self.wait_indicator.hide()
            if self.status.text() in ('Opening video…', 'Waiting for video data…', 'Waiting for download'):
                self.status.setText('Playing.' if self.requested_play else 'Paused.')

    def audio_only_changed(self, active):
        if active:
            self.status.setText(AUDIO_ONLY_MESSAGE)
        elif self.status.text() == AUDIO_ONLY_MESSAGE:
            self.status.setText('Playing.' if self.requested_play else 'Paused.')

    def video_only_changed(self, active):
        if active:
            self.status.setText(VIDEO_WITHOUT_AUDIO)
        elif self.status.text() == VIDEO_WITHOUT_AUDIO:
            self.status.setText('Playing.' if self.requested_play else 'Paused.')

    def audio_switch_changed(self, pending, error):
        if self.closing:
            return
        self.switching_audio = pending
        self.last_frame = self.last_clock = monotonic()
        self.wait_indicator.setText('Switching audio…' if pending else 'Buffering…')
        self.wait_indicator.setAccessibleName('Switching audio' if pending else 'Waiting for video data')
        self.wait_indicator.setVisible(pending and self.requested_play)
        if error:
            self.status.setText(self.transport_failure or error)
        elif self.status.text() == AUDIO_SWITCH_ERROR:
            self.status.setText('Playing.' if self.requested_play else 'Paused.')
        if pending or error:
            self.show_controls()

    def network_waiting(self, token, active):
        if self.closing:
            return
        if active:
            self.network_waits.add(token)
        else:
            self.network_waits.discard(token)
        if self.network_hold and not self.network_waits:
            self.network_hold = False
            if self.requested_play and self.playback_permitted():
                self.last_frame = self.last_clock = monotonic()
                self.player.play()

    def playback_permitted(self):
        if self.closing or (self.resume_guard is not None and self.resume_guard.blocked):
            return False
        from services.desktop_video_access import session_contexts
        if session_contexts() != self.process_contexts or any(check() for check in self.process_checks):
            return False
        if (self.content.restricted or self.process_contexts) and (
                qt.QApplication.instance().applicationState() != qt.Qt.ApplicationState.ApplicationActive):
            return False
        try:
            self.content.check_access()
        except (OSError, ValueError):
            return False
        return self.casting or ((self.isVisible() or not self.presented_once) and not self.window().isMinimized())

    def pause_requested(self):
        self.open_deadline = None
        self.requested_play = False
        self.network_hold = False
        self.player.pause()
        self.wait_indicator.hide()
        if self.status.text() == 'Opening video…':
            self.status.setText('Paused.')
        self.update_play(self.player.playbackState())
        self.show_controls()

    def watch_playback(self):
        if self.closing:
            return
        from services.desktop_video_access import session_contexts
        if session_contexts() != self.process_contexts or any(check() for check in self.process_checks):
            # Reopen under the new authority; never keep an old external route
            # or accept a password result belonging to a retired generation.
            self.close()
            return
        self.presented_once = self.presented_once or self.isVisible()
        self.lifecycle.keep_awake(self.requested_play and self.isVisible()
            and not self.window().isMinimized() and not self.casting)
        if self.requested_play and not self.playback_permitted():
            self.pause_requested()
            return
        if self.switching_audio:
            self.wait_indicator.setVisible(self.requested_play)
            self.show_controls()
            return
        now = monotonic()
        if self.requested_play and not self.casting and self.open_deadline is not None and (
                self.transport_failure or now >= self.open_deadline):
            self.open_failed = True
            self.pause_requested()
            self.status.setText(self.transport_failure or (
                'The video source did not respond in time. Check the connection and press Play to retry.'
                if self.network_waits or self.content.remote else
                'Playback did not start in time. Press Play to retry or open another copy.'))
            return
        last_output = max(self.last_frame, self.last_clock, self.last_audio)
        waiting = (self.requested_play and not self.casting and (
            now - last_output >= 3 or self.network_hold))
        self.wait_indicator.setVisible(waiting)
        if waiting:
            self.show_controls()
        if (self.requested_play and (self.have_frame or self.last_audio) and self.network_waits and not self.casting
                and not self.network_hold
                and (now - last_output >= 3 or now - max(self.last_frame, self.last_audio) >= 6)):
            self.network_hold = True
            position = self.player.position() if self.last_audio > self.last_frame else self.frame_position
            self.player.pause()
            if hasattr(self.player, 'hold_position'):
                self.player.hold_position(position)
            else:
                self.player.setPosition(position)
            self.status.setText('Waiting for download' if getattr(self.content, 'transfer_range', None) else 'Waiting for video data…')
            self.show_controls()

    def show_controls(self):
        if self.closing or self.controls_locked:
            return
        self.chrome.show()
        self.header.show()
        self.reflow_chrome()
        self.hide_timer.start()

    def hide_controls(self):
        # Menus and keyboard focus must remain usable while chrome is visible.
        if not self.window().isFullScreen() or self.settings_pane.isVisible():
            return
        focus = qt.QApplication.focusWidget()
        if (not self.requested_play or not self.have_frame or self.network_hold or self.switching_audio
                or qt.QAccessible.isActive()
                or self.seek.isSliderDown() or qt.QApplication.activePopupWidget()
                or qt.QApplication.activeModalWidget() or self.chrome.underMouse()
                or (self.keyboard_focus and focus is not None and self.chrome.isAncestorOf(focus))):
            self.hide_timer.start()
            return
        self.chrome.hide()
        self.header.hide()

    def lock_controls(self, locked=True):
        self.controls_locked = locked
        self.close_settings()
        self.unlock_container.setVisible(locked)
        self.chrome.setVisible(not locked)
        self.header.setVisible(not locked)
        if locked:
            self.hide_timer.stop()
            for name in ('tools_menu', 'chapter_menu', 'receiver_menu'):
                menu = getattr(self, name, None)
                if menu is not None:
                    menu.close()
            self.overlay.setFocus()
        else:
            self.show_controls()

    def escape_playback(self):
        if self.controls_locked:
            self.lock_controls(False)
        elif self.settings_pane.isVisible():
            self.close_settings()
        else:
            self.fullscreen.leave()

    def eventFilter(self, watched, event):
        if not hasattr(self, 'overlay') or self.closing:
            return False
        kind = event.type()
        own_shortcut = watched is self or getattr(watched, 'parent', lambda: None)() is self
        if kind == qt.QEvent.Type.Shortcut and own_shortcut:
            self.keyboard_focus = True
            if self.controls_locked:
                if event.key().toString() == 'Esc':
                    self.lock_controls(False)
                return True
        if isinstance(watched, qt.QWidget) and self.isAncestorOf(watched):
            if kind == qt.QEvent.Type.MouseButtonPress:
                self.keyboard_focus = False
            elif kind == qt.QEvent.Type.FocusIn and event.reason() in (
                    qt.Qt.FocusReason.TabFocusReason, qt.Qt.FocusReason.BacktabFocusReason,
                    qt.Qt.FocusReason.ShortcutFocusReason):
                self.keyboard_focus = True
        if watched is self.overlay:
            if kind == qt.QEvent.Type.MouseMove:
                self.show_controls()
            elif kind == qt.QEvent.Type.MouseButtonDblClick and not self.controls_locked:
                if event.button() != qt.Qt.MouseButton.LeftButton:
                    return False
                fraction = event.position().x() / max(1, self.overlay.width())
                if fraction < .33:
                    self.skip(-10000)
                elif fraction > .67:
                    self.skip(10000)
                else:
                    self.toggle_play()
                self.show_controls()
                return True
            elif kind == qt.QEvent.Type.MouseButtonRelease:
                self.show_controls()
        return False

    def retire_presentation(self):
        self.close_settings()
        self.requested_play = False
        self.network_hold = False
        self.watch_timer.stop()
        self.hide_timer.stop()
        self.network_waits.clear()
        self.fullscreen.leave()
        self.wait_indicator.hide()
        qt.QApplication.instance().removeEventFilter(self)
