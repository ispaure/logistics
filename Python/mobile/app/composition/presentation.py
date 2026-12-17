"""Application composition of feature-facing presentation services."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from .notes import notes_drawer_host as notes_drawer_host, notes_host as notes_host


def rclone_host_ui(app):
    from features.rclone.mobile.host import MobileHostUI, ConnectionPresentation
    from mobile.ui.control_icons import icon_button
    from mobile.files.browser.file_browser import FileBrowser as NativeBrowser
    from mobile.files.browser.mounted import refresh_download_directory
    from mobile.ui.action_menu import FeatureCommands
    from mobile.documents.providers.provider_ui.labels import private_label
    from mobile.workspaces.folder_choices import visible_remotes
    from mobile.workspaces.folder_choices import exclusions
    from mobile.documents.pickers import system_pickers as pickers
    from mobile.documents.resource_imports import ResourceImports
    from commonUtils.ui.native.appearance import accessible_name
    from mobile.workspaces.style import source_actions
    from mobile.files.manager.read_availability import local_read_available
    from mobile.files.folder_navigation import record
    from mobile.documents.sources import opening_status
    from mobile.reading.reader_chrome import refresh_transfer_chrome
    from mobile.system import transfer_notice_delivery
    from mobile.settings.forms import (
        ConnectionSettingsPage,
        connection_group,
        connection_field,
        connection_note,
        connection_heading,
        connection_disclosure,
        credential_package_row,
        CredentialStorageContent,
    )

    return MobileHostUI(
        refresh_transfer_chrome=lambda: refresh_transfer_chrome(app),
        transfer_foreground=lambda: (transfer_notice_delivery.foreground(app)
                                     and not transfer_notice_delivery.covered(app)),
        publish_transfer_notice=lambda notice, action: transfer_notice_delivery.for_app(app).publish(notice, action),
        icon_button=icon_button,
        NativeBrowser=NativeBrowser,
        FeatureCommands=lambda button, owner, *args, **kwargs: FeatureCommands(
            button, app, *args, **kwargs
        ),
        private_label=private_label,
        visible_remotes=visible_remotes,
        exclusions=exclusions,
        pick_document=lambda: pickers.pick_document(app),
        ResourceImports=ResourceImports,
        export_file=lambda owner, selected: pickers.export_file(app, selected),
        accessible_name=accessible_name,
        local_read_available=lambda owner, **kwargs: local_read_available(
            app, **kwargs
        ),
        refresh_folder_source_actions=lambda: source_actions(app),
        refresh_download_directory=lambda provider, target: refresh_download_directory(app, provider, target),
        settings=ConnectionPresentation(
            page=lambda *args: ConnectionSettingsPage(app, *args),
            group=connection_group,
            field=connection_field,
            note=connection_note,
            heading=connection_heading,
            disclosure=connection_disclosure,
            package_row=credential_package_row,
            storage_content=CredentialStorageContent,
        ),
        record_folder=lambda *args, **kwargs: record(app, *args, **kwargs),
        opening_status=lambda source, **kwargs: opening_status(app, source, **kwargs),
    )


def mobile_presentation(app):
    from services.mobile_presentation import MobilePresentation
    from mobile.ui.control_icons import icon_button
    from mobile.ui.control_icons import apply_icon, button_icons
    from mobile.ui.appearance.controls import action_button
    from mobile.ui.action_menu import ActionMenu, NativeMenu
    from mobile.ui.appearance.surfaces import surface
    from commonUtils.ui.native.appearance import accessible_name
    from mobile.ui.appearance.surfaces import apple_color
    from mobile.documents.navigation_bar_items import menu_button
    from mobile.documents.pickers.system_pickers import export_document
    from mobile.ui.markdown_preview import markdown_preview
    from mobile.ui.palette import css_variables
    from mobile.files.recycled_list import summary_list
    from mobile.reading.font_scaling import bind, font_size
    from mobile.documents.sources import folder_action
    from mobile.ui.fold_layout import reserved_divisions, division, is_iphone_duo
    from mobile.documents.document_title_bar import bind_apple_hold
    from mobile.reading.reader_edges import clear_notebook_rail, compact_apple_reader
    from mobile.reading.reader_top_band import NOTEBOOK_TOOLBAR_CLEARANCE, reset_notebook_clearance
    from mobile.ui.layout_participants import participants
    from mobile.hubs.favourites import favourite_resource
    from mobile.ui.filename_input import FilenameInput
    from mobile.ui.scroll_edges import fill_bottom
    from mobile.system.external_display import comic_canvas

    def refresh_notebook_layout(view):
        container = view._impl.container
        if container is not None and compact_apple_reader(container, notebook=view):
            container.content.interface.refresh()

    def document_control_insets(view):
        if not app.routes.apple or app.native_host.adapter is None:
            return None
        from math import ceil
        from ...platform.ios.toolbar import vertical_edge
        from ...reading.reader_edges import rail_control_insets, remaining_clearance
        from commonUtils.ui.native.keyboard import native_value

        native = view._impl.native
        window = native_value(native.window)
        if window is None:
            return None
        controller = app.native_host.adapter.content_controller(app.native_host.state.destination)
        rail_left, rail_right = rail_control_insets(window, vertical_edge(controller))
        frame = native.convertRect(native.bounds, toView=window)
        width = window.bounds.size.width
        bottom = window.bounds.size.height - window.safeAreaInsets.bottom
        return (ceil(max(0, rail_left - frame.origin.x)),
                ceil(max(0, frame.origin.x + frame.size.width - (width - rail_right))),
                ceil(remaining_clearance(frame.origin.y + frame.size.height, bottom)))

    return MobilePresentation(
        icon_button=icon_button,
        apply_icon=apply_icon,
        leading_icons=button_icons,
        action_button=action_button,
        ActionMenu=ActionMenu,
        NativeMenu=NativeMenu,
        surface=surface,
        apple_color=apple_color,
        menu_button=menu_button,
        export_document=lambda owner, *args, **kwargs: export_document(
            app, *args, **kwargs
        ),
        markdown_preview=markdown_preview,
        css_variables=css_variables,
        summary_list=summary_list,
        font_size=lambda kind: font_size(app, kind),
        bind_font=lambda widget, kind, **kwargs: bind(app, widget, kind, **kwargs),
        folder_actions=lambda session: folder_action(app, session),
        reserved_divisions=reserved_divisions,
        fold_division=lambda widget: division(app, widget),
        is_iphone_duo=is_iphone_duo,
        comic_canvas=comic_canvas,
        reset_reader_layout=reset_notebook_clearance,
        accessible_name=accessible_name,
        bind_apple_hold=bind_apple_hold,
        notebook_toolbar_clearance=NOTEBOOK_TOOLBAR_CLEARANCE,
        native_notebook_toolbar=False,
        refresh_notebook_layout=refresh_notebook_layout,
        document_control_insets=document_control_insets,
        clear_notebook_rail=clear_notebook_rail,
        register_layout=lambda *args, **kwargs: participants(app).register(*args, **kwargs),
        filename_input=FilenameInput,
        fill_scroll_bottom=fill_bottom,
        favourite_resource=lambda provider, path, **kwargs: favourite_resource(app, provider, path, **kwargs),
    )


def library_host(app):
    from features.reading.library.mobile.catalog import LibraryHost
    from ...libraries import book_discovery as library_ui
    from ...files.manager.read_availability import local_read_available

    async def open_folder(library, *, destination='files'):
        provider = library["provider"]

        def current():
            return not provider.private or (
                app.cloud_client is library["client"]
                and app.cloud_client.generation == library["generation"]
            )

        if not current():
            return False
        app.cloud_controller().show_cloud(present=False)
        if not current() or not local_read_available(app, private=provider.private):
            return
        if destination == 'documents':
            return await app.hub_controller().browse_document_library(
                library['source'], folder=library['folder'], title=library['name'], provider=provider, category='Comics')
        await app.show_files(local_root=not provider.private)
        if not current():
            return False
        label = library["source"] if provider.private else "Local files"
        app.file_roots[label] = provider
        app.update_file_locations()
        await app.browser_file_location((label, library["folder"]))

    return LibraryHost(
        presentation=app.presentation,
        folder_visible=lambda record: app.library_folder_visible(record),
        show_workspaces=app.show_workspaces,
        open_folder=open_folder,
        snapshot=lambda: (
            getattr(app, "cloud_client", None),
            [dict(job) for job in app.mirror_store().jobs.values()],
            tuple(getattr(app, "cloud_crypt_remotes", ())),
        ),
        discover=lambda *args: library_ui.discover_libraries(*args),
    )


def speech_presentation(app):
    from features.reading.speech.mobile.host import SpeechPresentation
    from features.reading.speech.mobile.media.controls import SpeechPlayback
    from ...system.audio_output import for_app
    from ...ui.control_icons import icon_button, apply_icon
    from ...ui.appearance.surfaces import surface
    from commonUtils.ui.native.appearance import accessible_name
    from ...reading.speech_overlay import SpeechOverlay

    return SpeechPresentation(
        icon_button=icon_button,
        apply_icon=apply_icon,
        surface=surface,
        accessible_name=accessible_name,
        overlay=lambda panel, owner, **kwargs: SpeechOverlay(
            panel, owner, app, **kwargs
        ),
        voice=lambda: app.preferences.values.get("speech_voice", ""),
        playback=lambda panel, **kwargs: SpeechPlayback(panel, app, audio_output=for_app(app), **kwargs),
    )


def reading_presentation(owner):
    from services.documents.mobile_reading import ReadingPresentation
    from ...ui.fold_layout import reading_seam, seam_gap, page_region, comic_mode
    from ...ui.layout_events import layout_waiter, notify_layout
    from ...reading.reader_controls import provider_comic_path
    from ...ui.palette import themed_chapter
    from ...documents.providers.provider_ui.labels import private_label
    from ...documents.providers.provider_ui.paging import speech_session_valid

    app = getattr(owner, "app", owner)
    from features.reading.comics.reader.mobile.boundary_feedback import boundary, clear
    from ...system.external_display import sharing

    return ReadingPresentation(
        seam=lambda view: reading_seam(owner, view),
        seam_gap=lambda view: seam_gap(owner, view),
        page_region=lambda view: page_region(owner, view),
        mode=lambda view: comic_mode(owner, view),
        layout_changed=lambda: layout_waiter(app),
        content_width=lambda destination: app.adaptive.content_width(
            destination, margin=0
        ),
        private_label=private_label,
        speech_valid=lambda: speech_session_valid(owner),
        speech_presentation=app.speech_presentation,
        highlight_allowed=lambda: not app.screen_privacy.inactive,
        comic_path=provider_comic_path,
        notify_layout=lambda: notify_layout(app),
        themed_chapter=themed_chapter,
        comic_boundary=lambda direction, **kwargs: boundary(owner, direction, **kwargs),
        clear_comic_boundary=lambda: clear(app, owner=owner),
        comic_sharing=lambda: sharing(app),
    )


def provider_markdown(owner, view, footer):
    """Compose the Markdown workflow without exposing the host to the feature."""
    import asyncio
    from mobile.documents.providers.markdown import (
        ProviderMarkdown,
        ProviderMarkdownHost,
    )
    from ...ui import markdown_preview as preview
    from ...ui.control_icons import icon_button, apply_icon
    from ...reading.font_scaling import bind
    from ...ui.palette import css_variables
    from features.reading.speech.mobile.markdown import MarkdownSpeech
    from ...ui.action_menu import FeatureCommands
    from ...documents.providers.provider_ui.labels import private_label
    from ...documents.providers.provider_ui.paging import speech_session_valid
    from ...documents.navigation_bar_items import sync_reader_toolbar

    from services.documents.mobile_reading import reading_capabilities

    app = owner.app

    def valid(reader):
        if (
            reader is None
            or owner.crypt_reader is not reader
            or getattr(owner, "_provider_markdown", None) is not workflow
            or owner.session.id not in app.workspace.sessions
            or not speech_session_valid(owner)
        ):
            return False
        return True

    def access_stamp():
        return id(getattr(owner, 'document_access', None))

    def sync_toolbar():
        if (
            getattr(owner, "_provider_markdown", None) is workflow
            and owner.crypt_view in app.routes.body().children
        ):
            sync_reader_toolbar(app, owner.crypt_view)

    from ...documents.pickers.system_pickers import add_markdown_media, attachment_edit_prompt
    from ..routes import contains
    from services.documents.authoring.media_attachments import writable_destination, relative_video

    def shown(reader):
        return (valid(reader) and contains(app.body, owner.crypt_view)
                and not app.screen_privacy.resume_locked)

    async def add_attachment():
        reader = owner.crypt_reader
        if not shown(reader):
            return
        navigation = app.navigation_generation
        access = access_stamp()
        def current():
            return shown(reader) and app.navigation_generation == navigation and access_stamp() == access
        source = getattr(reader, 'source', None)
        provider = getattr(source, 'provider', None)
        if getattr(reader, 'read_only', False):
            await attachment_edit_prompt(app, current, workflow.show_editor, read_only=True)
        elif provider is None or not writable_destination(provider):
            from services.mobile_prompts import message
            await message(app.main_window, 'Add image or video',
                          'Choose a Markdown file in a writable ordinary local folder.', valid=current)
        elif workflow.mode == 'preview':
            await attachment_edit_prompt(app, current, workflow.request_preview)
        else:
            formatted = workflow.formatted
            children = workflow.content.children
            if formatted is not None and formatted.view in children:
                editor = dict(formatted=formatted)
                surface = formatted.view
            elif workflow.source in children:
                editor = dict(source=workflow.source)
                surface = workflow.source
            else:
                return
            await add_markdown_media(app, workflow.attachments, provider, source.path,
                                     source.expected, current=lambda: current() and not owner.cloud_busy
                                     and surface in workflow.content.children, **editor)

    async def paste_picture(picture, refused=None):
        """A picture pasted into a note outside a library: saved next to it, like Add image or video."""
        from services.documents.authoring.media_attachments import save_pasted
        from services.mobile_prompts import message
        reader = owner.crypt_reader
        if not shown(reader):
            return None
        navigation, access = app.navigation_generation, access_stamp()
        def current():
            return shown(reader) and app.navigation_generation == navigation and access_stamp() == access
        source = getattr(reader, 'source', None)
        provider = getattr(source, 'provider', None)
        title = 'Picture Not Added'
        if refused is None and getattr(reader, 'read_only', False):
            refused = 'This document is read-only.'
        elif refused is None and (provider is None or not writable_destination(provider)):
            refused = ('Pasted pictures are saved next to the note, so it needs to be in a writable '
                       'ordinary local folder.')
        if refused is None and (workflow.attachments.busy or owner.cloud_busy):
            refused = 'Wait for the current attachment to finish, then paste again.'
        if refused is not None:
            await message(app.main_window, title, refused, severity='error', valid=current)
            return None
        workflow.attachments.busy = True
        try:
            asset = await asyncio.to_thread(save_pasted, provider, source.path, source.expected, picture,
                                            cancelled=lambda: not current())
        except (OSError, RuntimeError, ValueError) as error:
            await message(app.main_window, title, str(error), severity='error', valid=current)
            return None
        finally:
            workflow.attachments.busy = False
        if not current():
            await asyncio.to_thread(asset.remove)
            return None
        # Kept until saved, like other attachments: removed again if the note is not saved with it.
        workflow.attachments.pending.append(asset)
        return asset

    def attachment_preview(reader, content, size, *, image_source):
        source = getattr(reader, 'source', None)
        provider = getattr(source, 'provider', None)
        ordinary = provider is not None and writable_destination(provider)
        html = preview.provider_markdown_preview(content, size, local_links=ordinary, image_source=image_source)
        if ordinary:
            from services.documents.authoring.media_attachments import preview_video_links
            return preview_video_links(html, source.path)
        return html

    def follow_attachment(url):
        from urllib.parse import parse_qs, urlsplit
        reader = owner.crypt_reader
        source = getattr(reader, 'source', None)
        provider = getattr(source, 'provider', None)
        parsed = urlsplit(url)
        if parsed.hostname != 'logistics.invalid' or provider is None or not shown(reader):
            return False
        params = parse_qs(parsed.query)
        embedded = params.get('embedded-video', [''])[0]
        link = params.get('attachment', [''])[0]
        path = relative_video(source.path, link) if link and writable_destination(provider) else None
        if embedded or path is not None:
            access = access_stamp()
            def current():
                return shown(reader) and access_stamp() == access and workflow.mode == 'preview'

            async def open_video():
                from services.documents.mobile_storage import open_provider_document
                try:
                    if not current():
                        return
                    video = path
                    if embedded:
                        video = await asyncio.to_thread(preview.embedded_video_path, provider, source.path, embedded)
                    if current():
                        if workflow.speech is not None:
                            workflow.speech.close()
                        await open_provider_document(app, provider, video)
                except (OSError, ValueError) as error:
                    from services.mobile_prompts import message
                    await message(app.main_window, 'Could not open video', str(error), valid=current)
            app.loop.create_task(open_video())
        return False

    title, actions_button = view.crypt_title, view.crypt_actions
    host = ProviderMarkdownHost(
        presentation=app.presentation,
        attachment=add_attachment,
        follow_attachment=follow_attachment,
        paste_picture=paste_picture,
        loop=owner.loop,
        reader=lambda: owner.crypt_reader,
        valid=valid,
        access_stamp=access_stamp,
        render=attachment_preview,
        image_source=lambda reader, **options: preview.reader_image_source(
            owner._crypt_reader_store, reader, **options
        ),
        font_size=lambda: int(owner.preferences.values["markdown_font_size"]),
        stylesheet=css_variables,
        bind_font=lambda widget, **kwargs: bind(owner, widget, "markdown", **kwargs),
        busy=lambda: owner.cloud_busy,
        transfer_busy=lambda: owner.transfer_busy,
        speech=lambda web, content, current: MarkdownSpeech(
            app,
            web,
            content,
            privacy_gate=lambda: getattr(owner, "privacy_gate", None),
            valid=current,
        ),
        commands=lambda actions: FeatureCommands(
            actions_button, owner, actions, owner.show_private_tools, document=True
        ),
        sync_toolbar=sync_toolbar,
        error=lambda message: setattr(title, "text", private_label(message)),
        icon_button=icon_button,
        apply_icon=apply_icon,
    )
    workflow = ProviderMarkdown(
        host,
        source=view.crypt_text,
        content=view.crypt_content,
        toolbar=view.reader_toolbar,
        save=view.crypt_save,
        actions=view.crypt_actions,
        footer=footer,
        action_items=view.crypt_action_items,
        actions_menu=view.crypt_actions_menu,
        read_only=getattr(view.crypt_reader, "read_only", False),
        private=reading_capabilities(view._crypt_reader_store).private,
    )
    return workflow


def file_operations(owner, *, drawer=None):
    """Bind captured controls and existing global busy policy to the file worker."""
    from dataclasses import dataclass
    from ...files.operations import FileOperations, FileOperationsHost
    browser_owner = owner if drawer is None else drawer

    @dataclass(frozen=True)
    class OperationView:
        controls: tuple
        status: object
        action_status: object
        stamp: tuple

    def stamp():
        client = getattr(owner, "cloud_client", None)
        return (
            id(owner.file_operation_view if drawer is None else drawer.page),
            id(browser_owner.file_browser),
            id(browser_owner.file_provider),
            browser_owner.file_path,
            owner.navigation_generation,
            id(client),
            getattr(client, "generation", None),
        )

    def allowed(mutation):
        return (
            owner.active_host
            and not owner.cloud_busy
            and (not mutation or owner.clear_private_reader())
        )

    async def prepare(request, mutation):
        from ...files.operations import FileOperationRequest
        if isinstance(request, FileOperationRequest) and request.kind in {'rename', 'move'}:
            from ...documents.mutations import prepare_document_mutation
            return await prepare_document_mutation(owner, request)
        if isinstance(request, FileOperationRequest) and request.kind in {'new', 'copy'}:
            return None
        if mutation and not owner.clear_private_reader():
            raise ValueError('Save or close open file edits before changing files.')

    def reserve(request):
        from ...files.operations import FileOperationRequest
        from ...documents.window_owners import hold_document
        if isinstance(request, FileOperationRequest) and request.kind == 'delete' and request.path and not request.provider.private:
            return hold_document(owner, request.provider, request.path, subtree=True)

    def begin(cancel):
        if drawer is None:
            row = owner.file_rows.get(owner.file_selection.value)
            owner._file_selected = owner.file_provider, row["path"] if row else None
            controls = (
                owner.file_storage,
                owner.file_location,
                owner.file_selection,
                owner.file_name,
                owner.file_destination,
                owner.file_target,
                owner.file_actions_button,
            )
        else:
            controls = (drawer.folder_select_button,)
        view = OperationView(
            controls, browser_owner.file_status,
            owner.file_action_status if drawer is None else None, stamp()
        )
        for control in controls:
            control.enabled = False
        owner.set_cloud_busy(True)
        owner._crypt_cancel = cancel
        return view

    def current(view):
        return (
            owner.active_host
            and view.stamp == stamp()
            and browser_owner.file_status is view.status
            and getattr(owner, "_crypt_cancel", None) is operations.cancel_event
        )

    def report(view, message):
        view.status.value = message

    def finish(view, cancel):
        if getattr(owner, "_crypt_cancel", None) is not cancel:
            return
        visible = current(view)
        owner._crypt_cancel = None
        if not owner.active_host:
            owner.cloud_busy = False
            return
        if visible and view.action_status is not None:
            view.action_status.text = view.status.value
        try:
            owner.set_cloud_busy(False)
            if visible and drawer is None and view.stamp == stamp():
                owner.refresh_downloads()
        finally:
            for control in view.controls:
                control.enabled = True

    operations = FileOperations(
        FileOperationsHost(
            allowed=allowed, begin=begin, current=current, report=report, finish=finish, prepare=prepare,
            reserve=reserve
        )
    )
    return operations
