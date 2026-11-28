"""Ordinary Workspaces browser and presenter for secondary Apple scenes."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path


class OrdinarySceneBrowser:
    """A scene owns its ordinary folder listing, selection and open callbacks."""
    def __init__(self, host):
        from .browser_ui import FileBrowser
        from .folder_listing import FolderListing
        from .local_sources import destination_location_labels
        self.host = host
        self.roots = destination_location_labels(host, host.ordinary_file_roots(include_collections=False))
        self.roots.setdefault('Local', None)
        self.requested = None
        self.browser = FileBrowser(host=host, folder_visible=host.folder_path_visible,
                                   open_folder=self.open_folder, open_file=self.open_file,
                                   navigate=self.browse, preview=False, contextual_selection=False)
        self.listing = FolderListing(active=lambda: host.active_host,
            context=lambda: host.navigation_generation, location=lambda: self.requested,
            credentials=lambda: (None, None))

    def root_view(self):
        import toga
        from toga.style import Pack
        from toga.style.pack import COLUMN
        if hasattr(self, 'root'):
            return self.root
        box = toga.Box(style=Pack(direction=COLUMN, margin=12))
        for label in self.roots:
            async def open_root(widget, label=label, **kwargs):
                await self.browse((label, ''))
            box.add(toga.Button(label, on_press=open_root, style=Pack(height=48)))
        self.root = box
        return box

    def show_root(self):
        self.listing.invalidate()
        return self.host.show_view(self.root_view(), destination='files', root=True)

    async def browse(self, location):
        from services.mobile_prompts import message
        label, path = location
        if label not in self.roots or not self.host.active_host:
            return False
        self.requested = location
        work = self.listing.begin()
        try:
            provider = self.host.storage_provider(label, self.roots)
            request = self.listing.capture(work, provider, provider.relative(path), location)
            rows = await self.listing.read(request)
            if rows is None:
                return False
            self.browser.set_entries(provider, request.folder, rows, location=location)
            return self.host.show_view(self.browser.widget, destination='files', route='browser',
                                       title=Path(path).name or label)
        except (OSError, ValueError) as error:
            if self.listing.accepts(work):
                await message(self.host.main_window, 'Could not open folder', str(error))
            return False

    async def open_folder(self, row):
        return await self.browse((self.browser.location[0], row['path']))

    async def open_file(self, row):
        from services.documents.mobile_storage import open_provider_document
        from services.mobile_prompts import message
        generation = self.host.navigation_generation
        try:
            return await open_provider_document(self.host, self.browser.search_provider, row['path'], destination='files')
        except (OSError, ValueError) as error:
            if self.host.active_host and self.host.navigation_generation == generation:
                await message(self.host.main_window, 'Could not open document', str(error))
            return False

    def dispose(self):
        self.listing.invalidate()
        self.browser.stop()
