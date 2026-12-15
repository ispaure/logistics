"""Mobile AirPlay preparation: remuxed stream ownership from preparation until native release."""

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event
from typing import TYPE_CHECKING

from commonUtils.runtime.operations import drain_worker
from ...casting.mobile.contract import CastAction, CastOutput

if TYPE_CHECKING:
    from .mkv import MKVStream


@dataclass
class _AirPlayPreparation:
    """Resources owned by one preparation until native accepts its stream."""
    cancel: Event = field(default_factory=Event)
    stream: 'MKVStream | None' = None


class MobileAirPlay:
    """Mixin for `MobileVideo`: prepares, hands over and drains AirPlay streams."""

    async def prepare_airplay(self, token):
        admission = self.cast_admission
        if (self.closed or self.switching_player or admission is None or not token
                or not admission.transition(self, CastOutput.AIRPLAY, CastAction.CHECK, token)
                or self.native.airplay_active()):
            return
        self.switching_player = True
        self.airplay_job = self.app.loop.create_task(self._prepare_airplay(token))
        try:
            await self.airplay_job
        except asyncio.CancelledError:
            if not self.closed:
                self.native.cancel_airplay_preparation(token)
            raise
        finally:
            self.cancel_remux = None
            self.switching_player = False

    async def _prepare_airplay(self, token):
        from .ios import airplay_file

        admission = self.cast_admission
        provisional = _AirPlayPreparation()
        accepted = False
        try:
            if not admission.transition(self, CastOutput.AIRPLAY, CastAction.CHECK, token):
                return
            if self.hidden or not self.allowed(external=True):
                raise ValueError('AirPlay is unavailable for this video.')
            path = airplay_file(self)
            if path is None:
                raise ValueError('AirPlay is unavailable for this video.')
            await self._prepare_airplay_stream(path, provisional)
            # Remux preparation can outlive access or this presentation. Native
            # acceptance is the ownership boundary, after fresh authorization.
            if not admission.transition(self, CastOutput.AIRPLAY, CastAction.CHECK, token):
                return
            if not self.allowed(external=True):
                raise ValueError('AirPlay is unavailable for this video.')
            self.content.check()
            accepted = self.native.start_airplay(path, provisional.stream)
            if accepted:
                self.mkv_stream, provisional.stream = provisional.stream, None
            else:
                self.native.airplay_preparation_failed('AirPlay could not start.')
        except (OSError, ValueError, NameError) as error:
            if admission.transition(self, CastOutput.AIRPLAY, CastAction.CHECK, token):
                self.native.airplay_preparation_failed(str(error) or 'AirPlay could not prepare this video.')
        finally:
            if not accepted and admission.transition(self, CastOutput.AIRPLAY, CastAction.CHECK, token):
                self.native.cancel_airplay_preparation(token)
            if provisional.stream is not None:
                await self._discard_airplay_stream(provisional.stream)

    async def finish_airplay(self, token):
        admission = self.cast_admission
        if (admission is None or self.closed
                or self.airplay_finishing == token
                or not admission.retiring(self, CastOutput.AIRPLAY, token)):
            return
        self.airplay_finishing = token
        try:
            await self.drain_airplay()
            if not self.closed:
                admission.transition(self, CastOutput.AIRPLAY, CastAction.RELEASE, token)
        finally:
            self.airplay_finishing = None

    async def drain_airplay(self):
        preparation = self.airplay_job
        if preparation is not None:
            await drain_worker(preparation)
        if self.airplay_provisional is not None:
            await self._discard_airplay_stream(self.airplay_provisional)
        if self.airplay_stream_close is not None:
            await asyncio.shield(self.airplay_stream_close)
        await self.release_airplay_stream()
        self.airplay_job = None

    async def _prepare_airplay_stream(self, path: Path, provisional: _AirPlayPreparation):
        """Recover every worker result into the caller's cleanup scope."""
        from .mkv import MKVStream, UnsupportedAirPlayMedia

        if path.suffix.lower() not in {'.mkv', '.mp4', '.m4v', '.mov'}:
            return None
        self.native.status('Preparing AirPlay…')
        self.cancel_remux = provisional.cancel
        preparation = self.app.loop.create_task(asyncio.to_thread(
            MKVStream, self, path, provisional.cancel))
        try:
            provisional.stream = await asyncio.shield(preparation)
        except UnsupportedAirPlayMedia:
            # AVFoundation can play wider MP4/MOV profiles with embedded text
            # tracks. MKV requires remuxing; other failures never opt into fallback.
            if path.suffix.lower() == '.mkv':
                raise
            return None
        except asyncio.CancelledError:
            provisional.cancel.set()
            await drain_worker(preparation)
            if not preparation.cancelled() and preparation.exception() is None:
                provisional.stream = preparation.result()
            raise

    async def _discard_airplay_stream(self, stream):
        """Finish provisional cleanup before propagating preparation cancellation."""
        self.airplay_provisional = stream
        worker = self.app.loop.create_task(asyncio.to_thread(stream.close))
        try:
            await asyncio.shield(worker)
        except asyncio.CancelledError:
            await drain_worker(worker)
            worker.result()
            self.airplay_provisional = None
            raise
        self.airplay_provisional = None

    async def release_airplay_stream(self):
        # Detach the retained stream once; this coroutine owns its close barrier.
        stream, self.mkv_stream = self.mkv_stream, None
        if stream is not None:
            worker = self.airplay_stream_close = self.app.loop.create_task(asyncio.to_thread(stream.close))
            try:
                await drain_worker(worker)
                worker.result()
            except BaseException:
                self.mkv_stream = stream
                raise
            finally:
                self.airplay_stream_close = None
