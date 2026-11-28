"""Tracked UIKit scene extension; ordinary workspaces own each native window."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from hashlib import sha256
from pathlib import Path
import json

from services.mobile_prompts import set_window_available

from .window_owners import WindowOwners


def is_workspace_scene(role):
    return str(role) == 'UIWindowSceneSessionRoleApplication'


class SceneManager:
    def __init__(self, app, *, prepare_only=False):
        self.app = app
        self.owners = WindowOwners()
        from .external_display import ExternalComicDisplay
        self.external_comics = ExternalComicDisplay(self)
        if not prepare_only:
            self.owners.attach('primary', app)
            self.bind_workspace('primary', app)
        self.scenes = {}
        self.primary_disconnected = False
        self.primary_disconnects = 0
        self.supported = False
        self.error = ''
        self.delegate = self.old_delegate = None
        if type(app._impl).__module__.startswith('toga_iOS.'):
            self.install_ios()

    def activate(self):
        if type(self.app._impl).__module__.startswith('toga_iOS.'):
            from rubicon.objc import ObjCClass
            application = ObjCClass('UIApplication').sharedApplication
            self.delegate = application.delegate
            self.supported = (ObjCClass('UIDevice').currentDevice.userInterfaceIdiom == 1
                              and bool(application.supportsMultipleScenes))

    @staticmethod
    def accepts_scene_events(host):
        owner = host.__dict__.get('_host_lifecycle')
        return getattr(host, 'active_host', True) and not getattr(owner, 'secondary_retired', False)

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
            privacy.interrupt()
            host.checkpoint()

    def bind_workspace(self, key, host):
        host.window_id = key
        host.scene_manager = self
        host.workspace.window_owners = self.owners
        host.workspace.window_id = key
        for session in host.workspace.sessions.values():
            # Restored manifests carry no live views. The first window to restore
            # a resource retains its writer; another keeps an unavailable entry.
            try:
                if not session.shared_read:
                    self.owners.claim(key, session.identity, private=session.private_access)
            except ValueError:
                pass

    def new_window(self, widget=None, *, workspace_id=None, **kwargs):
        if getattr(self.app, '_reset_scheduled', False):
            return False
        self.reconcile_scenes()
        if not self.supported or (not self.primary_disconnected and not self.owners.can_add()):
            self.error = 'Close protected items or another window before opening a new window.'
            self.app.settings_status.text = self.error
            return False
        from rubicon.objc import ObjCClass, Block, objc_id
        existing = self.owners.hosts.get(workspace_id)
        if existing is not None:
            ObjCClass('UIApplication').sharedApplication.requestSceneSessionActivation(
                existing.native_scene.session, userActivity=None, options=None, errorHandler=None)
            return True
        activity = None
        if workspace_id is not None:
            from .workspace import uuid
            if not uuid(workspace_id):
                raise ValueError('Invalid window identity.')
            activity = ObjCClass('NSUserActivity').alloc().initWithActivityType('io.github.ispaure.logistics.workspace')
            activity.userInfo = {'workspace': workspace_id}
        self.request_error = Block(lambda error: self.failed(error), None, objc_id)
        ObjCClass('UIApplication').sharedApplication.requestSceneSessionActivation(
            None, userActivity=activity, options=None, errorHandler=self.request_error)
        return True

    def reconcile_scenes(self):
        if not self.supported:
            return
        from rubicon.objc import ObjCClass
        opened = {str(session.persistentIdentifier) for session in ObjCClass('UIApplication').sharedApplication.openSessions.allObjects()}
        for host in list(self.scenes.values()):
            if str(host.native_scene.session.persistentIdentifier) not in opened:
                self.disconnect(host)

    def failed(self, error):
        self.error = 'The system could not open another window.'
        self.app.settings_status.text = self.error

    def close_window(self, host):
        if host is self.app or not host.checkpoint():
            return False
        from rubicon.objc import ObjCClass, Block, objc_id
        self.close_error = Block(lambda error: self.failed(error), None, objc_id)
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

    def install_ios(self):
        from rubicon.objc import ObjCClass, ObjCProtocol, objc_method, objc_property
        from rubicon.objc.types import NSInteger
        from toga_iOS.app import PythonAppDelegate
        from toga_iOS.window import MainWindow
        from .ios_notebook_window import initialize_backend
        import toga
        from toga.types import Size
        manager = self
        from .reader_cover_display import native_bridge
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
        class LogisticsSceneDelegate(ObjCClass('UIResponder'),
                                     protocols=(ObjCProtocol('UIWindowSceneDelegate'),)):
            window = objc_property()

            @objc_method
            def windowScene_didUpdateEffectiveGeometry_(self, scene, previous_geometry) -> None:
                if reader_cover is not None and reader_cover.ownsSceneRole(scene.session.role):
                    reader_cover.sharedDisplay().refreshSceneGeometry(scene)
                elif not is_workspace_scene(scene.session.role):
                    manager.external_comics.resize_ios(scene)

            @objc_method
            def windowScene_didUpdateCoordinateSpace_interfaceOrientation_traitCollection_(
                    self, scene, space, orientation: NSInteger, traits) -> None:
                if not is_workspace_scene(scene.session.role):
                    manager.external_comics.resize_ios(scene)

            @objc_method
            def scene_willConnectToSession_options_(self, scene, session, options) -> None:
                if reader_cover is not None and reader_cover.ownsSceneRole(session.role):
                    self.window = reader_cover.sharedDisplay().connectScene(
                        scene, token=options.sceneAccessoryUserInfo)
                    return
                if not is_workspace_scene(session.role):
                    self.window = manager.external_comics.connect_ios(scene)
                    return
                identifier = sha256(str(session.persistentIdentifier).encode()).hexdigest()[:32]
                from .workspace import uuid
                requested_workspace = False
                activities = list(options.userActivities.allObjects()) if options.userActivities is not None else []
                if session.stateRestorationActivity is not None:
                    activities.append(session.stateRestorationActivity)
                for activity in activities:
                    if str(activity.activityType) == 'io.github.ispaure.logistics.workspace':
                        candidate = activity.userInfo['workspace'] if activity.userInfo is not None else None
                        if uuid(str(candidate)):
                            identifier = str(candidate)
                            requested_workspace = True
                            break
                if not requested_workspace and (manager.primary_disconnected or not hasattr(manager.app, 'native_scene')):
                    host = manager.app
                    manager.primary_disconnected = False
                    set_window_available(host.main_window, True)
                else:
                    if not manager.owners.can_add():
                        manager.failed(None)
                        return
                    host = manager.make_host(identifier)
                self.host = host
                self.window = host.main_window._impl.native
                self.window.windowScene = scene
                manager.scenes[identifier] = host
                host.native_scene = scene
                self.window.makeKeyAndVisible()
                for context in options.URLContexts.allObjects() if options.URLContexts is not None else ():
                    ObjCClass('LogisticsIncomingFiles').receiveURL(context.URL)

            @objc_method
            def scene_openURLContexts_(self, scene, contexts) -> None:
                for context in contexts.allObjects():
                    ObjCClass('LogisticsIncomingFiles').receiveURL(context.URL)

            @objc_method
            def stateRestorationActivityForScene_(self, scene):
                if not hasattr(self, 'host') or self.host is manager.app:
                    return None
                activity = ObjCClass('NSUserActivity').alloc().initWithActivityType('io.github.ispaure.logistics.workspace')
                activity.userInfo = {'workspace': self.host.window_id}
                return activity

            @objc_method
            def sceneDidBecomeActive_(self, scene) -> None:
                if hasattr(self, 'host'):
                    manager.scene_activity(self.host, True)

            @objc_method
            def sceneWillResignActive_(self, scene) -> None:
                if hasattr(self, 'host'):
                    manager.scene_activity(self.host, False)

            @objc_method
            def sceneDidEnterBackground_(self, scene) -> None:
                if hasattr(self, 'host') and manager.accepts_scene_events(self.host):
                    privacy = getattr(self.host, 'screen_privacy', None)
                    if privacy is not None:
                        privacy.conceal()
                    self.host.checkpoint()

            @objc_method
            def sceneDidDisconnect_(self, scene) -> None:
                if hasattr(self, 'host'):
                    manager.disconnect(self.host)
                elif reader_cover is not None and reader_cover.ownsSceneRole(scene.session.role):
                    reader_cover.sharedDisplay().disconnectScene(scene)
                else:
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
                manager.reconcile_scenes()
                if reader_cover is not None and reader_cover.ownsSceneRole(session.role):
                    name = 'Logistics reader cover'
                else:
                    name = 'Logistics workspace' if is_workspace_scene(session.role) else 'Logistics comic display'
                configuration = ObjCClass('UISceneConfiguration').alloc().initWithName(
                    name, sessionRole=session.role)
                configuration.delegateClass = LogisticsSceneDelegate
                return configuration

        self.delegate_class = LogisticsSceneAppDelegate

    def make_host(self, identifier):
        from .app import LogisticsMobile
        host = object.__new__(workspace_class())
        # Only application infrastructure is shared. Feature state, callbacks,
        # routes, native containers, preferences and drafts belong to this host.
        for field in ('factory', '_impl', '_paths', '_app_name', 'metadata', '_formal_name',
                      '_app_id', '_author', '_version', '_home_page', '_description', '_windows', '_commands'):
            setattr(host, field, getattr(self.app, field))
        host._main_window = None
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

    def disconnect(self, host):
        if host is self.app:
            if not host.active_host or self.primary_disconnected:
                return
            from commonUtils.ui.native.documents import cancel_document_picker
            set_window_available(host.main_window, False)
            cancel_document_picker(host.main_window)
            host.checkpoint()
            self.primary_disconnected = True
            self.primary_disconnects += 1
            self.scenes = {key: value for key, value in self.scenes.items() if value is not host}
            return
        from .application_lifecycle import lifecycle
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
        if detached and len(self.owners.hosts) == 1 and hasattr(self.app, 'native_scene'):
            from rubicon.objc import ObjCClass
            ObjCClass('UIApplication').sharedApplication.requestSceneSessionActivation(
                None if self.primary_disconnected else self.app.native_scene.session,
                userActivity=None, options=None, errorHandler=None)


def install_scenes(app):
    app.scene_manager = SceneManager(app)


def workspace_class():
    from .app import LogisticsMobile
    class OrdinaryWindowWorkspace(LogisticsMobile):
        def show_cloud(self, widget=None, **kwargs):
            self.show_window_boundary()
            return False
        def show_cloud_connections(self, widget=None, **kwargs):
            self.show_window_boundary()
        def show_smb_connection(self, widget=None, **kwargs):
            self.show_window_boundary()
        def show_chat(self, widget=None, **kwargs):
            self.show_window_boundary()
        def show_transfers(self, widget=None, **kwargs):
            self.show_window_boundary()
        async def show_local_location(self, widget=None, **kwargs):
            # The primary host owns local mutations and connection workers.
            self.show_window_boundary()
            return False
        def show_window_boundary(self):
            import toga
            from toga.style import Pack
            self.show_view(toga.Label('Use the original window for files, connections and chat.',
                                      style=Pack(margin=16)), title='Original window')
    return OrdinaryWindowWorkspace
