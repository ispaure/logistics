"""Enumerated host services; document attributes remain controller-owned."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.mobile_prompts import message as prompt_message
from mobile.ui.metrics import BUTTON_HEIGHT


from services.workflow_host import HostService


def show_archive_unlock(app, copies, key, error, *, destination, privacy_gate, edit):
    """Ask for the inner password after the reader encounters a protected archive."""
    import asyncio
    from pathlib import PurePosixPath
    import toga
    from toga.style import Pack
    from toga.style.pack import COLUMN
    from commonUtils.ui.native.password_input import PasswordInput
    from services.documents.storage import FileItem
    from ..app.routes import contains, dismiss_scoped_form

    field = PasswordInput(placeholder='Inner archive password', style=Pack(height=BUTTON_HEIGHT))
    status = toga.Label(str(error), style=Pack(margin_bottom=8))
    provider = getattr(copies, 'provider', None)
    item = FileItem(provider, key, getattr(error, 'document_revision', None)) if provider is not None else None
    retrying = False

    async def unlock(widget=None, **kwargs):
        nonlocal retrying
        if retrying or not app.active_host or not field.value:
            return
        generation = app.navigation_generation
        password, field.value = field.value, ''
        retrying = True
        try:
            if item is not None:
                await asyncio.to_thread(item.validate)
            if (not app.active_host or app.navigation_generation != generation
                    or not dismiss_scoped_form(app, view)):
                return
            await app.open_crypt(copies=copies, key=key, destination=destination,
                                 privacy_gate=privacy_gate, edit=edit, password=password)
        except (OSError, ValueError) as failure:
            if contains(app.body, view):
                status.text = str(failure)
        finally:
            retrying = False

    def cancel(widget=None, **kwargs):
        field.value = ''
        dismiss_scoped_form(app, view)

    field.on_confirm = unlock
    view = toga.Box(children=[toga.Label(PurePosixPath(key).name), status, field,
                             toga.Button('Unlock', on_press=unlock, style=Pack(height=BUTTON_HEIGHT)),
                             toga.Button('Cancel', on_press=cancel, style=Pack(height=BUTTON_HEIGHT))],
                    style=Pack(direction=COLUMN, flex=1, margin=12))
    if app.show_view(view, destination=destination, route='provider-archive-unlock', title='Unlock archive'):
        field.focus()


class ReaderHost:
    async def document_open_failed(self, error, *, remote, key):
        """Translate source-specific failures at the host presentation boundary."""
        self.cloud_status.value = 'Document opening failed: ' + str(error)[:300]
        if remote:
            from commonUtils.archives.zip_access import ArchivePasswordError
            if isinstance(error, ArchivePasswordError):
                row = next((row for row in self.app.cloud_rows.values() if row['path'] == key),
                           dict(path=key, directory=False, size=0))
                self.app.cloud_controller().show_remote_item_password(row)
                return
            from features.rclone.remote_policy import LOCAL_COPY_MESSAGE
            await prompt_message(self.main_window, 'Remote preview unavailable',
                str(error)[:200] + '\n\n' + LOCAL_COPY_MESSAGE)
        else:
            await prompt_message(self.main_window, 'Could not open document', str(error)[:300])

    def document_open_cancelled(self, *, remote):
        self.cloud_status.value = 'Remote opening cancelled.' if remote else 'Document opening cancelled.'

    private_root = HostService('private_root')
    preferences = HostService('preferences')
    loop = HostService('loop')
    workspace = HostService('workspace')
    active_host = HostService('active_host')
    navigation_generation = HostService('navigation_generation')
    native_host = HostService('native_host')
    scene_manager = HostService('scene_manager')
    main_window = HostService('main_window')
    current = HostService('current')
    save_as_source_document = HostService('save_as_source_document')
    cloud_status = HostService('document_status')
    crypt_password = HostService('document_password')
    transfer_busy = HostService('transfer_busy')
    register_transfer_status = HostService('register_transfer_status')
    refresh_transfer_status = HostService('refresh_transfer_status')
    show_documents_hub = HostService('show_documents_hub')
    show_cloud = HostService('show_cloud')
