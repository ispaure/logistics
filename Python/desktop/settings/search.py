"""Search destinations without instantiating feature widgets or reading personal settings."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"


# Multiple entries under a category link to its individual tabs.
_TOPICS = {
    'commonutils': (
        ('theme', 'theme system light dark accent color colour tint effects seasonal show falling snow winter commonutils'),
        ('fonts', 'fonts family size typeface typography interface dialogs file browser code reading text'),
    ),
    'workspaces': ((None, 'show legacy session sidebar launch open with the menu bar macos commonutils'),),
    'browser': ((None, 'show previews in new tabs storage radial zoom animate animation map commonutils'),),
    'indexing': ((None, 'index search subfolders recursive scan refresh recheck first use revisit startup notifications watch changes background priority automatic'),),
    'paging': ((None, 'wheel mouse notches smooth scroll trackpad sensitivity cooldown delay reader commonutils'),),
    'privacy': ((None, 'clipboard copy paste restrict protected sessions'),),
    'updates': ((None, 'check for main beta alpha stable release channel branch'),),
    'configuration': (
        ('DirectoryStructure', 'configuration folder paths server network mount local'),
        ('Folders', 'excluded folders exclusions remote names suffixes'),
        ('Resources', 'resources blender add-ons library'),
        ('FolderSafety', 'folder safety protected system maintenance'),
        ('Launch', 'launcher startup source environment wrapper shared library'),
    ),
    'connections': (('cloud', 'cloud credentials accounts'), ('servers', 'servers'), ('remarkable', 'remarkable')),
    'licenses': ((None, 'license licence open source notices'),),
    'reset': ((None, 'personal defaults features'), ('saved-data', 'clear saved data cache history')),
}


_TAB_NAMES = {
    'theme': 'Theme and effects', 'fonts': 'Fonts', 'DirectoryStructure': 'Folder paths',
    'Folders': 'Exclusions', 'Resources': 'Resources', 'FolderSafety': 'Folder safety', 'Launch': 'Launcher',
    'cloud': 'Cloud credentials', 'servers': 'Servers', 'remarkable': 'reMarkable', 'saved-data': 'Cache & history',
}


def search_hint(items, results):
    if not results:
        return 'No matching settings'
    key = next(iter(results))
    path = items[key].text(0)
    if tab := results[key]:
        path += f' → {_TAB_NAMES[tab]}'
    return f'Press Enter to open {path}'


def matches(items, query, enabled, *, feature_terms=None):
    """Prefer category names over mentions in other pages, then preserve sidebar order."""
    words = query.casefold().split()
    titles, topics = {}, {}
    if not words:
        return dict.fromkeys(items)
    from .connections import available_sections
    connections = dict(available_sections(enabled))
    for key, item in items.items():
        name = item.text(0).casefold()
        if all(word in name for word in words):
            titles[key] = None
            continue
        declared = ' '.join((feature_terms or {}).get(key, ())).casefold()
        sections = ((None, declared),) if declared else _TOPICS.get(key, ())
        for tab, keywords in sections:
            if key == 'connections' and tab not in connections:
                continue
            if all(word in name or word in keywords for word in words):
                topics[key] = tab
                break
    return titles | topics
