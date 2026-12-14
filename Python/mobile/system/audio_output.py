"""App audio consent owner; native adapters report routes, players supply pause."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
import logging
from contextlib import contextmanager
from threading import get_ident
from weakref import WeakSet
from services.audio_output import OutputPolicy, approvals
from services.mobile_prompts import confirm as prompt_confirm, message as prompt_message

_owners = WeakSet()


def for_app(app):
    owner = getattr(app, 'audio_output', None)
    if owner is None:
        app.audio_output = owner = AudioOutput(app)
    return owner


class AudioOutput:
    def __init__(self, app, native=None):
        self.app = app
        self.policy = OutputPolicy()
        self.players = {}
        self.active_players = set()
        self.pending_plays = set()
        self.polling = False
        self.closed = False
        self.pausing = False
        self.ui_thread = get_ident()
        self.protection_pause_pending = False
        self.prompt = None
        self.prompted_revision = None
        self.native = native
        self.interrupted = False
        self.captured = False
        from ..privacy.protection import for_app
        self.scope = for_app(app).process
        try:
            self.scope.listeners.add(self)
            _owners.add(self)
            if native is None:
                from .audio_output_native import monitor
                self.native = monitor(app, self.refresh, self.interrupt)
            self.refresh()
            privacy = getattr(app, 'screen_privacy', None)
            self.capture_changed(bool(privacy is not None and privacy.sensitive() and getattr(privacy, 'captured', False)))
        except Exception:
            try:
                self.dispose()
            except Exception:
                logging.getLogger(__name__).error('Could not roll back audio output setup.')
            raise

    def approved(self):
        try:
            return approvals(self.app.preferences.values.get('approved_bluetooth_devices', '[]'))
        except ValueError:
            return {}  # Invalid consent data grants no Bluetooth approval.

    def register(self, player, pause, *, continues_after_display_disconnect=None):
        if self.closed:
            return
        self.players[player] = pause, continues_after_display_disconnect

    def unregister(self, player):
        self.set_playback_active(player, False)
        self.players.pop(player, None)

    @property
    def tracks_playback(self):
        return getattr(self.native, 'set_polling', None) is not None

    def set_playback_active(self, player, active):
        if self.closed or player not in self.players or not self.tracks_playback:
            return
        if active:
            self.active_players.add(player)
        else:
            self.active_players.discard(player)
        self._update_polling()

    @contextmanager
    def monitor_opening(self):
        context = self.play_context()
        if self.closed or context[0] is None or not self.tracks_playback:
            yield context
            return
        opening = object()
        self.pending_plays.add(opening)
        self._update_polling()
        try:
            yield context
        finally:
            self.pending_plays.discard(opening)
            self._update_polling()

    def _update_polling(self):
        active = bool(self.active_players or self.pending_plays)
        if not self.closed and active != self.polling:
            self.native.set_polling(active)
            self.polling = active

    def protected(self):
        return self.scope.protected()

    def protection_changed(self, active):
        if self.closed:
            return
        self.policy.revision += 1
        self.policy.pause()  # Close permission before scheduling native/UI work.
        self.protection_pause_pending = True
        if get_ident() == self.ui_thread:
            self._apply_protection_pause()
        elif not self.app.loop.is_closed():
            self.app.loop.call_soon_threadsafe(self._apply_protection_pause)

    def _apply_protection_pause(self):
        if self.protection_pause_pending:
            self.protection_pause_pending = False
            self.pause()

    def refresh(self, *, lost=False, display_lost=False):
        if self.closed:
            return
        self.scope.changed()
        protected = self.protected()
        outputs = self.outputs(refresh=True)
        changed = self.policy.observe(outputs, require_consent=protected)
        if lost and not changed:
            self.policy.revision += 1
        if lost or (protected and changed):
            continuing = ()
            if display_lost and outputs and not protected and self.policy.manual_play:
                continuing = {player for player, (_, check) in self.players.items() if check and check()}
            self._pause_players(continuing=continuing)
        if protected and changed and self.players:
            self.offer()

    def outputs(self, *, refresh=False):
        try:
            if refresh:
                # Keep Android's change detector aligned with the route used
                # for consent, including selection changes that happened at idle.
                return getattr(self.native, 'refresh_outputs', self.native.outputs)()
            return self.native.outputs()
        except Exception:
            return None

    def pause(self):
        if not self.closed:
            self._pause_players()

    def _pause_players(self, *, retiring=False, continuing=()):
        if not continuing:
            self.policy.pause()
            self.pending_plays.clear()
            self._update_polling()
        if self.pausing:
            return
        self.pausing = True
        failure = None
        try:
            for player, (pause, _) in tuple(self.players.items()):
                if player in continuing:
                    continue
                try:
                    pause()  # Explicit pause, never toggle or resume.
                except Exception as error:
                    failure = failure or error
                else:
                    if retiring:
                        self.players.pop(player, None)
        finally:
            self.pausing = False
        if failure is not None:
            raise failure

    def interrupt(self, active):
        if self.closed:
            return
        self.interrupted = bool(active)
        self.invalidate()  # Ending an interruption does not grant playback permission.

    def capture_changed(self, blocked):
        if self.closed:
            return
        changed = bool(blocked) and not self.captured
        self.captured = bool(blocked)  # Close permission before reentrant pause callbacks.
        if changed:
            for owner in tuple(_owners):
                if owner.scope is self.scope:
                    owner.invalidate()

    def available(self):
        captured = any(owner.captured for owner in tuple(_owners)
                       if owner.scope is self.scope)
        try:
            return (not self.closed and not self.pausing and not self.protection_pause_pending
                    and not self.interrupted and not captured
                    and getattr(self.app, 'active_host', True) and not self.native.in_call())
        except Exception:
            return False

    def permitted(self):
        if not self.available() or not self.policy.manual_play:
            return False
        if not self.protected():
            return True
        # A query at audio submission can beat the monitor. Remember the loss
        # even if the original route returns before a callback is delivered.
        if self.policy.matches(self.outputs()):
            return self.policy.permitted(self.approved())
        self.policy.pause()
        self.policy.revision += 1
        self.app.loop.call_soon_threadsafe(self._deliver_route_loss, self.policy.revision)
        return False

    def _deliver_route_loss(self, revision):
        # A native callback or a fresh Play may already have handled this change.
        if not self.closed and revision == self.policy.revision and not self.policy.manual_play:
            self.refresh(lost=True)

    def prepare(self):
        try:
            prepare = getattr(self.native, 'prepare', None)
            if prepare is None or prepare():
                return True
        except Exception:
            pass
        self.policy.observe(None)
        self.pause()
        return False

    def play_context(self):
        # Incorporate changes already observable at selection time, including
        # an undelivered callback in another scene.
        if not self.protected():
            return None, None
        self.refresh()
        return self.policy.revision, self.policy.identities(self.policy.route)

    def request_play(self, *, context=None):
        if not self.available():
            return False
        # Bind a protected Play to the output selected at the gesture. Audio
        # activation may switch even between two individually approved headsets.
        current = self.play_context()
        if context is not None and context != current:
            return False
        revision, selected = current
        if not self.prepare():
            self.offer(explicit=True)
            return False
        self.refresh()
        if not self.available():
            return False
        if not self.protected():
            if selected is not None:
                return False
            self.policy.manual_play = True
            return True
        live = self.outputs()
        if not self.policy.matches(live):
            self.refresh()
            return False
        if revision != self.policy.revision or selected != self.policy.identities(live):
            # An old opening must not cancel a newer, intentional Play either.
            return False
        if self.policy.request_play(self.approved()):
            return True
        self.offer(explicit=True)
        return False

    def interactive(self):
        privacy = getattr(self.app, 'screen_privacy', None)
        return self.available() and (privacy is None or (
            not privacy.inactive and not any(gate.locked for gate in privacy.gates())))

    def offer(self, *, explicit=False):
        if self.closed or self.prompt is not None or not self.protected() or not self.interactive():
            return
        if explicit:
            self.prompted_revision = None
        if self.prompted_revision == self.policy.revision:
            return
        self.prompted_revision = self.policy.revision
        if not self.policy.identified() or self.policy.pending(self.approved()):
            self.prompt = self.app.loop.create_task(self.ask(self.policy.revision))

    async def ask(self, revision):
        def valid():
            return revision == self.policy.revision and self.protected() and self.interactive()
        try:
            if not valid():
                return
            pending = self.policy.pending(self.approved())
            if not self.policy.identified():
                await prompt_message(self.app.main_window, 'Audio output unavailable',
                    'Playback is paused because the selected audio output cannot be identified. '
                    'Select an identifiable output in system controls and press Play again. '
                    'Manage saved approvals in Settings → Privacy & Security.', valid=valid)
                return
            if not pending:
                return
            names = ', '.join(item.label for item in pending)
            accepted = await prompt_confirm(self.app.main_window, 'Approve Bluetooth audio?',
                f'Allow session-only audio playback through {names}? This applies to video and read-aloud while session-only protection is active. '
                'Adding approval leaves playback paused. Press Play separately when ready. '
                'You can remove approval in Settings → Privacy & Security.', valid=valid)
            self.refresh()
            # A route/credential/lifecycle transition invalidates an old decision.
            if (accepted and self.protected() and self.available() and self.policy.revision == revision
                    and self.policy.pending(self.approved()) == pending):
                self.save({**self.approved(), **{item.identity: item.label for item in pending}})
        except (OSError, ValueError):
            await prompt_message(self.app.main_window, 'Approval was not saved',
                'Playback remains paused. Try again in Settings → Privacy & Security.', valid=valid)
        finally:
            self.prompt = None
            # A stale decision leaves playback paused; only a new Play asks again.

    def save(self, values):
        self.app.preferences.save(approved_bluetooth_devices=json.dumps(
            [dict(id=key, name=name) for key, name in sorted(values.items())]))
        # The list affects protected playback only; ordinary playback ignores it.
        for owner in tuple(_owners):
            if owner.scope is self.scope:
                if owner is not self:
                    owner.app.preferences.reload()
                owner.policy.revision += 1
                if owner.protected():
                    owner.pause()

    def invalidate(self, *, pause=True):
        self.policy.revision += 1
        if pause:
            self.pause()

    def dispose(self):
        self.closed = True
        self.active_players.clear()
        self.pending_plays.clear()
        failure = None
        try:
            self._pause_players(retiring=True)
        except Exception as error:
            failure = error
        if self.prompt is not None:
            try:
                self.prompt.cancel()
            except Exception as error:
                failure = failure or error
            else:
                self.prompt = None
        if self.native is not None:
            try:
                self.native.dispose()
            except Exception as error:
                failure = failure or error
            else:
                self.native = None
        self.scope.listeners.discard(self)
        _owners.discard(self)
        if failure is not None:
            raise failure
