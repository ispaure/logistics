"""Tracked UIKit scene extension; ordinary workspaces own each native window."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import json
from typing import Literal
from uuid import uuid4

from services.mobile_prompts import set_window_available

from ...documents.window_owners import WindowOwners


def is_workspace_scene(role):
    return str(role) == 'UIWindowSceneSessionRoleApplication'


def is_external_scene(role):
    return str(role) in ('UIWindowSceneSessionRoleExternalDisplayNonInteractive',
                         'UIWindowSceneSessionRoleExternalDisplay')


@dataclass(frozen=True)
class WorkspaceSceneAdmission:
    outcome: Literal['reuse-primary', 'create-secondary', 'reject', 'invalid-activity']
    identifier: str
    origin: object = None
    deferred_workspace: str | None = None


class SceneManager:
    def __init__(self, app, *, prepare_only=False):
        self.app = app
        self.owners = WindowOwners()
        from features.video.casting.mobile.admission import CastAdmission
        self.cast_admission = CastAdmission(self.cast_ownership_changed)
        from ...system.external_display import ExternalComicDisplay
        self.external_comics = ExternalComicDisplay(self)
        if not prepare_only:
            self.owners.attach('primary', app)
            self.bind_workspace('primary', app)
        self.scenes = {}
        self.primary_disconnected = False
        self.primary_disconnects = 0
        self.deferred_workspace = None
        self.application = None
        self.ipad = False
        self.workspace_device = False
        self.pending = {}
        self.error = ''
        self.delegate = self.old_delegate = None
        if type(app._impl).__module__.startswith('toga_iOS.'):
            self.install_ios()

    def cast_ownership_changed(self):
        # Apply audio isolation before a new native output can start. Defer
        # display rebinding until the native call that changed ownership returns.
        from threading import current_thread, main_thread
        owner = self.cast_admission.owner
        if owner is not None and current_thread() is main_thread():
            self.refresh_cast_controls(excluding=owner)
        self.app.loop.call_soon_threadsafe(self.refresh_cast_controls)
        self.app.loop.call_soon_threadsafe(self.external_comics.refresh)

    def refresh_cast_controls(self, excluding=None):
        for host in tuple(self.owners.hosts.values()):
            player = self.external_comics.current_video(host)
            if player is excluding:
                continue
            refresh = getattr(getattr(player, 'native', None), 'refresh_cast_admission', None)
            if refresh is not None:
                refresh()

    def activate(self):
        if type(self.app._impl).__module__.startswith('toga_iOS.'):
            from rubicon.objc import ObjCClass
            application = ObjCClass('UIApplication').sharedApplication
            self.delegate = application.delegate
            self.application = application
            from ...ui.fold_layout import is_iphone_duo
            self.ipad = int(ObjCClass('UIDevice').currentDevice.userInterfaceIdiom) == 1
            self.workspace_device = self.ipad or is_iphone_duo()

    @property
    def supported(self):
        return self.creation_available(self.app)

    def creation_available(self, host):
        return bool(self.workspace_device and self.application is not None and self.application.supportsMultipleScenes
                    and (self.ipad or getattr(host, '_hinge_status', 0) in (2, 3)))

    @staticmethod
    def accepts_scene_events(host):
        owner = host.__dict__.get('_host_lifecycle')
        return getattr(host, 'active_host', True) and not getattr(owner, 'secondary_retired', False)

    @staticmethod
    def sibling_foreground(host):
        manager = getattr(host, 'scene_manager', None)
        application = getattr(manager, 'application', None)
        if application is None or int(application.applicationState) != 0:
            return False
        return any(other is not host and getattr(other, 'scene_active', False)
                   and SceneManager.accepts_scene_events(other) and int(other.native_scene.activationState) == 0
                   for other in manager.scenes.values())

    @staticmethod
    def scene_activity(host, active):
        if not SceneManager.accepts_scene_events(host):
            return
        host.scene_active = active
        # UIKit may activate the startup window before workspace construction
        # has installed privacy/focus handlers. Its privacy owner refreshes on
        # construction; do not dispatch through an unfinished host.
        privacy = getattr(host, 'screen_privacy', None)
        if privacy is None:
            return
        if active:
            privacy.reveal()
            host.main_window.on_gain_focus()
        else:
            if SceneManager.sibling_foreground(host):
                privacy.shield_scene()
            else:
                privacy.interrupt()
            host.checkpoint()

    def bind_workspace(self, key, host):
        host.window_id = key
        host.scene_manager = self
        host.workspace.window_owners = self.owners
        host.workspace.window_id = key
        if key == 'primary':
            host.preferences.changed = self.preferences_changed
            host.recent_documents.changed = self.recent_changed
        for session in host.workspace.sessions.values():
            # Restored manifests carry no live views. The first window to restore
            # a resource retains its writer; another keeps an unavailable entry.
            try:
                self.owners.claim(key, session.identity, private=session.private_access)
            except ValueError:
                pass

    def preferences_changed(self, origin, keys):
        # Feature changes already coordinate checks and rendering for all hosts.
        keys = keys - {'disabled_features', 'sub_features'}
        if not keys:
            return
        origin = origin or self.app
        for host in tuple(self.owners.hosts.values()):
            if host is not origin:
                host.loop.call_soon(self.refresh_preferences, host, keys)

    @staticmethod
    def refresh_preferences(host, keys):
        if not host.active_host:
            return
        settings = host.routes.screens['settings']
        if (host.native_host.state.destination == 'settings'
                and (not settings or settings[-1][0] == 'settings-category')):
            host.show_settings(present=False, preserve_category=True)
            host.routes.render('settings')
        from ...reading.font_scaling import FONT_KEYS, refresh
        if keys.intersection((*FONT_KEYS, 'markdown_justify', 'epub_justify')):
            refresh(host)
        from services.skins.profile import CONTRAST, GHOST, REFRESH, SIMULATE, TEXTURE, TONE
        if keys & {'accent_hue', 'accent_saturation', 'notebook_paper_appearance', 'pdf_paper_appearance',
                   CONTRAST, GHOST, REFRESH, SIMULATE, TEXTURE, TONE}:
            from ...ui.appearance.theme import configure_android_eink
            configure_android_eink(host)
            host.refresh_native_theme()
        if 'seasonal_snow' in keys:
            host.seasonal_snow.refresh()
        folder = host.__dict__.get('_folder_controller')
        if 'workspace_folder_view' in keys and folder is not None and folder.folder_picker_view is not None:
            folder._style_folder_view_toggle()
            folder.update_folder_list(folder.folder_all_choices)

    def recent_changed(self):
        if len(self.owners.hosts) > 1:
            self.app.loop.call_soon(self.refresh_recent)

    def refresh_recent(self):
        for host in tuple(self.owners.hosts.values()):
            if host.active_host and host.native_host.state.destination == 'documents':
                hub = host.hub_controller()
                if getattr(hub, 'documents_view', None) == 'Recent':
                    hub.refresh_document_list()

    def new_window(self, widget=None, *, origin=None, workspace_id=None, **kwargs):
        self.reconcile_scenes()
        if origin is None and self.primary_disconnected:
            origin = next((host for host in self.scenes.values() if host is not self.app), None)
        origin = origin or self.app
        if (getattr(self.app, '_reset_scheduled', False) or not self.accepts_scene_events(origin)
                or (origin is self.app and self.primary_disconnected)
                or not any(host is origin for host in self.owners.hosts.values())):
            return False
        if not self.creation_available(origin):
            self.failed(origin, 'Another window is unavailable on this display.')
            return False
        recovering_primary = self.primary_disconnected and workspace_id is None
        if not recovering_primary and not self.owners.can_add():
            self.failed(origin, 'Close protected items or another window before opening a new window.')
            return False
        if any(request[0] is origin for request in self.pending.values()):
            return False
        if not recovering_primary and workspace_id is None:
            workspace_id = self.deferred_workspace
        from rubicon.objc import ObjCClass, Block, objc_id
        options = ObjCClass('UIWindowSceneActivationRequestOptions').alloc().init()
        options.requestingScene = origin.native_scene
        existing = self.owners.hosts.get(workspace_id)
        if existing is not None:
            ObjCClass('UIApplication').sharedApplication.requestSceneSessionActivation(
                existing.native_scene.session, userActivity=None, options=options,
                errorHandler=Block(lambda error: self.failed(origin), None, objc_id))
            return True
        from ...documents.workspace import uuid
        identifier = workspace_id if workspace_id is not None else uuid4().hex
        if not uuid(identifier):
            raise ValueError('Invalid window identity.')
        if identifier in self.pending:
            return False
        activity = ObjCClass('NSUserActivity').alloc().initWithActivityType('io.github.ispaure.logistics.workspace')
        activity.userInfo = {'workspace': identifier}
        def rejected(error):
            if self.pending.get(identifier) is request:
                self.take_request(identifier)
                self.failed(origin)
        handler = Block(rejected, None, objc_id)
        timeout = origin.loop.call_later(30, rejected, None)
        self.pending[identifier] = request = origin, handler, recovering_primary, timeout
        try:
            self.application.requestSceneSessionActivation(
                None, userActivity=activity, options=options, errorHandler=handler)
        except Exception:
            rejected(None)
            return False
        return True

    def take_request(self, identifier):
        request = self.pending.pop(identifier, None)
        if request is not None:
            request[3].cancel()
        return request

    def reconcile_scenes(self):
        if not self.application:
            return
        from rubicon.objc import ObjCClass
        opened = {str(session.persistentIdentifier) for session in ObjCClass('UIApplication').sharedApplication.openSessions.allObjects()}
        for host in list(self.scenes.values()):
            if str(host.native_scene.session.persistentIdentifier) not in opened:
                self.disconnect(host)

    def failed(self, origin, message='The system could not open another window.'):
        self.error = message
        status = getattr(origin, 'settings_status', None)
        if status is not None and self.accepts_scene_events(origin):
            status.text = message

    def close_window(self, host):
        if host is self.app or not host.checkpoint():
            return False
        private = getattr(host, 'private_sessions', None)
        if private is not None and (private.dirty() or any(
                owner.operation_busy for owner in private.controllers.values())):
            self.failed(host, 'Finish the document operation and save or discard edits before closing this window.')
            return False
        from rubicon.objc import ObjCClass, Block, objc_id
        self.close_error = Block(lambda error: self.failed(host, 'The system could not close this window.'), None, objc_id)
        ObjCClass('UIApplication').sharedApplication.requestSceneSessionDestruction(
            host.native_scene.session, options=None, errorHandler=self.close_error)
        return True

    def save_destination(self, host):
        if host.window_id == 'primary':
            return
        from commonUtils.persistence import atomic_write_json
        path = host.workspace.path.with_name('scene-state.json')
        if path.is_symlink():
            raise ValueError('Window state cannot be linked.')
        if path.exists():
            self.read_destination(host)
        atomic_write_json(path, {'schema': 1, 'destination': host.native_host.state.destination}, max_bytes=1024)

    def read_destination(self, host):
        path = Path(host.workspace_root) / 'scene-state.json'
        if not path.exists():
            return 'home'
        if path.is_symlink() or path.stat().st_size > 1024:
            raise ValueError('Window state was preserved; it cannot be restored.')
        value = json.loads(path.read_text())
        if (not isinstance(value, dict) or set(value) != {'schema', 'destination'} or value['schema'] != 1
                or value['destination'] not in ('home', 'notebooks', 'files', 'documents', 'chat', 'settings')):
            raise ValueError('Window state was preserved; it cannot be restored.')
        return 'documents' if value['destination'] == 'notebooks' else value['destination']

    def _workspace_activity(self, session, options):
        """Resolve activity identity without consuming a pending request."""
        identifier = sha256(str(session.persistentIdentifier).encode()).hexdigest()[:32]
        from ...documents.workspace import uuid
        requested_workspace = False
        workspace_activity = False
        activities = list(options.userActivities.allObjects()) if options.userActivities is not None else []
        if session.stateRestorationActivity is not None:
            activities.append(session.stateRestorationActivity)
        for activity in activities:
            if str(activity.activityType) == 'io.github.ispaure.logistics.workspace':
                workspace_activity = True
                info = activity.userInfo
                candidate = info['workspace'] if info is not None and 'workspace' in info else None
                if uuid(str(candidate)):
                    candidate = str(candidate)
                    if candidate in self.pending or (activity == session.stateRestorationActivity
                            and self.saved_workspace(candidate)):
                        identifier = candidate
                        requested_workspace = True
                        break
        return identifier, workspace_activity, requested_workspace

    def admit_workspace_scene(self, session, options):
        """Resolve a workspace connection before assigning any native ownership."""
        identifier, workspace_activity, requested_workspace = self._workspace_activity(session, options)
        if workspace_activity and not requested_workspace:
            return WorkspaceSceneAdmission('invalid-activity', identifier)

        pending = self.take_request(identifier)
        origin = pending[0] if pending else self.app
        primary_available = self.primary_disconnected or not hasattr(self.app, 'native_scene')
        primary_request = (not requested_workspace or (
            pending and pending[2] and self.creation_available(origin) and self.accepts_scene_events(origin)
        ))
        restoring = requested_workspace and not pending and session.stateRestorationActivity is not None
        if primary_available:
            if restoring and not self.scenes:
                # UIKit can reopen only the saved secondary scene. Show the
                # full app there and retain its saved workspace for the next new window.
                return WorkspaceSceneAdmission('reuse-primary', identifier, origin, identifier)
            if primary_request:
                return WorkspaceSceneAdmission('reuse-primary', identifier, origin)
        deferred = self.deferred_workspace
        if not requested_workspace and deferred is not None and self.saved_workspace(deferred):
            identifier, restoring = deferred, True
        if (not hasattr(self.app, 'workspace') or not self.owners.can_add()
                or (pending and pending[2]) or identifier in self.owners.hosts
                or not self.workspace_device
                or (not restoring and not self.creation_available(origin))
                or (pending and (not self.accepts_scene_events(origin)
                                 or (origin is self.app and self.primary_disconnected)))):
            return WorkspaceSceneAdmission('reject', identifier, origin)
        return WorkspaceSceneAdmission('create-secondary', identifier, origin)

    def recover_primary(self, host):
        """Reuse the sole remaining scene after the original window closes."""
        if (host is self.app or not self.primary_disconnected
                or tuple(self.scenes.values()) != (host,)
                or not self.accepts_scene_events(host) or not host.checkpoint()):
            return False
        self.deferred_workspace = host.window_id
        self.disconnect(host, restore_focus=False)
        return True

    def recover_foreground_workspace(self):
        if not self.primary_disconnected or len(self.scenes) != 1:
            return
        (host,) = self.scenes.values()
        scene = host.native_scene
        if int(scene.activationState) == 0:
            scene.delegate.sceneDidBecomeActive_(scene)

    def install_ios(self):
        from rubicon.objc import ObjCClass, ObjCProtocol, objc_method, objc_property
        from rubicon.objc.types import NSInteger
        from toga_iOS.app import PythonAppDelegate
        from toga_iOS.window import MainWindow
        from features.notebooks.ink.mobile.pencil.input_window import initialize_backend
        import toga
        from toga.types import Size
        manager = self
        from ...system.reader_cover_display import native_bridge
        reader_cover = native_bridge(self.app)

        class SceneBackend(MainWindow):
            def __init__(self, interface, title, position, size):
                initialize_backend(self, interface, title, position, size)
            def set_app(self, app):
                pass
            def get_size(self):
                bounds = self.native.bounds.size
                return Size(int(bounds.width), int(bounds.height))

        self.app.factory.LogisticsSceneWindow = SceneBackend

        class SceneWindow(toga.Window):
            _WINDOW_CLASS = 'LogisticsSceneWindow'

        self.window_class = SceneWindow
        # Classes are defined once per process. Their methods use the manager
        # retained by this application rather than the backend's global window.
        def attach_workspace(delegate, host, scene):
            if host is manager.app:
                manager.primary_disconnected = False
                set_window_available(host.main_window, True)
            delegate.host = host
            delegate.window = host.main_window._impl.native
            delegate.window.windowScene = scene
            manager.scenes[host.window_id] = host
            host.native_scene = scene
            delegate.window.makeKeyAndVisible()

        class LogisticsSceneDelegate(ObjCClass('UIResponder'),
                                     protocols=(ObjCProtocol('UIWindowSceneDelegate'),)):
            window = objc_property()

            @objc_method
            def windowScene_didUpdateEffectiveGeometry_(self, scene, previous_geometry) -> None:
                if reader_cover is not None and reader_cover.ownsSceneRole(scene.session.role):
                    reader_cover.sharedDisplay().refreshSceneGeometry(scene)
                elif is_external_scene(scene.session.role):
                    manager.external_comics.resize_ios(scene)

            @objc_method
            def windowScene_didUpdateCoordinateSpace_interfaceOrientation_traitCollection_(
                    self, scene, space, orientation: NSInteger, traits) -> None:
                if is_external_scene(scene.session.role):
                    manager.external_comics.resize_ios(scene)

            @objc_method
            def scene_willConnectToSession_options_(self, scene, session, options) -> None:
                if reader_cover is not None and reader_cover.ownsSceneRole(session.role):
                    self.window = reader_cover.sharedDisplay().connectScene(
                        scene, token=options.sceneAccessoryUserInfo)
                    return
                if not is_workspace_scene(session.role):
                    if is_external_scene(session.role):
                        self.window = manager.external_comics.connect_ios(scene)
                    return
                startup = getattr(manager.app, 'startup_task', None)
                restored_activity = session.stateRestorationActivity
                if (restored_activity is not None and str(restored_activity.activityType) == 'io.github.ispaure.logistics.workspace'
                        and startup is not None and not startup.done()):
                    if getattr(self, '_waiting_scene', None) == scene:
                        return
                    self._waiting_scene = scene
                    def ready(task):
                        if getattr(self, '_waiting_scene', None) != scene:
                            return
                        self._waiting_scene = None
                        if task.cancelled() or task.exception() is not None or not task.result():
                            return
                        self.scene_willConnectToSession_options_(scene, session, options)
                        if hasattr(self, 'host') and int(scene.activationState) == 0:
                            manager.scene_activity(self.host, True)
                    startup.add_done_callback(ready)
                    return
                admission = manager.admit_workspace_scene(session, options)
                identifier, origin = admission.identifier, admission.origin
                if admission.outcome in ('invalid-activity', 'reject'):
                    if admission.outcome == 'reject':
                        manager.failed(origin)
                    ObjCClass('UIApplication').sharedApplication.requestSceneSessionDestruction(
                        session, options=None, errorHandler=None)
                    return
                if admission.outcome == 'reuse-primary':
                    host = manager.app
                    if admission.deferred_workspace is not None:
                        manager.deferred_workspace = admission.deferred_workspace
                else:
                    try:
                        host = manager.make_host(identifier)
                    except Exception:
                        manager.failed(origin)
                        ObjCClass('UIApplication').sharedApplication.requestSceneSessionDestruction(
                            session, options=None, errorHandler=None)
                        return
                    if manager.deferred_workspace == identifier:
                        manager.deferred_workspace = None
                attach_workspace(self, host, scene)
                for context in options.URLContexts.allObjects() if options.URLContexts is not None else ():
                    ObjCClass('LogisticsIncomingFiles').receiveURL(context.URL)

            @objc_method
            def scene_openURLContexts_(self, scene, contexts) -> None:
                if not is_workspace_scene(scene.session.role):
                    return
                for context in contexts.allObjects():
                    ObjCClass('LogisticsIncomingFiles').receiveURL(context.URL)

            @objc_method
            def stateRestorationActivityForScene_(self, scene):
                if not hasattr(self, 'host'):
                    return None
                workspace = manager.deferred_workspace if self.host is manager.app else self.host.window_id
                if workspace is None:
                    return None
                activity = ObjCClass('NSUserActivity').alloc().initWithActivityType('io.github.ispaure.logistics.workspace')
                activity.userInfo = {'workspace': workspace}
                return activity

            @objc_method
            def sceneDidBecomeActive_(self, scene) -> None:
                if hasattr(self, 'host') and getattr(self.host, 'native_scene', scene) == scene:
                    if manager.recover_primary(self.host):
                        self.window.setHidden(True)
                        self.window.windowScene = None
                        attach_workspace(self, manager.app, scene)
                    manager.scene_activity(self.host, True)

            @objc_method
            def sceneWillResignActive_(self, scene) -> None:
                if hasattr(self, 'host') and getattr(self.host, 'native_scene', scene) == scene:
                    manager.scene_activity(self.host, False)

            @objc_method
            def sceneDidEnterBackground_(self, scene) -> None:
                if (hasattr(self, 'host') and getattr(self.host, 'native_scene', scene) == scene
                        and manager.accepts_scene_events(self.host)):
                    privacy = getattr(self.host, 'screen_privacy', None)
                    if privacy is not None:
                        if manager.sibling_foreground(self.host):
                            self.host.scene_active = False
                            privacy.shield_scene()
                        else:
                            privacy.conceal()
                    self.host.checkpoint()

            @objc_method
            def sceneDidDisconnect_(self, scene) -> None:
                if getattr(self, '_waiting_scene', None) == scene:
                    self._waiting_scene = None
                    return
                if hasattr(self, 'host'):
                    if self.host.native_scene == scene:
                        manager.disconnect(self.host)
                elif reader_cover is not None and reader_cover.ownsSceneRole(scene.session.role):
                    reader_cover.sharedDisplay().disconnectScene(scene)
                elif is_external_scene(scene.session.role):
                    manager.external_comics.disconnect_ios(scene)

        self.external_scene_delegate = LogisticsSceneDelegate

        class LogisticsSceneAppDelegate(PythonAppDelegate):
            @objc_method
            def application_didDiscardSceneSessions_(self, application, sessions) -> None:
                discarded = {str(session.persistentIdentifier) for session in sessions.allObjects()}
                for host in list(manager.scenes.values()):
                    if str(host.native_scene.session.persistentIdentifier) in discarded:
                        manager.disconnect(host)

            @objc_method
            def application_configurationForConnectingSceneSession_options_(self, application, session, options):
                if manager.application is None:
                    manager.activate()
                manager.reconcile_scenes()
                if reader_cover is not None and reader_cover.ownsSceneRole(session.role):
                    name = 'Logistics reader cover'
                elif is_workspace_scene(session.role) or is_external_scene(session.role):
                    name = 'Logistics workspace' if is_workspace_scene(session.role) else 'Logistics comic display'
                else:
                    return session.configuration
                configuration = ObjCClass('UISceneConfiguration').alloc().initWithName(
                    name, sessionRole=session.role)
                configuration.delegateClass = LogisticsSceneDelegate
                return configuration

        self.delegate_class = LogisticsSceneAppDelegate

    def saved_workspace(self, identifier):
        root = getattr(self.app, 'private_root', None)
        if root is None:
            return False
        windows = Path(root) / 'Windows'
        folder = windows / identifier
        state = folder / 'scene-state.json'
        return not windows.is_symlink() and not folder.is_symlink() and not state.is_symlink() and state.is_file()

    def make_host(self, identifier):
        from ...app.application import LogisticsMobile
        host = object.__new__(workspace_class())
        # Startup binds a shared settings and history store. Routes, native
        # containers, drafts and credential state belong to this host.
        for field in ('factory', '_impl', '_paths', '_app_name', 'metadata', '_formal_name',
                      '_app_id', '_author', '_version', '_home_page', '_description', '_windows', '_commands'):
            setattr(host, field, getattr(self.app, field))
        host._main_window = None
        # Mixed-in workflows resolve their presenter via self.app. Toga's
        # process-wide App.app still owns the native application and windows.
        host.app = host
        host.storage_root = self.app.private_root
        host.window_id = identifier
        host.workspace_root = Path(host.storage_root) / 'Windows' / identifier
        host.window_class = self.window_class
        host.scene_manager = self
        try:
            destination = self.read_destination(host)
        except (OSError, ValueError):
            destination = 'home'
        try:
            LogisticsMobile.startup(host)
        except BaseException:
            # startup retires the partial host's resources. The scene manager
            # owns its registration and exclusive writers, including failures
            # after bind_workspace but before returning a usable window.
            if self.owners.hosts.get(identifier) is host:
                self.owners.detach(identifier)
            window = host._main_window
            if window is not None and window in self.app.windows:
                try:
                    window.close()
                except Exception:
                    import logging
                    logging.getLogger(__name__).error('Failed to close unfinished workspace window')
                    if window in self.app.windows:
                        self.app.windows.remove(window)
            raise
        try:
            host.native_host.activate(destination)
            host.body = host.routes.body()
            host.save_workspace()
        except (OSError, ValueError):
            host.recovery_notice.text = 'Window state was preserved; it cannot be restored.'
        return host

    def disconnect(self, host, *, restore_focus=True):
        if host is self.app:
            if not host.active_host or self.primary_disconnected:
                return
            from commonUtils.ui.native.documents import cancel_document_picker
            set_window_available(host.main_window, False)
            from ...documents.pickers.system_pickers import cancel_media_picker
            cancel_document_picker(host.main_window)
            cancel_media_picker(host.main_window)
            host.checkpoint()
            self.primary_disconnected = True
            self.primary_disconnects += 1
            self.scenes = {key: value for key, value in self.scenes.items() if value is not host}
            if len(self.scenes) == 1:
                self.app.loop.call_soon(self.recover_foreground_workspace)
            return
        from ...app.lifecycle import lifecycle
        owner = lifecycle(host)
        if owner.secondary_retiring or (not host.active_host and not owner.secondary_retired):
            return
        detached = False
        try:
            owner.retire_secondary_scene()
        finally:
            # A duplicate native notification may retry failed cleanup after a
            # new host has claimed the same workspace. Release only this host.
            if self.owners.hosts.get(host.window_id) is host:
                self.owners.detach(host.window_id)
                detached = True
            owner.release_startup_claim()
            self.scenes = {key: value for key, value in self.scenes.items() if value is not host}
            if host.main_window in self.app.windows:
                self.app.windows.remove(host.main_window)
        if restore_focus and detached and self.primary_disconnected and len(self.scenes) == 1:
            self.app.loop.call_soon(self.recover_foreground_workspace)
        if (restore_focus and detached and len(self.owners.hosts) == 1 and hasattr(self.app, 'native_scene')
                and (not self.primary_disconnected or self.creation_available(self.app))):
            from rubicon.objc import ObjCClass
            ObjCClass('UIApplication').sharedApplication.requestSceneSessionActivation(
                None if self.primary_disconnected else self.app.native_scene.session,
                userActivity=None, options=None, errorHandler=None)


def install_scenes(app):
    app.scene_manager = SceneManager(app)


def workspace_class():
    from ...app.application import LogisticsMobile
    from ...workspaces.scene_browser import OrdinarySceneBrowser
    class OrdinaryWindowWorkspace(LogisticsMobile):
        def ordinary_scene_browser(self):
            if not hasattr(self, '_scene_browser'):
                self._scene_browser = OrdinarySceneBrowser(self)
            return self._scene_browser

        def show_cloud(self, widget=None, **kwargs):
            if kwargs.get('present', True):
                self.show_window_boundary()
            return False
        def show_cloud_connections(self, widget=None, **kwargs):
            self.show_window_boundary()
        def show_smb_connection(self, widget=None, **kwargs):
            self.show_window_boundary()
        def show_smb_connections(self, widget=None, **kwargs):
            self.show_window_boundary()
        def show_chat(self, widget=None, **kwargs):
            self.show_window_boundary()
        def show_transfers(self, widget=None, **kwargs):
            self.show_window_boundary()
        async def show_local_location(self, widget=None, **kwargs):
            return await self.show_files(local_root=True)
        async def show_files(self, widget=None, *, location=None, **kwargs):
            browser = self.ordinary_scene_browser()
            from ...files.local_sources import device_files_label, destination_location_labels
            browser.roots = destination_location_labels(self, self.ordinary_file_roots(include_collections=False))
            browser.roots.setdefault('Local', None)
            label, path = location or ('Shared files', '')
            aliases = {'Shared files': device_files_label(self) if device_files_label(self) in browser.roots
                       else 'Shared Files', 'Local files': 'Local'}
            return await browser.browse((aliases.get(label, label), path))
        def existing_crypt_locations(self, **kwargs):
            return {}
        def linked_crypt_locations(self, **kwargs):
            return {}
        def show_window_boundary(self):
            import toga
            from toga.style import Pack
            self.show_view(toga.Label('Use the original window for connections, transfers and chat.',
                                      style=Pack(margin=16)), title='Original window')
    return OrdinaryWindowWorkspace
