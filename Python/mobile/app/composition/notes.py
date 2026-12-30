"""Bind the mobile app's services to the Notes Library and its drawers."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.mobile_prompts import choose as prompt_choose, message as prompt_message

from functools import partial
from pathlib import Path


def notes_drawer_host(app):
    from features.notes_library.mobile.drawers.drawers import DrawerHost
    from ...ui.appearance.surfaces import surface
    from ...documents.pickers.destination_controls import drawer_prompt_content
    from ...ui.fold_layout import division
    from ...ui.scroll_edges import sync_bottom
    from ...reading.speech_overlay import SpeechOverlay

    def opening_blocked():
        privacy = getattr(app, 'screen_privacy', None)
        return privacy is not None and privacy.sensitive() and (
            privacy.inactive or privacy.interrupted or privacy.captured or privacy.resume_locked
        )

    return DrawerHost(
        loop=app.loop,
        window=lambda: app.main_window._impl.native,
        prompt_window=lambda: app.main_window,
        division=lambda view: division(app, view),
        overlay=lambda panel, owner, **options: SpeechOverlay(panel, owner, app, **options),
        surface=surface,
        prompt_content=lambda dialog, finish: drawer_prompt_content(
            dialog, finish, min(420, app.adaptive.content_width(app.native_host.state.destination, margin=32))),
        sync_bottom=sync_bottom,
        opening_blocked=opening_blocked,
        eink=lambda: app.preferences.values.get('android_eink') == 'true',
    )


def notes_host(app):
    from commonUtils.ui.native.markdown_preview import MarkdownPreviewLimits
    from features.notes_library.browser.mobile.host import NotesHost
    from ...settings.documentation import open_external_source
    from features.notes_library.core.documents import MAX_NOTE, MAX_RENDERED_HTML, MAX_IMAGE_HTML
    from features.notes_library.editors.mobile.notebook import notes_editor
    from mobile.documents.notes_document_access import NotesDocumentAccess
    from ...ui import markdown_preview as markdown
    from ...ui.action_menu import FeatureCommands, file_command_groups
    from commonUtils.ui.native.appearance import accessible_name
    from ...ui.appearance.surfaces import batch_surfaces
    from ...ui.appearance.controls import list_button
    from ...system.audio_output import for_app
    from ...files.browser.file_browser import FileBrowser
    from ...files.browser.presentation import breadcrumb_separator, entry_icon, highlight_entry, middle_filename
    from ...documents.pickers.destination_controls import FolderDestinationPanel
    from ...hubs.favourites import relocate
    from ...workspaces.style import source_tab
    from features.reading.speech.mobile.markdown import MarkdownSpeech
    from ..routes import contains

    tree_rows = _tree_row_factory(app)
    timing_marker = Path(app.paths.cache) / 'notes-open-timing.enabled'
    preview_limits = MarkdownPreviewLimits(
        source_bytes=MAX_NOTE,
        html_bytes=MAX_RENDERED_HTML,
        image_html_bytes=MAX_IMAGE_HTML,
        lazy_images=True,
    )

    def preview(text, **kwargs):
        return markdown.markdown_preview(
            text,
            int(app.preferences.values['markdown_font_size']),
            local_links=True,
            limits=preview_limits,
            compact_top=True,
            callouts=True,
            **kwargs,
        )

    def tab_style(button, selected):
        source_tab(button, selected)
        accessible_name(button, button.text + (' selected' if selected else ''))

    def folder_browser(*, open_folder, navigate, selected=None):
        """Use supplied library snapshots without starting a separate index."""
        browser = FileBrowser(
            open_folder=open_folder, navigate=navigate, selected=selected, contextual_selection=False,
            preview=False, inline_search=True,
        )
        browser.local_search = None
        browser.resource_search = None
        return browser

    def client():
        return getattr(app, 'cloud_client', None)

    def active():
        return app.active_host

    def privacy_gate():
        return getattr(app.cloud_client, 'session_privacy', None)

    def privacy_gates():
        return app.screen_privacy.gates()

    def storage(provider):
        return NotesDocumentAccess(
            provider, client=client, active=active, privacy_gate=privacy_gate,
            privacy_gates=privacy_gates,
        )

    def file_actions(owner, row):
        from ...files.item_commands import row_actions
        provider = owner.provider
        root = owner.root if provider.private else str((provider.root / owner.root).resolve())
        return row_actions(app, provider, row, anchor=owner.document_actions_button,
                           opener=dict(kind='notes', root=root), favourite=True)

    def reserve_document(provider, path, **options):
        from ...documents.window_owners import hold_document
        return hold_document(app, provider, path, private=provider.private, **options)

    async def add_attachment(library):
        import asyncio
        from ...documents.pickers.system_pickers import add_markdown_media, attachment_edit_prompt
        from services.documents.authoring.media_attachments import LABEL, writable_destination
        from services.mobile_prompts import message
        from features.notes_library.editors.mobile.markdown import LibraryMarkdown

        path, epoch = library.path, library.epoch
        navigation = app.navigation_generation
        def current():
            return (library.valid() and library.path == path and library.epoch == epoch
                    and app.navigation_generation == navigation and library.host.view_current(library.view)
                    and not app.screen_privacy.resume_locked)

        if not current():
            return
        if not library.library.writable:
            await attachment_edit_prompt(app, current, library.open_editor, read_only=True)
        elif not writable_destination(library.provider):
            await message(app.main_window, LABEL, 'Choose a note in a writable ordinary local folder.',
                          valid=current)
        elif not isinstance(library.embedded, LibraryMarkdown):
            await attachment_edit_prompt(app, current, library.open_editor)
        else:
            editor = library.embedded
            if editor.formatted.view in editor.view.children:
                surface, inputs = editor.formatted.view, dict(formatted=editor.formatted)
            else:
                surface, inputs = editor.source, dict(source=editor.source)
            mode = editor.mode_generation
            resource = editor.resource
            # The library's attachment folder (Library settings), created when missing.
            from features.notes_library.files.attachments import prepare_attachment_folder
            try:
                folder = await asyncio.to_thread(prepare_attachment_folder, library.library, path)
            except (OSError, ValueError) as error:
                await message(app.main_window, LABEL, str(error), valid=current)
                return
            await add_markdown_media(app, editor.attachments, resource.provider, resource.path,
                resource.revision, current=lambda: current() and library.embedded is editor and not editor.closed
                and not editor.busy and editor.mode_generation == mode and surface in editor.view.children,
                folder=folder, **inputs)

    from commonUtils.ui.native.documents import pick_document

    return NotesHost(
        library_browser=lambda host, provider, root, destination: hosted_notes_library_browser(
            app, provider, root, destination, host=host),
        hold_document=reserve_document,
        playlists=partial(_playlists, app),
        playlist_speech=partial(_playlist_speech, app),
        preferences=lambda: getattr(app, "preferences", None),
        neural_view_cache=partial(_neural_view_cache, app),
        sync_document_bar=partial(_sync_document_bar, app),
        audio_output=lambda: for_app(app),
        folder_browser=folder_browser,
        destination_panel=FolderDestinationPanel,
        view_current=lambda view: contains(app.body, view),
        show_error=partial(_show_error, app),
        remember_document=lambda owner: remember_note(app, owner),
        open_resource=partial(_open_resource, app),
        open_external=partial(open_external_source, app),
        relocate_references=lambda provider, source, destination: relocate(
            app, provider, source, destination,
        ),
        tab_style=tab_style,
        open_timing=_open_timing(timing_marker),
        document_editor=lambda library, path: notes_editor(app, library, path),
        confirm=partial(_confirm_save, app),
        choose_type=partial(_choose_type, app),
        add_attachment=add_attachment,
        pick_attachment=partial(pick_document, app),
        choose_pdf_paper=partial(_choose_pdf_paper, app),
        drawer_host=notes_drawer_host(app),
        storage=storage,
        presentation=app.presentation,
        batch_rows=batch_surfaces,
        tree_rows=tree_rows,
        loop=app.loop,
        workspace=app.workspace,
        apple=app.routes.apple,
        client=client,
        active=active,
        privacy_gate=privacy_gate,
        privacy_gates=privacy_gates,
        content_width=lambda destination: app.adaptive.content_width(destination, margin=0),
        folder_visible=lambda *args, **kwargs: app.folder_path_visible(*args, **kwargs),
        show_documents=app.show_documents_hub,
        close_session=app.request_close_session,
        show_view=app.show_view,
        destination=lambda: app.native_host.state.destination,
        render=app.adaptive.render,
        speech=lambda *args, **kwargs: MarkdownSpeech(app, *args, **kwargs),
        commands=lambda button, *args, **kwargs: FeatureCommands(button, app, *args, **kwargs),
        file_actions=file_actions,
        file_sections=file_command_groups,
        list_button=list_button,
        middle_filename=middle_filename,
        entry_icon=entry_icon,
        breadcrumb_separator=breadcrumb_separator,
        highlight_entry=highlight_entry,
        preview=preview,
    )


_HOSTED_BROWSER = None


def hosted_notes_library_browser(app, provider, root, destination, *, host=None):
    """Open the feature's library browser wired to the filename cache and layout reflow."""
    global _HOSTED_BROWSER
    if _HOSTED_BROWSER is None:
        from features.notes_library.browser.mobile.browser import NotesLibraryBrowser

        class HostedNotesLibraryBrowser(NotesLibraryBrowser):
            def __init__(self, app, provider, root, destination, *, host):
                from ...files.device_name_cache import device_name_listing, supports_device_name_cache
                from ...ui.layout_participants import participants
                listing = None
                if supports_device_name_cache(provider):
                    listing = partial(device_name_listing, provider, app.private_root / 'Cache')
                super().__init__(host, provider, root, destination, filename_listing=listing)
                self._layout_subscription = participants(app).register('notes-library', self,
                    lambda owner, frame: owner.reflow(frame.content_width(owner.destination, margin=0)), order=50)

            def dispose(self):
                subscription = getattr(self, '_layout_subscription', None)
                if subscription is not None:
                    subscription.dispose()
                return super().dispose()

        _HOSTED_BROWSER = HostedNotesLibraryBrowser
    return _HOSTED_BROWSER(app, provider, root, destination, host=host or notes_host(app))


