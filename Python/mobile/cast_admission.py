"""One process-wide video output owner across live mobile scenes."""

from itertools import count
from threading import Lock

from features.video.mobile.cast_contract import CastAction, CastOutput


class CastAdmission:
    def __init__(self, changed=lambda: None):
        self._changed = changed
        self._lock = Lock()
        self._sequence = count(1)
        self._owner = None
        self._claims = {}

    @property
    def owner(self):
        with self._lock:
            return self._owner

    def blocked(self, player):
        with self._lock:
            return self._owner is not None and self._owner is not player

    def phase(self, player, output):
        """The player's current phase for one output, or None without a claim."""
        with self._lock:
            claim = self._claims.get(output) if self._owner is player else None
            return claim[1] if claim else None

    def transition(self, player, output, action, token=0):
        """Match the live scene/player and the exact attempt before mutating it."""
        with self._lock:
            result = self._transition(player, output, action, token)
        if result and action != CastAction.CHECK:
            self._changed()
        return result

    def _transition(self, player, output, action, token):
        if self._owner is not None and self._owner is not player:
            return 0
        live = (not player.closed and player.app.active_host
                and getattr(player.app, 'video_player', None) is player)
        claim = self._claims.get(output)
        if not token and action in (CastAction.CHECK, CastAction.ACQUIRE):
            if not live or claim or any(
                    kind != CastOutput.DISPLAY or phase == CastAction.RETIRE
                    for kind, (_, phase) in self._claims.items()):
                return 0
            if action == CastAction.CHECK:
                return 1
            self._owner = player
            token = next(self._sequence)
            self._claims[output] = (token, CastAction.ACQUIRE)
            return token
        if not claim or not token or claim[0] != token:
            return 0
        phase = claim[1]
        if action == CastAction.CHECK:
            return token if live and phase != CastAction.RETIRE else 0
        if action == CastAction.RELEASE:
            if phase != CastAction.RETIRE:
                return 0
            del self._claims[output]
            if not self._claims:
                self._owner = None
            return token
        if (action == CastAction.RETIRE and phase != CastAction.RETIRE
                or live and action == CastAction.PREPARE and phase == CastAction.ACQUIRE
                or live and action == CastAction.ACTIVE and phase == CastAction.PREPARE):
            self._claims[output] = (token, action)
            return token
        return 0

    def retiring(self, player, output, token):
        with self._lock:
            return self._owner is player and self._claims.get(output) == (token, CastAction.RETIRE)

    def retire_player(self, player):
        with self._lock:
            if self._owner is not player:
                return
            for output, (token, _) in self._claims.items():
                self._claims[output] = (token, CastAction.RETIRE)
        self._changed()

    def release_player(self, player):
        """Finish closing the player after its native and stream barriers."""
        with self._lock:
            if self._owner is not player or not all(
                    phase == CastAction.RETIRE for _, phase in self._claims.values()):
                return
            self._claims.clear()
            self._owner = None
        self._changed()
