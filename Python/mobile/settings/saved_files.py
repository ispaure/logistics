"""Review and clear redundant imported documents, preserving edits and sources."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.mobile_prompts import confirm as prompt_confirm

import asyncio
import toga
from mobile.ui.metrics import BUTTON_HEIGHT
from toga.style import Pack
from commonUtils.filesystem import format_size
from services.workflow_host import HostService


def stored_size(size):
    return format_size(size, binary_units=True)


class SavedFilesController:
    active_host = HostService('active_host')
    main_window = HostService('main_window')
    private_root = HostService('private_root')
    reader_manager = HostService('reader_manager')
    recent_documents = HostService('recent_documents')
    refresh_library = HostService('refresh_library')
    save_workspace = HostService('save_workspace')
    scene_manager = HostService('scene_manager')
    show_view = HostService('show_view')
    workspace = HostService('workspace')
    resource_imports = HostService('resource_imports')

    def __init__(self, app):
        self.app = app
        self.saved_files_message = ''

    def show_saved_files(self, widget=None, **kwargs):
        from ..documents.cached import inventory
        from .forms import (ConnectionSettingsPage, connection_group, connection_heading,
                                     connection_note, credential_package_row)
        from ..ui.appearance.surfaces import surface
        items, failures = inventory(self.app)
        total = sum(item['size'] for item in items)
        self.saved_files_summary = connection_note(
            f'{len(items)} cached document(s) · {stored_size(total)}' if items else 'No cached documents.')
        self.saved_files_status = connection_note(getattr(self, 'saved_files_message', ''))
        children = [self.saved_files_status, self.saved_files_summary]
        if items:
            clear = toga.Button('Delete unneeded cached copies…', on_press=self.delete_all_saved_files, style=Pack(height=BUTTON_HEIGHT))
            group = connection_group([clear])
            surface(clear, radius=0, background='transparent', foreground='destructive',
                    outlined=False, eink_outlined=False)
            children += [group, connection_note(
                'Deletes only cached copies identical to an available original. Originals, drafts and changed copies '
                'stay. A deleted book or comic copy loses its progress and bookmarks.')]
            rows = []
            for item in items:
                async def delete(widget=None, key=item['id'], provider=item['provider'], **kw):
                    await self._delete_saved_files(key, provider=provider)
                rows.append(credential_package_row(item['name'], f"{item['kind']} · {stored_size(item['size'])}",
                                                   delete, icon='archive', opens_page=False))
            children += [connection_heading('Copies'), connection_group(rows),
                         connection_note('Tap a copy to delete it on its own.')]
        if failures:
            children.append(connection_note(f'{len(failures)} item(s) could not be measured; they were kept.'))
        view = ConnectionSettingsPage(self.app, 'Cached documents',
            'Cached copies of imported books, comics and text documents. Deleting a copy never changes its original.',
            children)
        if self.app.routes.apple:
            from .titles import show_body_title
            show_body_title(view, False)
        self.show_view(view, destination='settings', route='saved-files', title='Cached documents')

    async def delete_saved_file(self, key):
        await self._delete_saved_files(key)

    async def delete_all_saved_files(self, widget=None, **kwargs):
        await self._delete_saved_files()

    async def _delete_saved_files(self, key=None, *, provider='library'):
        if getattr(self, '_clearing', False):
            return
        self._clearing = True
        deleted = 0
        preserved = 0
        try:
            if len(self.scene_manager.owners.hosts) > 1:
                raise ValueError('Close other app windows before deleting a saved copy.')
            manager = self.reader_manager()
            # Scans and imports share the catalogue, not just the open reader.
            if any(owner.book_busy for owner in (manager.catalog, *manager.controllers.values())):
                raise ValueError('Wait for the reader or import operation to finish.')
            from ..documents.cached import inventory, original_text_paths, duplicate_source, live_edits, import_index
            items, _ = inventory(self.app)
            targets = [item for item in items if key is None or (item['id'], item['provider']) == (key, provider)]
            if not targets:
                self.show_saved_files()
                return
            if key is None:
                title = 'Delete unneeded cached copies?'
                description = (f"Check {len(targets)} imported document copies "
                               f"({stored_size(sum(item['size'] for item in targets))}) from this device, ")
            else:
                title = 'Delete cached copy?'
                description = f"Check {targets[0]['name']} ({stored_size(targets[0]['size'])}), "
            if not await prompt_confirm(self.main_window, title, description +
                    'and delete the cached copies identical to their originals, with their reading progress and '
                    'bookmarks? Originals, unsaved drafts, changed copies and copies without an original stay.'):
                return
            if not self.active_host:
                return
            if len(self.scene_manager.owners.hosts) > 1 or any(
                    owner.book_busy for owner in (manager.catalog, *manager.controllers.values())):
                raise ValueError('The library is busy. Try again after closing other windows or finishing the operation.')
            self.saved_files_message = 'Checking originals and preserving editing drafts…'
            self.show_saved_files()
            imports = import_index(self.app)
            text_paths = await asyncio.to_thread(original_text_paths, self.app)
            for item in targets:
                target, source_provider = item['id'], item['provider']
                if (live_edits(self.app, item)
                        or not await asyncio.to_thread(duplicate_source, self.app, item, text_paths)):
                    preserved += 1
                    continue
                if not self.active_host or len(self.scene_manager.owners.hosts) > 1:
                    raise ValueError('Document state changed; remaining copies were preserved.')
                if live_edits(self.app, item):
                    preserved += 1
                    continue
                for session in list(self.workspace.sessions.values()):
                    if session.identity == (source_provider, target) and not self.app.close_session(session.id):
                        raise ValueError('Wait for the document operation to finish before deleting.')
                # Check again after closing/checkpointing; never erase a draft
                # that changed while the confirmation or file comparison ran.
                if not await asyncio.to_thread(duplicate_source, self.app, item, text_paths):
                    preserved += 1
                    continue
                if (not self.active_host or len(self.scene_manager.owners.hosts) > 1
                        or live_edits(self.app, item)):
                    preserved += 1
                    continue
                if source_provider == 'library':
                    manager.catalog.library_store.delete_local_copy(target)
                else:
                    self.app.store.delete(self.app.store.open(target))
                deleted += 1
                self.recent_documents.forget(source_provider, target)
                imports.forget(source_provider, target)
            self.refresh_library()
            self.app.refresh_documents()
            self.save_workspace()
            self.saved_files_message = (f'{deleted} cached copies deleted.' if key is None else 'Cached copy deleted.')
            if preserved:
                self.saved_files_message = f'{deleted} cached copies deleted; {preserved} kept because they have edits, differ from the original, or lack a verified original.'
            self.show_saved_files()
        except (OSError, ValueError) as error:
            if deleted:
                self.refresh_library()
                self.save_workspace()
            self.saved_files_message = (f'{deleted} cached copies deleted. ' if deleted else '') + 'Could not delete cached copy: ' + str(error)
            self.show_saved_files()
        finally:
            self._clearing = False


# Compatibility import; instantiate the controller with its host.
SavedFilesUI = SavedFilesController