def remember_note(app, owner):
    """Use existing history/privacy owners, retaining Session-Only visits in RAM."""
    if not owner.valid() or owner.path is None:
        return
    from pathlib import Path
    from time import time_ns
    from services.documents.provider_documents import ProviderDocuments
    from ...documents.sources import file_source
    from ...documents.workspace import Session
    from ...hubs.recent_documents import MAX_RECENT
    history = app.recent_documents
    # Launch can reopen only a local note; forget any earlier one first.
    app.workspace.note_reference = None
    try:
        # Providers without a stable reopening identity cannot enter history.
        if getattr(owner.provider, 'private', False) and not hasattr(owner.provider, 'remote'):
            return
        copies = ProviderDocuments(owner.provider)
        source = file_source(app, copies, owner.path, session_only=True)
        if source is None:
            return
        title = Path(owner.path).name
        suffix = Path(title).suffix.lower()
        kind = {'.md': 'markdown', '.markdown': 'markdown', '.pdf': 'pdf', '.epub': 'epub',
                '.cbz': 'comic', '.cbr': 'comic', '.rmdoc': 'notebook'}.get(suffix, 'text')
        session = Session('', 'file-reference', history.reference_id(source), kind, title=title)
        session.source, session.opened_at = source, time_ns()
        session.history_opener = dict(kind='notes', root=str(owner.provider.root / owner.root)
                                     if source['type'] == 'local' else owner.root)
        history.validate_reference(dict(provider='file-reference', resource=session.resource,
                                        kind=session.kind, title=title, source=source,
                                        opener=session.history_opener))
        owner.recent_notes = [session, *(old for old in owner.recent_notes
                                        if old.identity != session.identity)][:MAX_RECENT]
        app.credential_document_lists.remember(session, source, opened=False)
        durable = file_source(app, copies, owner.path)
        history.remember_file(session, durable, opener=session.history_opener)
        if durable is not None and durable.get('type') == 'local':
            app.workspace.note_reference = dict(source=durable, opener=session.history_opener,
                                                title=title, kind=session.kind)
        for destination in ('home', 'documents'):
            app.refresh_hub(destination)
    except (OSError, ValueError, PermissionError):
        # An unreadable saved history must not prevent opening the document.
        app.credential_document_lists.notice()


