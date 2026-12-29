"""Rubicon presentation of the iOS video controllers."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
from ...casting.mobile.contract import CastAction, CastOutput


def native_value(owner, name):
    value = getattr(owner, name)
    return value() if callable(value) else value


class IOSVideo:
    def __init__(self, owner, position, subtitles):
        import json
        from ctypes import c_bool, c_long, c_uint64
        from rubicon.objc import ObjCClass, Block
        self.owner = owner
        self.disposed = False
        self.disposal = None
        self.dismissal = None
        self.presentation = None
        self.display = getattr(getattr(owner.app, 'scene_manager', None), 'external_comics', None)
        self.display_registration = None
        self.native = ObjCClass('LGVideoController').alloc().init()
        self.native.videoURL = owner.transport.url
        self.native.usesXvidAVI = owner.uses_xvid_avi
        self.native.startMilliseconds = position
        self.native.knownDuration = owner.progress.duration
        self.native.restricted = owner.restricted
        self.cast_blocked = Block(lambda: owner.cast_admission.blocked(owner), c_bool)
        self.cast_transition = Block(self.transition_cast, c_uint64, c_long, c_long, c_uint64)
        self.native.castBlocked = self.cast_blocked
        self.native.castTransition = self.cast_transition
        if ordinary_local_video(owner.content):
            self.background_audio_allowed = Block(lambda: not owner.restricted, c_bool)
            self.native.backgroundAudioAllowed = self.background_audio_allowed
        self.native.airPlayAvailable = airplay_file(owner) is not None
        self.airplay_allowed = Block(self.airplay_source_allowed, c_bool)
        self.native.airPlayAllowed = self.airplay_allowed
        self.airplay_source_trace = Block(self.trace_airplay_source, None)
        self.native.airPlaySourceTrace = self.airplay_source_trace
        self.native.subtitleJSON = json.dumps(subtitles)
        self.allowed = Block(lambda external: owner.playback_allowed(bool(external)), c_bool, c_bool)
        self.seek_allowed = Block(owner.allowed, c_bool)
        self.request_play = Block(lambda: owner.request_play(), c_bool)
        self.native.requestPlay = self.request_play
        self.closed = Block(lambda: owner.app.loop.create_task(owner.close()), None)
        self.native.allowed = self.allowed
        self.native.seekAllowed = self.seek_allowed
        self.native.closed = self.closed
        self.external_display_allowed = Block(lambda: self.display is not None
            and self.display.allowed_host(owner.app) and owner.allowed(external=True), c_bool)
        self.native.externalDisplayAllowed = self.external_display_allowed
        if self.display is not None:
            self.output_changed = Block(lambda: owner.app.loop.call_soon_threadsafe(self.display.refresh), None)
            self.native.externalOutputChanged = self.output_changed
        from rubicon.objc import objc_id, ObjCInstance
        self.command = Block(lambda name, value: owner.controls.dispatch(str(ObjCInstance(name)), str(ObjCInstance(value))), None, objc_id, objc_id)
        self.native.command = self.command
        from .controls import native_options
        self.native.optionsJSON = native_options(owner.controls.settings.json(), owner.content)
        self.container = ObjCClass('LGVideoNavigationController').alloc().initWithRootViewController(self.native)
        self.container.modalPresentationStyle = 0
        self.container.overrideUserInterfaceStyle = 2
        self.container.view.backgroundColor = native_value(ObjCClass('UIColor'), 'blackColor')
        self.container.navigationBar.tintColor = native_value(ObjCClass('UIColor'), 'whiteColor')
        self.native.loadViewIfNeeded()

    def present(self):
        self.refresh_cast_admission()
        if self.display is not None:
            self.display.select(self.owner.app)
        self.show()

    def transition_cast(self, output, action, token):
        owner = self.owner
        result = owner.cast_admission.transition(owner, CastOutput(output), CastAction(action), token)
        if (result and output == CastOutput.AIRPLAY and action == CastAction.RETIRE
                and owner.cancel_remux is not None):
            owner.cancel_remux.set()
        return result

    def refresh_cast_admission(self):
        self.native.refreshCastAdmission()
        if self.display is None or self.disposed:
            return
        if self.owner.cast_admission.blocked(self.owner):
            self.unregister_display()
        elif self.display_registration is None and self.container.presentingViewController is not None:
            self.display_registration = self.display.register_ios_controller(self.container)

    def set_external_display(self, view):
        return bool(self.native.moveVideoToExternalHost(view))

    def external_display_diagnostics(self):
        import json
        return json.loads(str(self.native.externalDisplayDiagnosticJSON()))

    def refresh_display_diagnostics(self):
        if self.display is not None:
            self.display.diagnose_ios()

    def revoke_external_display(self):
        self.native.revokeExternalVideo()

    def disconnect_external_display(self):
        self.native.externalDisplayDisconnected()

    def continues_after_display_disconnect(self):
        return bool(self.native.continuesAfterDisplayDisconnect())

    def airplay_source_allowed(self):
        if not self.owner.allowed(external=True):
            return False
        try:
            self.owner.content.check()
        except (OSError, ValueError):
            return False
        return True

    def airplay_active(self):
        return bool(self.native.hasAirPlay())

    def trace_airplay_source(self):
        import json
        stream = self.owner.mkv_stream
        if stream is not None:
            self.native.logAirPlaySource(json.dumps(stream.request_diagnostics()))

    def start_airplay(self, path, stream):
        from rubicon.objc import ObjCClass
        player = ObjCClass('AVPlayer').alloc().init()
        url = ObjCClass('NSURL')
        source = url.URLWithString(stream.url) if stream else url.fileURLWithPath(str(path))
        return bool(self.native.beginAirPlay(player, URL=source, title=path.name))

    def airplay_preparation_failed(self, message):
        self.native.airPlayPreparationFailed(message)

    def cancel_airplay_preparation(self, token):
        self.native.cancelAirPlayPreparation(token)

    def configure(self, settings, queue):
        from .controls import native_options
        self.native.configurePlayback(native_options(settings, self.owner.content), queue=queue)

    def seek(self, position):
        self.native.seekToMilliseconds(position)

    def add_subtitle(self, url):
        self.native.attachSubtitleURL(url)

    def subtitle_browser(self, entries):
        self.native.showSubtitleBrowser(entries)

    def cached_ranges(self, value):
        import json
        self.native.showCachedRanges(json.dumps(value))

    def presentation_visible(self):
        return bool(self.native.presentationVisible())

    def cache_ranges_visible(self):
        return bool(self.native.cacheRangesVisible())

    def progress_active(self):
        return bool(self.native.progressActive())

    def position(self):
        return int(self.native.positionMilliseconds()), bool(self.native.completed())

    def progress_position(self):
        self.owner.progress.duration = int(self.native.durationMilliseconds())
        return int(self.native.checkpointPosition()), bool(self.native.completed())

    def network_waiting(self, waiting):
        self.native.setNetworkWaiting(waiting)

    def transport_failed(self, message):
        self.native.setTransportFailure(message)

    def invalidate_chapters(self):
        self.native.invalidateChapters()

    def play(self):
        self.native.startByUser()

    def play_on_tv(self, *, wait=False):
        """Start on the selected AirPlay TV, or locally when this video cannot.

        ``wait`` continues AirPlay from the previous video: the route may
        reappear only after that player has released it.
        """
        self.native.playOnSelectedTVWaiting(wait)

    def tv_connected(self):
        # A dedicated external-display scene exists only while iOS mirrors to
        # a screen. The native side still requires an AirPlay audio route.
        return bool(self.display is not None and self.display.ios)

    @property
    def system_airplay(self):
        """AVKit owns the TV; the mirrored-display window yields to it."""
        return not self.disposed and bool(self.native.hasAirPlay())

    def pause(self):
        self.native.pause()

    def pause_for_background(self):
        self.native.background()

    def status(self, message):
        self.native.showStatus(message)

    def hide(self):
        if self.presentation is not None:
            self.presentation.cancel()
            self.presentation = None
        self.native.suspendForLock()
        self.dismiss()

    def dismiss(self):
        # Dismiss the video and any alert or menu presented above it together.
        presenter = self.container.presentingViewController
        if (presenter is not None and presenter.presentedViewController == self.container
                and (self.dismissal is None or self.dismissal.done())):
            from rubicon.objc import Block
            loop = self.owner.app.loop
            done = self.dismissal = loop.create_future()
            self.dismissal_callback = Block(lambda: loop.call_soon_threadsafe(done.set_result, None), None)
            presenter.dismissViewControllerAnimated(False, completion=self.dismissal_callback)
        self.unregister_display()
        return self.dismissal

    def unregister_display(self):
        registration = getattr(self, 'display_registration', None)
        if registration is not None:
            self.container.unregisterSceneAccessory(registration)
            self.display_registration = None

    def show(self):
        if self.disposed or self.owner.closed or self.owner.hidden or not self.owner.allowed():
            self.presentation = None
            return
        if self.dismissal is not None and not self.dismissal.done():
            self.presentation = self.owner.app.loop.call_later(.05, self.show)
            return
        self.presentation = None
        self.native.revealSurface()
        host = self.owner.app.main_window._impl.native.rootViewController
        while host.presentedViewController:
            presented = host.presentedViewController
            if presented == self.container:
                return
            if (native_value(presented, 'isBeingDismissed')
                    or native_value(presented, 'isBeingPresented')):
                self.presentation = self.owner.app.loop.call_later(.05, self.show)
                return
            host = presented
        if native_value(host, 'isBeingDismissed') or native_value(host, 'isBeingPresented'):
            self.presentation = self.owner.app.loop.call_later(.05, self.show)
            return
        if (self.display is not None and self.display_registration is None
                and not self.owner.cast_admission.blocked(self.owner)):
            self.display_registration = self.display.register_ios_controller(self.container)
        host.presentViewController(self.container, animated=False, completion=None)

    async def wait_ready(self):
        import asyncio
        for _ in range(100):
            if self.disposed or self.owner.closed:
                return False
            view = native_value(self.native, 'view')
            if (self.native.player is not None and native_value(view, 'window') is not None
                    and not native_value(self.container, 'isBeingPresented')):
                return True
            await asyncio.sleep(.05)
        raise RuntimeError('Video presentation did not finish. Close and reopen the video.')

    def dispose(self):
        if self.disposal is not None:
            return self.disposal
        from rubicon.objc import Block
        loop = self.owner.app.loop
        done = self.disposal = loop.create_future()
        self.disposed = True
        if self.presentation is not None:
            self.presentation.cancel()
            self.presentation = None
        remaining = 2
        def finished():
            nonlocal remaining
            remaining -= 1
            if not remaining:
                done.set_result(None)
        def notify():
            # Wait for decoder retirement and the picker/presentation dismissal.
            loop.call_soon_threadsafe(finished)
        self.retirement_callback = Block(notify, None)
        try:
            self.native.retireWithCompletion(self.retirement_callback)
        except BaseException:
            self.disposal = None
            raise
        dismissal = self.dismiss()
        if dismissal is not None and not dismissal.done():
            dismissal.add_done_callback(lambda _: notify())
        else:
            notify()
        if self.display is not None:
            self.display.refresh()
        return self.disposal


def ordinary_local_video(content):
    from services.documents.progress_identity import ordinary_local_provider

    return (not content.remote and content.source.backend is None
            and ordinary_local_provider(content.provider) is content.provider)


def airplay_file(owner):
    """Resolve a direct file URL only for ordinary, unmapped local storage."""
    content = owner.content
    if (owner.app.preferences.values.get('native_video_airplay') != 'true'
            or Path(content.path).suffix.lower() not in {'.mp4', '.mov', '.m4v', '.mkv'}
            or not ordinary_local_video(content) or not owner.allowed(external=True)):
        return None
    try:
        path = content.provider.local_move_path(content.path)
        content.check()
        return path
    except (OSError, ValueError):
        return None
