"""Volume and mute control for one LibVLC media player."""

from commonUtils.ui import pyside as qt


class VLCAudio(qt.QObject):
    mutedChanged = qt.Signal(bool)

    def __init__(self, player, parent):
        super().__init__(parent)
        self.player = player
        self.level, self.muted = .8, False
        self.suppressed = False
        self.closed = False

    def setVolume(self, value):
        self.level = max(0., min(1., value))
        if not self.closed:
            self.player.audio_set_volume(round(self.level * 100))

    def volume(self):
        return self.level

    def setMuted(self, muted):
        muted = bool(muted)
        if not self.closed:
            self.player.audio_set_mute(muted or self.suppressed)
        if self.muted != muted:
            self.muted = muted
            self.mutedChanged.emit(muted)

    def isMuted(self):
        return self.muted

    def suppress(self, suppressed):
        self.suppressed = suppressed
        if not self.closed:
            self.player.audio_set_mute(suppressed or self.muted)