def _sync_document_bar(app, view):
    # Redraw the shown document's system bar buttons (UIKit or Android ActionBar).
    if view in app.routes.body().children:
        from ...documents.navigation_bar_items import sync_reader_toolbar
        sync_reader_toolbar(app, view)


def _choose_pdf_paper(app):
    from features.reading.pdf.reader.mobile.paper import choose_paper_appearance
    return choose_paper_appearance(app)


async def _show_error(app, /, title, message):

    await prompt_message(app.main_window, title, message, severity='error')


async def _confirm_save(app):
    from services.documents.authoring.document_dialogs import DocumentDialog

    return await prompt_choose(app.main_window, DocumentDialog(
        'Save document changes?', 'Save this document before leaving it.',
        discard_label='Discard changes',
    ))


async def _choose_type(app):
    from services.documents.authoring.document_dialogs import DocumentTypeDialog

    from features.notes_library.core.documents import DOCUMENT_LABELS, document_labels

    choices = [('Ⓜ  Markdown', 'md'), ('Canvas', 'canvas'), ('Better Canvas', 'bettercanvas')]
    # Types Notes Library's sub-features add, while they are on.
    choices += [(label, kind) for kind, label in document_labels().items() if kind not in DOCUMENT_LABELS]
    if app.feature_enabled('notebooks'):
        choices.append(('▧  Remarkable Document', 'rmdoc'))
    return await prompt_choose(app.main_window, DocumentTypeDialog(choices=choices))


