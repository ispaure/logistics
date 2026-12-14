"""Notes Library commands for the desktop location actions page."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from feature_registry.contributions import UIAction
from features.notes_library.core.discovery import marked_library_root, local_library


def sources(entry):
    from ui_toolkit.qt.documents.opening.entry_providers import document_locations
    return document_locations(entry)


def available(entry):
    from ui_toolkit.qt.documents.opening.entry_providers import document_location_available
    return document_location_available(entry)


def actions(entry):
    found = []
    for label, factory, remote in sources(entry):
        if remote:
            continue
        provider = None
        try:
            provider = factory()
            if local_library(provider) and marked_library_root(provider, '', provider.list('')) is not None:found.append((label, factory, remote))
        except (OSError, ValueError, KeyError):
            continue
        finally:
            if provider is not None and hasattr(provider, 'close'):provider.close()
    commands = []
    for label, factory, remote in found:
        def launch(factory=factory, remote=remote):
            from ..browser.desktop.window import open_notes
            return open_notes(factory, entry.name, remote=remote)
        commands.append(UIAction(name='Open as Notes Library',
            callback=launch, description='Edit Markdown notes in this local copy in Notes Library.'))
    return commands
