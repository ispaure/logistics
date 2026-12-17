"""The library-scoped destination browser shared by Notes file workflows."""

import asyncio
import posixpath

from commonUtils.runtime.operations import OperationCancelled

from ...files.operations import LibraryFolderProvider


class LibraryDestination:
    def __init__(self, owner, *, title, primary, eligible, submit, cancel, back=None,
                 warning='', exclude=None, file_choices=False, mounted=None):
        self.owner = owner
        self.file_choices, self.mounted = file_choices, mounted
        self.projection = LibraryFolderProvider(owner.library, exclude=exclude,
            files=eligible if file_choices else None, visible=owner.host.folder_visible if file_choices else None)
        self.destination = owner.destination
        self.eligible, self.submit_to, self.cancel, self.back = eligible, submit, cancel, back
        self.warning = warning
        self.folder = None
        self.selected = None
        self.generation = 0
        self.retired = self.submitting = False
        callbacks = {'selected': self.select_file} if file_choices else {}
        self.browser = owner.host.folder_browser(open_folder=self.open_folder, navigate=self.retrace, **callbacks)
        appearance = {'file_choice': True} if file_choices else {}
        self.view = owner.host.destination_panel(title, self.browser, primary=primary,
            submit=self.submit, parent=self.parent, cancel=self.dismiss,
            back=self.return_to_name if back is not None else None, **appearance)
        self.layout = owner.host.presentation.register_layout(self, self, LibraryDestination.reflow)
        self.view.fit(owner.host.content_width(self.destination))

    def reflow(self, frame):
        self.view.fit(frame.content_width(self.destination))

    def current(self):
        return (not self.retired and self.owner.valid() and self.owner.host.destination() == self.destination
                and (self.mounted(self.view) if self.mounted is not None else self.owner.host.view_current(self.view)))

    def message(self, text=''):
        self.view.status.value = '\n'.join(filter(None, (text, self.warning)))

    async def navigate(self, path):
        if not self.current() or self.submitting:
            return
        self.generation += 1
        request = self.generation

        def cancelled():
            return self.retired or request != self.generation or not self.owner.valid()

        self.view.primary.enabled = False
        self.selected = None
        if self.browser.search_open:
            self.browser.close_search()
        self.message('Loading folders…')
        try:
            path = self.projection.relative(path)
            rows = await asyncio.to_thread(self.projection.list, path, cancelled=cancelled)
            if cancelled():
                return
            self.browser.set_entries(self.projection, path, rows, location=('Notes Library', path))
            self.folder = path
            self.view.location.text = path or ('Library' if self.file_choices else 'Top level')
            self.view.parent_button.enabled = bool(path)
            self.view.primary.enabled = not self.file_choices and self.eligible(self.projection.library_path(path))
            self.message()
        except OperationCancelled:
            return
        except (OSError, ValueError) as error:
            if not cancelled():
                self.message(str(error))

    async def open_folder(self, row):
        await self.navigate(row['path'])

    def select_file(self, row):
        if not self.current() or self.submitting:
            return
        self.selected = row['path'] if row is not None and not row['directory'] else None
        self.view.primary.enabled = self.selected is not None

    async def retrace(self, location):
        await self.navigate(location[1])

    async def parent(self, widget=None, **kwargs):
        if self.folder:
            await self.navigate(posixpath.dirname(self.folder))

    async def submit(self, widget=None, **kwargs):
        if self.submitting or not self.view.primary.enabled or not self.current():
            return
        target = self.projection.library_path(self.selected if self.file_choices else self.folder)
        self.submitting = True
        self.view.primary.enabled = self.view.parent_button.enabled = self.view.cancel.enabled = False
        if self.view.back is not None:
            self.view.back.enabled = False
        try:
            if self.file_choices:
                entry = await asyncio.to_thread(self.owner.library.entry, target)
                if not self.current():
                    return
                if entry['directory'] or not self.eligible(target) or not self.owner.host.folder_visible(target, directory=False):
                    raise ValueError('Choose an available file.')
            error = await self.submit_to(target, self)
            if error and self.current():
                self.message(error)
        except OperationCancelled:
            pass
        except (OSError, ValueError) as error:
            if self.current():
                self.message(str(error))
        finally:
            self.submitting = False
            if not self.retired:
                self.view.primary.enabled = self.eligible(target) and (not self.file_choices or self.selected is not None)
                self.view.parent_button.enabled = bool(self.folder)
                self.view.cancel.enabled = True
                if self.view.back is not None:
                    self.view.back.enabled = True

    def dismiss(self, widget=None, **kwargs):
        if not self.submitting and self.current():
            self.cancel()

    def return_to_name(self, widget=None, **kwargs):
        if not self.submitting and self.current():
            self.back()

    def retire(self):
        self.retired = True
        self.layout.dispose()
        self.view.location.text = self.view.heading.text = self.view.status.value = ''
        self.browser.stop()
        self.owner.host.loop.create_task(self.browser.close())


async def choose_library_file(owner, *, title, primary, eligible, start='', current):
    """Select a library file using the same browser as the move and create pickers."""
    result = owner.host.loop.create_future()

    def finish(path=None):
        if not result.done():
            result.set_result(path)

    async def submit(path, _picker):
        if current():
            finish(path)

    picker = LibraryDestination(owner, title=title, primary=primary, eligible=eligible,
        submit=submit, cancel=finish, file_choices=True,
        mounted=lambda view: not result.done() and current() and owner.sidebar.presents_choice(view))
    try:
        return await owner.sidebar.choose_panel(picker.view, result, lambda: picker.navigate(start), title=title)
    finally:
        picker.retire()
