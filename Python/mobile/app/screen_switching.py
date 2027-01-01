"""Selecting destinations, showing screens and reacting to route and size changes."""

import toga
from toga.style import Pack
from toga.style.pack import COLUMN


class ScreenSwitching:
    """Show destinations and screens, and keep the workspace in step with routes and window size."""

    def select_destination(self, destination):
        if destination == 'chat' and self.window_id != 'primary':
            self.show_window_boundary()
            return False
        if destination == 'chat' and not self.feature_enabled('lm'):
            return False
        if not self.checkpoint(save_workspace=False):
            return False
        origin = self.native_host.state.destination
        if destination != origin:
            screens = self.routes.screens[origin]
            transfer = next((i for i, (route, *_) in enumerate(screens)
                             if route in ('transfers', 'transfer-detail')), None)
            if transfer is not None:
                self.routes.trim(origin, transfer)
                self.routes.render(origin)
        if destination != 'files':
            self.comic_batch_controller().retire_private_comic_batch()
        self.mark_navigation()
        self.save_workspace()
        adaptive = getattr(self, 'adaptive', None)
        if destination == self.native_host.state.destination:
            # Reselecting any tab returns to its root without closing retained
            # document/chat sessions or asking for a reader-close decision.
            if adaptive is not None and destination in adaptive.menu_open:
                adaptive.menu_open[destination] = False
            if destination == 'documents':
                self.pending_reader_restore = None
                self.show_documents_hub()
                return True
            cancel = getattr(self.transfer_controller(), '_cancel_transfer_review', None)
            if destination == 'files' and cancel is not None:
                cancel()
            if destination == 'chat':
                chat = self.chat_controller()
                if (getattr(chat, 'chat_drawer_open', False)
                        and adaptive is not None and adaptive.width() < 640):
                    chat.toggle_chat_conversations()
            if destination == 'settings' and hasattr(self, 'settings_navigation'):
                self.settings_navigation.detail_requested = False
            self.routes.trim(destination, 0)
            self.routes.render(destination)
        if destination == 'chat' and not self.routes.screens['chat']:
            self.chat_controller().show_chat(present=False)
        if destination == 'settings':
            self.show_settings(present=False, preserve_category=True)
        self.hub_controller().refresh_hub(destination)
        if (destination == 'documents' and adaptive is not None and adaptive.split is not None
                and adaptive.in_detail and adaptive.detail_routes):
            self.body = adaptive.detail_routes[-1][1]
        else:
            self.body = self.routes.body(destination)
        if adaptive is not None:
            # Tab selection callbacks run before the host commits destination.
            # Render the new root and its toolbar against the selected tab.
            adaptive.render(destination=destination)
        from ..reading.reader_chrome import sync_comic_chrome
        sync_comic_chrome(self, self.body, destination=destination)
        # Material selection is reported before the shared destination commits.
        self.routes.sync_back(destination)
        if destination != origin:
            from ..files.browser.mounted import schedule_visible_file_browser_refresh
            schedule_visible_file_browser_refresh(self)
        key = self.pending_reader_restore
        if destination == 'documents' and key is not None:
            self.pending_reader_restore = None
            session = self.workspace.sessions.get(key)
            if session is not None and self.workspace.active == key:
                self.loop.create_task(self.resume_library_session(session))
        self.schedule_reader_resume()
        return True

    def schedule_reader_resume(self):
        snow = getattr(self, 'seasonal_snow', None)
        if snow is not None:
            self.loop.call_soon(snow.sync_activity)
        from ..reading.epub_resume import resume_visible_reader
        self.loop.call_soon(resume_visible_reader, self)

    def _flush_reader_progress(self):
        private = getattr(self, 'private_sessions', None)
        if private is not None:
            private.flush_visible_progress()
        readers = getattr(self, 'readers', None)
        if readers is not None:
            readers.flush_progress()

    def mark_navigation(self):
        self._flush_reader_progress()
        from features.reading.speech.mobile.markdown import stop_markdown_speech
        stop_markdown_speech(self)
        self.navigation_generation += 1
        from ..ui.appearance.skin_refresh import shifted
        shifted(self)

    def _cancel_abandoned_cloud_listing(self, body):
        """Leaving a remote folder that is still loading cancels that load.

        Any other screen or tab counts as leaving; the browser keeps the folder
        it showed before. Downloads and other remote work are left alone.
        """
        from .routes import contains
        cloud = self.__dict__.get('_cloud_controller')
        workflow = getattr(cloud, 'browser_workflow', None)
        abandon = getattr(getattr(workflow, 'state', None), 'abandon_listing', None)
        view = getattr(cloud, 'cloud_view', None) if cloud is not None else None
        if abandon is not None and view is not None and not contains(body, view):
            abandon()

    def route_changed(self, body):
        from features.reading.speech.mobile.markdown import stop_markdown_speech
        stop_markdown_speech(self)
        self.body = body
        from .routes import contains
        for overlay in tuple(getattr(self, '_speech_overlays', ())):
            owner = getattr(overlay, 'chapter_owner', None)
            if owner is not None and not contains(body, owner):
                overlay.panel.hide()
        from ..files.browser.mounted import sync_browser_population
        sync_browser_population(self, body)
        self._cancel_abandoned_cloud_listing(body)
        if self.native_host.state.destination == 'settings' and hasattr(self, 'settings_navigation'):
            self.settings_navigation.reflow()
        comics = self.comic_batch_controller()
        batch = getattr(comics, 'private_comic_batch', None)
        if batch is not None and batch.view is not None and batch.view not in body.children:
            comics.retire_private_comic_batch()
        # UIKit Back/swipe callbacks also need to restore the retained toolbar.
        self.adaptive.schedule_render()
        private = getattr(self, 'private_sessions', None)
        if private is not None and getattr(self, 'files_view', None) in body.children:
            # Native Back does not call show_view. Apply the same hidden private
            # preview/image cleanup while retaining drafts and their sessions.
            private.suspend()
        from ..reading.reader_chrome import sync_comic_chrome
        sync_comic_chrome(self, body)
        if (hasattr(self, 'editor_view') and self.editor_view.session is not None
                and self.document_view in body.children):
            self.editor_view.session.view['markdown_mode'] = 'edit'
        self.schedule_reader_resume()

    def follow_layout(self, key, owner, reflow):
        """Call ``reflow(owner, frame)`` after each window resize, for views that features own."""
        from ..ui.layout_participants import participants
        return participants(self).register(key, owner, reflow)

    def resize_workspace(self, widget=None, *args, **kwargs):
        from ..ui.layout_events import defer_host_resize
        if defer_host_resize(self, widget, lambda current: ScreenSwitching._resize_workspace_now(self, current)):
            return
        ScreenSwitching._resize_workspace_now(self, widget)

    def _resize_workspace_now(self, widget=None):
        if not getattr(self, 'active_host', True) and not getattr(self, '_reset_scheduled', False):
            return
        if (getattr(self, '_startup_in_progress', False)
                and not getattr(self, '_startup_layout_ready', False)):
            return
        from ..ui.layout_events import native_resize_changed
        if not native_resize_changed(self, widget):
            return
        snow = getattr(self, 'seasonal_snow', None)
        if snow is not None:
            snow.resize()
        from ..ui.keyboard import fit_editors
        fit_editors(self)
        from ..settings.forms import fit_section
        if getattr(self, '_reset_scheduled', False):
            content = self.main_window.content
            fit_section(content.content if isinstance(content, toga.ScrollContainer) else content,
                        self.main_window.size.width)
            return
        for overlay in tuple(getattr(self, '_speech_overlays', ())):
            overlay.reposition()
        if self.native_host.state.destination == 'settings' and hasattr(self, 'settings_navigation'):
            self.settings_navigation.reflow()
        self.adaptive.render()
        if getattr(self, '_focus_navigation_active', False):
            from ..reading.reader_chrome import sync_document_tabs
            sync_document_tabs(self, self.body, fullscreen=self._reader_chrome_hidden)
        from ..ui.fold_layout import sync_epub_geometry
        sync_epub_geometry(self)
        from ..ui.layout_participants import LayoutFrame, participants
        participants(self).reflow(LayoutFrame(self.main_window.size.width, self.adaptive.content_width))
        from ..ui.layout_events import notify_layout
        self.loop.call_soon(notify_layout, self)

    def refresh_native_theme(self):
        from ..files.browser_preview import refresh_notebook_thumbnails
        from ..ui.appearance.theme import native_theme_configuration, refresh_appearance
        refresh_appearance(self)
        refresh_notebook_thumbnails(self)
        from services.skins.profile import Profile
        enabled = not Profile.mobile(self.preferences.values).high_contrast
        editors = [owner.editor for owner in self.text_views.values()]
        private = getattr(self, 'private_sessions', None)
        if private is not None:
            editors.extend(owner.crypt_text for owner in private.controllers.values() if hasattr(owner, 'crypt_text'))
        for editor in editors:
            if hasattr(editor, 'highlighting'):
                editor.highlighting = enabled
                editor.changed(notify=False)
        self._native_theme_configuration = native_theme_configuration(self)

    def schedule_notebook_thumbnail_refresh(self):
        from ..files.browser_preview import refresh_notebook_thumbnails
        self.loop.call_soon(refresh_notebook_thumbnails, self)

    def show_view(self, view, *, checkpoint=True, destination=None, route=None, title='', root=False,
                  retain_private=None):
        target = destination or self.native_host.state.destination
        if target == 'settings' and not root and not hasattr(self, 'settings_navigation'):
            self.show_settings(present=False)
        self.comic_batch_controller().retire_private_comic_batch(view=view)
        privacy = getattr(self, 'screen_privacy', None)
        if privacy is not None:
            privacy.refresh()
        if checkpoint and not self.checkpoint():
            return False
        self.mark_navigation()
        target = destination or self.native_host.state.destination
        self.bind_reader_exit(view, route, target)
        if self.routes.apple:
            from ..platform.ios.toolbar import prepare_form
            form_actions = {
                'chat-settings': dict(primary='Save & return to chat', back='Back to conversation'),
                'transfer-settings': dict(primary='Save settings', cancel='Cancel'),
                'unlock-credential': dict(primary='Unlock', cancel='Cancel'),
                'transfers': dict(back='Back'),
                'local-push': dict(cancel='Cancel'),
            }
            if route in form_actions:
                prepare_form(view, **form_actions[route])
            elif route and route.endswith(':metadata'):
                prepare_form(view, primary='Save metadata', back='Return to reading')
            elif route and route.endswith((':layout', ':appearance')):
                prepare_form(view, primary='Apply and return')
        view = self.adaptive.prepare(view, target, route=route, root=root)
        private = getattr(self, 'private_sessions', None)
        if private is not None:
            owner = private.active
            if owner is None or view not in (getattr(owner, 'crypt_view', None), getattr(owner, 'crypt_metadata_view', None)):
                private.suspend(except_owner=retain_private)
        searching = any(route.startswith(('search:', 'search-folder:'))
                        for route, _, _ in self.routes.screens[target])
        if self.adaptive.split is not None and target == 'documents' and not root and not searching and not hasattr(view, '_search_route'):
            self.routes.retire_other_presentations(view, target, 'editor' if route == 'preview' else route)
            self.native_host.activate('documents')
            self.adaptive.present(view, route=route, title=title)
            from ..reading.reader_chrome import sync_comic_chrome
            sync_comic_chrome(self, self.body)
            self.schedule_reader_resume()
            if privacy is not None:
                privacy.refresh()
            return True
        self.routes.show(view, destination=destination, route=route, title=title, root=root)
        if root and target == 'documents':
            self.adaptive.show_list()
        if privacy is not None:
            privacy.refresh()
        return True

    def show_home(self, widget=None, **kwargs):
        self.show_view(self.hub_controller().build_home(), destination='home', root=True)

    def show_workspaces(self, widget=None, **kwargs):
        self.folder_controller().show_folder_picker()

    async def show_local_location(self, widget=None, **kwargs):
        return await self.show_files()

    async def show_home_files(self, widget=None, **kwargs):
        # A local shortcut must not wait for credentials or reuse a previous
        # remote/private location and its search filter.
        self.show_workspaces()

    def show_documents_hub(self, widget=None, *, collection=None, library=None, **kwargs):
        if not self.checkpoint():
            return False
        hub = self.hub_controller()
        if collection is not None:
            hub.documents_view = collection
            hub.document_library = library
        return self.show_view(hub.build_documents_hub(), checkpoint=False,
                              destination='documents', root=True)

    def show_documents(self, widget=None, *, resume=False, edit=False, destination=None, **kwargs):
        if not self.require_feature('text_editor'):
            return False
        if self.current is None:
            self.new_document()
        if self.current is None:
            return False
        self.pending_reader_restore = None
        self.workspace.activate(self.editor_view.session.id)
        mode = self.editor_view.session.view.get('markdown_mode',
            'preview' if self.editor_view.session.kind == 'markdown' else 'edit')
        preview = not edit and ((resume and mode == 'preview')
            or (self.editor_view.session.kind == 'markdown' and not resume))
        if preview:
            return self.show_preview(destination=destination)
        self.editor_view.session.view['markdown_mode'] = 'edit'
        return self.show_view(self.document_view, destination=destination, route='editor', title=self.current.name if self.current else 'New document')

    def show_editor_actions(self, owner, *, menu=None):
        menu = menu or owner.actions
        box = toga.Box(style=Pack(direction=COLUMN, margin=12))
        from ..ui.action_menu import command_groups
        for index, group in enumerate(command_groups(menu.actions)):
            if index:
                box.add(toga.Divider(style=Pack(margin_top=8, margin_bottom=8)))
            for title, action in group:
                def command(widget=None, target=action, **kwargs):
                    menu.invoke(target)
                box.add(toga.Button(title, on_press=command, style=Pack(height=48)))
        self.show_view(toga.ScrollContainer(horizontal=False, content=box, style=Pack(flex=1)), route='actions', title='Document actions')

    def show_settings(self, widget=None, *, present=True, rebuild=False, preserve_category=False, **kwargs):
        from ..settings.categories import settings_sections
        from ..settings.navigation import SettingsNavigation
        from ..ui.appearance.surfaces import batch_surfaces
        revision = self.original_window().preferences.values
        rebuild = rebuild or getattr(self, '_settings_preferences', None) is not revision
        # Native controls receive several default/intermediate styles while
        # building. Paint only their final appearance, before presenting them.
        with batch_surfaces():
            if rebuild or not hasattr(self, 'settings_navigation'):
                for name in ('font_choice', 'markdown_font_size_choice', 'text_font_size_choice', 'epub_font_size_choice', 'markdown_justify_choice', 'epub_justify_choice'):
                    self.__dict__.pop(name, None)
                previous = getattr(self, 'settings_navigation', None)
                self.settings_navigation = SettingsNavigation(self, settings_sections(self))
                self._settings_preferences = revision
                if preserve_category and previous is not None:
                    self.settings_navigation.restore_selection(previous)
            # Fit before mounting to avoid repeatedly laying out visible rows.
            self.settings_navigation.reflow()
        if present:
            self.show_view(self.settings_navigation, destination='settings', root=True)
        else:
            # Native tab-selection callbacks must not activate another tab or
            # recursively dispatch selection while its adapter is committing it.
            view = self.adaptive.prepare(self.settings_navigation, 'settings', root=True)
            root = self.routes.roots['settings']
            if list(root.children) != [view]:
                for child in list(root.children):
                    root.remove(child)
                root.add(view)
        if preserve_category:
            self.settings_navigation.restore_detail_scroll()

    def refresh_document_overview(self):
        # Replace only the retained root, including when a detail is open.
        # Presenting a new root route would discard the editor's navigation.
        self.refresh_documents()
        root = self.routes.roots['documents']
        view = self.hub_controller().build_documents_hub()
        view = self.adaptive.prepare(view, 'documents', root=True)
        for child in list(root.children):
            root.remove(child)
        root.add(view)
