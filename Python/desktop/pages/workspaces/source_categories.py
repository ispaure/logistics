"""Desktop source categories without losing provider-owned action contexts."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass
from pathlib import Path

from services.folders.catalog import FolderCopy, project_catalog, source_category as catalog_category
from services.folders.entries import get_folder_entries
from .sources import RemoteSourceSnapshot


SOURCE_NAMES = ('Local', 'Cloud', 'Home Server')


@dataclass(frozen=True)
class SourceSelection:
    category: str
    sources: tuple[RemoteSourceSnapshot, ...] = ()

    @property
    def remote(self):
        return self.category != 'Local'


@dataclass(frozen=True)
class EmptyView:
    message: str
    cloud_setup: bool = False
    offer_local: bool = False


def empty_view(selection, local_category, *, can_add_server, filtered, message=None):
    if message:
        return EmptyView(message)
    if selection.category == 'Home Server':
        return EmptyView('Choose Add server to connect to a Mac, PC, or NAS over SMB.' if can_add_server
                         else 'Enable rclone in Settings to add an SMB server.')
    if selection.category == 'Cloud':
        if any(source.remote_names for source in selection.sources):
            return EmptyView('No folders match this view. Choose another credential or enable Show Legacy in Settings.',
                             cloud_setup=True)
        return EmptyView('Import a credential ZIP to add an account.\nRemembered accounts ask for a password.',
                         cloud_setup=True)
    if filtered:
        return EmptyView('No copies match this view. Try another credential or check Show Legacy in Settings.',
                         offer_local=True)
    if local_category == 'Others':
        return EmptyView('No other workspace folders were found on this computer.')
    return EmptyView('No local copies were found for this source.', offer_local=True)


def source_category(source):
    """Use mobile's explicit network-share package convention, not protocol guesses."""
    context = source.source.context
    item = getattr(context, 'item', None)
    package = item.package if item else context
    return catalog_category(source.feature_name, package)


def remote_entries(source, local_folders):
    if source.feature_name == 'rclone':
        from features.rclone.smb.desktop_servers import is_server_context
        from services.folders.managed_folders import FolderEntry
        context = source.source.context
        if isinstance(context, Path) and is_server_context(context):
            return [FolderEntry(name, remote_name=name, remote_source='rclone', remote_context=context)
                    for name in source.remote_names]
    return get_folder_entries(source.remote_names, remote_source=source.feature_name,
        remote_context=source.source.context, include_local_only=False,
        local_folders=source.local_folders if source.local_folders is not None else local_folders)


def local_entries(sources):
    """Merge by physical copy, preferring entries carrying loaded sync context."""
    copies = []
    for source in sorted(sources.remote_sources, key=lambda source: hasattr(source.source.context, 'item')):
        for entry in remote_entries(source, sources.local_folders):
            if entry.local is not None:
                copies.append(FolderCopy(entry.local.path, entry.name, payload=entry))
    folders = [*sources.local_folders,
               *(folder for source in sources.local_sources for folder in source.folders),
               *(folder for source in sources.remote_sources for folder in source.local_folders or ())]
    copies.extend(FolderCopy(entry.local.path, entry.name, payload=entry)
                  for entry in get_folder_entries(local_folders=folders))
    return [group.copies[0].payload for group in project_catalog(copies, grouping='physical')]


class LocalCategories:
    """Index physical paths once for each discovery, retaining provider precedence."""

    def __init__(self, sources):
        self.dropbox = {folder.path for source in sources.local_sources if source.feature_name == 'dropbox'
                        for folder in source.folders}
        self.rclone = {folder.path for folder in sources.local_folders}
        self.rclone.update(folder.path for source in sources.local_sources if source.feature_name == 'rclone'
                           for folder in source.folders)
        self.rclone.update(folder.path for source in sources.remote_sources if source.feature_name == 'rclone'
                           for folder in source.local_folders or ())

    def category(self, entry):
        if entry.local.path in self.dropbox:
            return 'Dropbox'
        if entry.remote_source == 'rclone' or entry.local.path in self.rclone:
            return 'Rclone'
        return 'Others'


def workspace_remote_sources(sources):
    """Cloud destinations come from live credential sources, never local copies."""
    result = []
    for source in sources.remote_sources:
        if source.feature_name == 'rclone':
            context = source.source.context
            if context is None or hasattr(context, 'item'):
                continue
        result.append(source)
    return result