def _open_timing(marker):
    if not marker.is_file():
        return None

    def record(sample):
        if not marker.is_file():
            return
        # Device diagnostics record numeric stages without document or provider data.
        from commonUtils.persistence import atomic_write_json

        try:
            atomic_write_json(marker.with_name('notes-open-timing.json'), sample, max_bytes=4096)
        except OSError:
            pass  # Optional measurement must not interrupt document opening.

    return record


async def _open_resource(app, /, provider, path, **options):
    from features.video.playback.formats import VIDEO_EXTENSIONS

    if getattr(provider, 'external_storage', False) or Path(path).suffix.lower() in VIDEO_EXTENSIONS:
        from services.documents.mobile_storage import open_provider_document

        return await open_provider_document(app, provider, path, **options)

    from ...documents.sources import reopen_file
    from ...hubs.favourites import resource_reference

    source, _ = resource_reference(app, provider, path)
    return await reopen_file(app, source)


def _tree_row_factory(app):
    from features.notes_library.panels.mobile.panels import ENTRY_ICON_SIZE, FILENAME_SIZE, PATH_SIZE

    def tree_rows(owner):
        if not type(app._impl).__module__.startswith(('toga_android.', 'toga_iOS.')):
            return None

        from features.notes_library.panels.mobile.tree_rows import NativeTreeRows
        from ...ui.bundled_icons import icon
        from ...files.recycled_list import RecycledFileList

        def row_list(**kwargs):
            result = RecycledFileList(
                icon_size=ENTRY_ICON_SIZE,
                title_lines=2,
                row_height=56,
                body_text=FILENAME_SIZE,
                caption_text=PATH_SIZE,
                selection_role='notes_selection',
                **kwargs,
            )
            result.tree_landing_icon = icon('folder_document')
            return result

        return NativeTreeRows(owner, row_list)

    return tree_rows


def _neural_view_cache(app):
    from services.location_data import mobile_root

    root = getattr(app, "private_root", None)
    return (mobile_root(root) if root is not None else False), app


def _playlists(app, /, library):
    from features.notes_library.playlists.store import PlaylistStore

    return PlaylistStore(app.private_root, app=app).for_library(library)


def _playlist_speech(app, /, owner, catalog, changed):
    from features.reading.speech.mobile.view import ReadAloudPanel
    from features.notes_library.playlists.mobile.speech import PlaylistSpeech, playlist_panel_type
    from features.reading.speech.mobile.markdown import clear_view, highlight_view, prepare_view, stop_markdown_speech

    return PlaylistSpeech(
        owner,
        catalog,
        changed,
        app=app,
        panel_type=playlist_panel_type(ReadAloudPanel),
        stop_markdown_speech=lambda: stop_markdown_speech(app),
        prepare_view=prepare_view,
        highlight_view=highlight_view,
        clear_view=clear_view,
    )
