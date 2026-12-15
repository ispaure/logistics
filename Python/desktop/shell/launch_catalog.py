"""Logistics-owned document launch catalog, shared by all chooser surfaces."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass

from feature_registry.application import registry
from feature_registry.contributions import DocumentLauncherContribution


def _open_markdown(parent):
    from features.rclone.localcrypt.storage_locations import install_local_storage_policy
    install_local_storage_policy()
    from ui_toolkit.qt.documents.opening.editors import install_editor_dialogs
    install_editor_dialogs()
    from ui_toolkit.qt.documents.markdown.window import open_markdown
    from ui_toolkit.qt.documents.opening.editors import choose_editor_resource, open_editor_choice
    choice = choose_editor_resource(parent, 'open', markdown=True)
    if choice is None:
        return None
    if getattr(choice.provider, 'private', False):
        return open_editor_choice(choice, parent, markdown=True)
    path = choice.provider.root / choice.path
    choice.close()
    return open_markdown(path, allow_edit=True)


def _new_markdown(parent):
    from features.rclone.localcrypt.storage_locations import install_local_storage_policy
    install_local_storage_policy()
    from ui_toolkit.qt.documents.opening.editors import install_editor_dialogs
    install_editor_dialogs()
    from ui_toolkit.qt.documents.markdown.window import open_markdown
    return open_markdown(None, allow_edit=True)


def document_launchers(registry_provider=registry):
    """Core Markdown plus enabled feature registrations, in declared order."""
    entries = [DocumentLauncherContribution('markdown', 'Markdown Editor', _open_markdown,
               'markdown', 20, _new_markdown, 'Write and preview formatted notes.')]
    entries.extend(entry.contribution for entry in registry_provider.get_document_launchers())
    return {entry.editor_id: entry for entry in sorted(entries, key=lambda entry: entry.order)}


@dataclass(frozen=True)
class Destination:
    key: str
    title: str
    detail: str
    icon: str
    page: object = None
    rail_key: str = ''

    @property
    def card(self):
        return self.key, self.title, self.detail, self.icon


@dataclass(frozen=True)
class RailEntry:
    key: str
    title: str
    page: object
    icon: str = ''
    group: str = ''
    order: int = 0


def feature_rail_entry(page, title, icon, key):
    # Optional pages may still declare rail placement through Qt properties.
    property_value = getattr(page, 'property', lambda name: None)
    position = property_value('navigation_position')
    if position == 'notes_library':
        group, order = 'library', 0
    elif position == 'workspace':
        group = 'sync' if icon == 'actions' else 'workspace'
        order = property_value('navigation_order') or 100
    else:
        group = 'feature'
        order = {'smart_home': 30, 'aviation': 40, 'links': 50}.get(icon, 60)
    return RailEntry(key, title, page, icon, group, order)


def rail_entries(tabs, core, catalog, *, documents, actions):
    """Project the mounted tabs, including legacy and menu-only destinations."""
    by_page = catalog.rail if catalog is not None else {}
    legacy_core = {}
    for order, title, page in core:
        if id(page) in by_page:
            continue
        key = {0: 'browser', 5: 'hub'}.get(order)
        if key is None:
            key = {'Debug': 'debug', 'Settings': 'settings'}.get(title)
        if key is not None:
            legacy_core[id(page)] = key
    for index in range(tabs.count()):
        page = tabs.widget(index)
        if page is documents or page is actions:
            continue
        title = tabs.tabText(index)
        known = by_page.get(id(page))
        if known is not None:
            yield known
            continue
        key = legacy_core.get(id(page)) or ('rename' if catalog is None and title == 'Bulk Rename' else '')
        icon = page.property('navigation_icon')
        if key or not icon:
            yield RailEntry(key, title, page)
        else:
            key = page.property('navigation_key') or f'feature:{id(page)}'
            yield feature_rail_entry(page, title, icon, key)


@dataclass(frozen=True)
class LaunchSnapshot:
    destinations: tuple
    documents: dict
    rail: dict

    @property
    def targets(self):
        return {entry.key: entry.page for entry in self.destinations if entry.page is not None}


def launch_key(feature, page_id):
    # Retain established persisted/consumer command IDs.
    return {'git.workspace': 'git', 'ide.workspace': 'ide'}.get(page_id, 'feature:' + feature + ':' + page_id)


def launch_document(launchers, key, parent, *, new=False):
    launcher = launchers.get(key)
    if launcher is None:
        return None
    callback = launcher.new_document if new else launcher.open_document
    return callback(parent) if callback is not None else None


class LaunchCatalog:
    """One registry projection for launch targets, cards, rail identity and commands."""
    CORE = (
        ('browser', 'File Browser', 'Browse and organize files.', 'browser', 'browser'),
        ('folders', 'Workspaces', 'Browse configured folders and services.', 'hub', 'hub'),
        ('bulk_rename', 'Bulk Rename', 'Preview and rename files and folders.', 'rename', 'rename'),
        ('actions', 'Workspace actions', 'Continue running operations and review their results.', 'actions', 'actions'),
    )

    def __init__(self, *, core_types, registry_provider=registry):
        self.core_types, self.registry = core_types, registry_provider

    def snapshot(self, core_pages, feature_pages, *, is_present, actions=None, bulk_rename=None):
        pages = {}
        for _, _, page in core_pages:
            for key, kind in self.core_types.items():
                if isinstance(page, kind):
                    pages[key] = page
                    break
        # Bulk Rename is a feature whose page the window creates on first use.
        bulk_rename_enabled = self.registry.is_feature_enabled('system_tools.bulk_rename')
        pages.update(bulk_rename=bulk_rename if bulk_rename_enabled else None)
        if actions is not None and actions.count:
            pages['actions'] = actions
        core = [Destination(key, title, detail, icon, pages.get(key), rail)
                   for key, title, detail, icon, rail in self.CORE
                   if (key == 'bulk_rename' and bulk_rename_enabled) or pages.get(key) is not None]
        rail = {id(entry.page): RailEntry(entry.rail_key, entry.title, entry.page)
                for entry in core if entry.page is not None}
        for key in ('settings', 'debug'):
            if key in pages:
                page = pages[key]
                rail[id(page)] = RailEntry(key, key.title(), page)
        entries = [entry for entry in core if entry.key != 'actions']
        states = {state.name: state for state in self.registry.get_feature_states()}
        for registered in self.registry.get_pages():
            item = registered.contribution
            page = feature_pages.get((registered.feature_name, item.page_id))
            if item.navigation_icon and page is not None and is_present(page):
                state = states.get(registered.feature_name)
                key = launch_key(registered.feature_name, item.page_id)
                detail = item.launch_description or getattr(state, 'description', '') or f'Open {item.name}.'
                entries.append(Destination(key, item.name, detail, item.navigation_icon, page, key))
                rail[id(page)] = feature_rail_entry(page, item.name, item.navigation_icon, key)
        entries.extend(entry for entry in core if entry.key == 'actions')
        return LaunchSnapshot(tuple(entries), document_launchers(self.registry), rail)
