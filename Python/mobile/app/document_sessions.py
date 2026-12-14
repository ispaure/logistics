"""Opening, reopening, closing and deleting the sessions listed in Documents."""

import toga
from toga.style import Pack
from toga.style.pack import COLUMN

from services.mobile_prompts import choose as prompt_choose


class DocumentSessionCommands:
    """Reopen, close and delete workspace sessions and persist the workspace."""

    def stored_document_opener(self, resource):
        def activate(widget=None, **kwargs):
            if self.checkpoint():
                if self.open_document(resource):
                    self.show_documents(resume=True)
        return activate

    def session_opener(self, key):
        def activate(widget=None, **kwargs):
            session = self.workspace.sessions.get(key)
            if session is not None and self.checkpoint():
                if not self.document_available(session.identity):
                    return
                if session.provider == 'notes-library':
                    owner = getattr(self, 'notes_library_browser', None)
                    if owner is not None and owner.session is session:
                        owner.present()
                    else:
                        self.show_unavailable_session(key)
                    return
                self.adaptive.focus_session(key)
                if session.provider == 'notebook':
                    from features.notebooks.documents.mobile.workspace import open_notebook
                    self.loop.create_task(open_notebook(self, key=session.resource))
                elif session.provider == 'library':
                    self.loop.create_task(self.resume_library_session(session))
                elif session.provider == 'credential-reference':
                    self.loop.create_task(self.credential_document_lists.open(session))
                elif session.provider == 'provider-session':
                    self.provider_sessions().activate(session.id)
                else:
                    if self.open_document(session.resource):
                        self.show_documents(resume=True)
                    else:
                        self.show_unavailable_session(key)
        return activate

    async def resume_library_session(self, session):
        destination = self.native_host.state.destination
        try:
            await self.open_book(session.resource)
        except (OSError, ValueError, KeyError, TypeError):
            if (session.id in self.workspace.sessions and self.workspace.active == session.id
                    and self.native_host.state.destination == destination):
                self.show_unavailable_session(session.id)

    def show_unavailable_session(self, key):
        box = toga.Box(style=Pack(direction=COLUMN, margin=16, flex=1))
        box.add(toga.Label('Document unavailable', style=Pack(font_size=18)))
        box.add(toga.Label('Its stored data could not be opened.\nExisting files have been preserved.'))
        box.add(toga.Button('Try again', on_press=self.session_opener(key), style=Pack(height=48)))
        box.add(toga.Button('Remove from open documents', on_press=self.session_closer(key), style=Pack(height=48)))
        box.add(toga.Button('All documents', on_press=self.show_documents_hub, style=Pack(height=48)))
        self.show_view(box, route='unavailable:' + key, title='Unavailable document')

    def session_closer(self, key):
        def close(widget=None, **kwargs):
            self.request_close_session(key)
        return close

    def request_close_session(self, key):
        from ..documents.session_workflows.transitions import transitions_for
        return transitions_for(self).request_close_session(key)

    def cancel_close_session(self, key):
        from ..documents.session_workflows.transitions import transitions_for
        return transitions_for(self).cancel_close_session(key)

    async def request_delete_document(self, key):
        owner = self.text_views.get(key)
        if owner is None or key not in self.workspace.sessions:
            return False
        try:
            if len(self.scene_manager.owners.hosts) > 1:
                raise ValueError('Close other app windows before deleting a document.')
            warning = ('Are you sure you want to close and delete this document? '
                       'Its saved content and recovery copy will be permanently removed from this device.')
            if owner.document.modified:
                warning += ' Your unsaved changes will be lost.'
            from services.documents.authoring.document_dialogs import DocumentDialog
            if await prompt_choose(self.main_window, DocumentDialog(
                    'Delete ' + owner.document.name + '?', warning, delete=True)) != 'delete':
                return False
            if not self.active_host or self.text_views.get(key) is not owner or key not in self.workspace.sessions:
                return False
            if len(self.scene_manager.owners.hosts) > 1:
                raise ValueError('Close other app windows before deleting a document.')
            closing = self.__dict__.setdefault('_reader_closing', set())
            if self.visible_reader() == key:
                closing.add(key)
            try:
                return self.close_session(key, choice='delete')
            finally:
                closing.discard(key)
        except (OSError, ValueError) as error:
            owner.status.text = 'Could not delete; document retained: ' + str(error)
            return False

    def close_session(self, key, *, choice='keep'):
        from ..documents.session_workflows.transitions import transitions_for
        closed = transitions_for(self).close(key, choice=choice).committed
        if closed:
            from ..documents.completion import refresh_browsers
            refresh_browsers(self)
        return closed

    def save_workspace(self, *, capture=True):
        if not self.active_host:
            return
        if capture:
            self.editor_view.capture()
        for view in self.text_views.values():
            view.session.transient = bool(getattr(view.document, 'private', False))
        try:
            self.credential_document_lists.refresh()
            self.workspace.save()
            active = self.workspace.sessions.get(self.workspace.active)
            self.recent_documents.remember(active)
            if active is not None and active.provider != 'notebook' and getattr(active, 'history_source', None):
                self.recent_documents.remember_file(active, active.history_source)
            self.scene_manager.save_destination(self)
        except (OSError, ValueError) as error:
            self.recovery_notice.text = str(error)
