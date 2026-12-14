"""What the rclone feature declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path

from feature_registry.contributions import (
    Feature,
    FolderFeatureContribution,
    SettingsContribution,
    RemoteFolderSource,
    RemoteFolderSourceContribution,
    UIAction,
    WorkflowContribution,
)
from features.rclone.transfers import actions
from features.rclone.credentials import packages as credentials
from features.rclone.config import rclone_conf
from services.folders.managed_folders import FolderEntry


def _get_config_path(entry: FolderEntry) -> Path | None:
    """Return the selected rclone config carried by this folder entry."""

    if entry.remote_source != 'rclone':
        return None

    if entry.remote_context is None:
        return None

    return Path(entry.remote_context)


def _is_available(entry: FolderEntry) -> bool:
    """Return whether rclone has sync actions for this logical folder."""

    from .smb.desktop_servers import is_server_context
    path = _get_config_path(entry)
    return entry.has_remote and path is not None and not is_server_context(path)


def _get_actions(entry: FolderEntry) -> list[UIAction]:
    """Return rclone sync actions available for a logical folder entry."""

    config_path = _get_config_path(entry)

    if config_path is None:
        return []

    ui_actions = []

    if entry.local is not None and entry.remote_name is not None:
        ui_actions.append(
            UIAction(
                name='Push...',
                description=(
                    'Configure and push local data to the matching rclone remote.'
                ),
                workflow_id='rclone_push',
                workflow_data=entry
            )
        )

    if entry.remote_name is not None:
        from .credentials import application_session as session
        from features.rclone.localcrypt.backend import LocalCryptFolder
        values = session.credentials(config_path)
        is_crypt = bool(config_path.suffix == '.session' and values
                        and values.get(entry.remote_name, {}).get('type') == 'crypt')
        encrypted = isinstance(entry.local, LocalCryptFolder)
        if encrypted:
            item = entry.local.connection
            ui_actions.append(UIAction(name='Pull',
                callback=lambda: actions.pull_encrypted_copy(entry.remote_name, config_path, item=item, review=True),
                description='Cloud → encrypted copy: update this encrypted copy. Review changes before downloading.'))
        elif is_crypt and entry.local is None:
            from features.rclone.transfers.desktop.pull_dialog import pull_new_copy
            ui_actions.append(UIAction(name='Pull',
                callback=lambda: pull_new_copy(entry.remote_name, config_path),
                description='Cloud → this device: choose an encrypted copy or readable local files, then review.'))
        else:
            association = getattr(entry.remote_context, 'item', None)
            ui_actions.append(UIAction(name='Pull',
                callback=lambda: actions.pull_remote(entry.remote_name, config_path, review=True, **({'package': association.package} if association else {})),
                description='Cloud → Local: download readable files that remain accessible after locking. Review changes first.'))
    return ui_actions


class CopyContext:
    def __init__(self, item):
        self.item = item
    def __fspath__(self):
        return str(self.item.context)
    def __str__(self):
        return str(self.item.data)
    def __eq__(self, other):
        return isinstance(other, CopyContext) and self.item == other.item


def _matching_local_folders(config_path, *, local_folders=None, copies=None, local_links=None):
    """Prefer ordinary Local on the account row; otherwise attach its crypt copy.

    Separate LocalCrypt sources remain selectable when both copies exist.
    Match package identity as well as remote names; session paths alone can collide.
    """
    from services.folders.entries import get_local_folders
    from features.rclone.localcrypt.mapping import connections
    from features.rclone.localcrypt.backend import LocalCryptFolder
    from .credentials import application_session as session
    folders = list(get_local_folders() if local_folders is None else local_folders)
    names = {folder.name for folder in folders}
    package = session.package_path(config_path)
    from features.rclone.localcrypt.connections import connections as local_connections
    linked = {item.data: item for item in (local_connections() if local_links is None else local_links)}
    folders = [folder for folder in folders if getattr(folder, 'path', None) not in linked
               or linked[folder.path].package == package]
    names = {folder.name for folder in folders}
    for item in connections() if copies is None else copies:
        if item.context == config_path and item.package == package and item.remote not in names:
            folders.append(LocalCryptFolder(item))
            names.add(item.remote)
    return folders


def _get_remote_sources() -> list[RemoteFolderSource]:
    """Return one Folders source for every loaded credential config."""

    from services.folders.entries import get_local_folders
    from features.rclone.localcrypt.mapping import connections
    from features.rclone.localcrypt.backend import LocalCryptFolder
    sources = []
    represented_copies = set()
    configs = credentials.get_loaded_credential_config_paths()
    from .credentials import application_session as session
    copies = connections()
    from features.rclone.localcrypt.connections import connections as local_connections
    links = local_connections()
    ordinary = get_local_folders() if configs else []
    for config_path in configs:
        folders = _matching_local_folders(config_path, local_folders=ordinary, copies=copies, local_links=links)
        represented_copies.update(folder.connection for folder in folders if isinstance(folder, LocalCryptFolder))
        sources.append(RemoteFolderSource(
            name=config_path.stem + ((' (session)' if session.names(config_path) is not None else ' (locked)')
                                     if config_path.suffix == '.session' else ''),
            get_remote_names=lambda config_path=config_path: rclone_conf.get_rclone_remote_names(config_path),
            context=config_path,
            get_local_folders=lambda folders=folders: folders,
            get_encrypted_remote_names=lambda path=config_path: rclone_conf.get_crypt_remote_names(path)))
    from .smb.desktop_servers import records
    for server in records():
        sources.append(RemoteFolderSource(
            name=server.name,
            context=server.context,
            get_remote_names=lambda name=server.name: [name],
            get_local_folders=list))
    from services.folders.managed_folders import LocalFolder
    from .credentials import application_session as session
    for item in links:
        if any(session.package_path(path) == item.package for path in configs):
            continue
        sources.append(RemoteFolderSource(
            name=f'{item.package.stem} — Local',
            get_remote_names=lambda item=item: [item.remote], context=CopyContext(item),
            get_local_folders=lambda item=item: [LocalFolder(item.data)]))
    for item in copies:
        if item in represented_copies:
            continue
        sources.append(RemoteFolderSource(
            name=f'{item.package.stem} — Encrypted Copy',
            get_remote_names=lambda item=item: [item.remote], context=CopyContext(item),
            get_local_folders=lambda item=item: [LocalCryptFolder(item)]))
    return sources


def _open_browse_workflow(data=None, parent=None):
    from .remote.desktop.browser import open_remote
    association = getattr(data.remote_context, 'item', None)
    return open_remote(_get_config_path(data), data.remote_name, parent,
                       package=association.package if association else None)


def _open_push_workflow(data=None, parent=None):
    from features.rclone.transfers.desktop.push_dialog import RclonePushDialog
    from features.rclone.localcrypt.desktop.views import ensure_session
    package = getattr(data.remote_context, "item", None)
    if not ensure_session(Path(data.remote_context), package=package.package if package else None, parent=parent):
        return False
    dialog = RclonePushDialog(data, parent=parent)
    return dialog.exec()


def create_push_settings(parent=None):
    from features.rclone.transfers.desktop.push_settings import PushSettings
    return PushSettings(parent)


def create_software_settings(parent):
    from commonUtils.ui import pyside as qt
    note = qt.QLabel('When changing a version, update its URLs and SHA-256 hashes together.', parent)
    note.setWordWrap(True)
    return note


def initialize() -> None:
    """Initialize the rclone feature."""
    from .config import initialization as api
    api.initialize()


def declare() -> Feature:
    """Declare what rclone contributes to the app."""

    return Feature(
        id='rclone', label='rclone', initialize=initialize,
        remote_folder_sources=[
            RemoteFolderSourceContribution(
                name='rclone',
                get_sources=_get_remote_sources,
                order=10
            )
        ],
        folder_features=[
            FolderFeatureContribution(
                name='rclone',
                is_available=_is_available,
                get_actions=_get_actions,
                order=10,
                actions_horizontal=True,
                supports_private_folders=True
            )
        ],
        workflows=[
            WorkflowContribution(workflow_id='rclone_browse', handler=_open_browse_workflow),
            WorkflowContribution(
                workflow_id='rclone_push',
                handler=_open_push_workflow
            )
        ],
        settings=[
            # Credential packages live under Settings › Accounts & connections › Cloud credentials.
            SettingsContribution('Push exclusions', 'push_exclusions', create_push_settings, order=15, scope='personal'),
            SettingsContribution(
                'Software downloads', 'software_downloads', create_software_settings,
                config_files=(Path(__file__).with_name('config') / 'config.ini',), order=20)
        ]
    )
