"""The library-scoped destination browser shared by Notes file workflows."""

import asyncio
import posixpath

from commonUtils.runtime.operations import OperationCancelled

from ...files.operations import LibraryFolderProvider


class LibraryDestination:
    def __init__(self, owner, *, title, primary, eligible, submit, cancel, back=None,
                 warning='', exclude=None):
        self.owner = owner
        self.projection = LibraryFolderProvider(owner.library, exclude=exclude)
        self.destination = owner.destination
        self.eligible, self.submit_to, self.cancel, self.back = eligible, submit, cancel, back
        self.warning = warning
        self.folder = None
        self.generation = 0
        self.retired = self.submitting = False
        self.browser = owner.host.folder_browser(open_folder=self.open_folder, navigate=self.retrace)
        self.view = owner.host.destination_panel(title, self.browser, primary=primary,
            submit=self.submit, parent=self.parent, cancel=self.dismiss,
            back=self.return_to_name if back is not None else None)
        self.layout = owner.host.presentation.register_layout(self, self, LibraryDestination.reflow)
        self.view.fit(owner.host.content_width(self.destination))

    def reflow(self, frame):
        self.view.fit(frame.content_width(self.destination))

    def current(self):
        return (not self.retired and self.owner.valid()
                and self.owner.host.destination() == self.destination
                and self.owner.host.view_current(self.view))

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
            self.view.location.text = path or 'Top level'
            self.view.parent_button.enabled = bool(path)
            self.view.primary.enabled = self.eligible(self.projection.library_path(path))
            self.message()
        except OperationCancelled:
            return
        except (OSError, ValueError) as error:
            if not cancelled():
                self.message(str(error))

    async def open_folder(self, row):
        await self.navigate(row['path'])

    async def retrace(self, location):
        await self.navigate(location[1])

    async def parent(self, widget=None, **kwargs):
        if self.folder:
            await self.navigate(posixpath.dirname(self.folder))

    async def submit(self, widget=None, **kwargs):
        if self.submitting or not self.view.primary.enabled or not self.current():
            return
        target = self.projection.library_path(self.folder)
        self.submitting = True
        self.view.primary.enabled = self.view.parent_button.enabled = self.view.cancel.enabled = False
        if self.view.back is not None:
            self.view.back.enabled = False
        try:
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
                self.view.primary.enabled = self.eligible(target)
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
