"""Source isolation, credential defaults and iOS shared-root browsing."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.event_loop import close_loop
from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from mobile.app.application import LogisticsMobile
from services.documents.collection_drive import use_shared_local, _shared_local_roots


class FolderSourceTabTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        LogisticsMobile.storage_root = Path(self.directory.name) / 'private'
        self.app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
        self.app.show_cloud(present=False)

    def tearDown(self):
        _shared_local_roots.pop(self.app.private_root, None)
        self.app.main_window.close()
        close_loop(self.app.loop)
        LogisticsMobile.storage_root = None
        self.directory.cleanup()

    def test_device_caption_uses_native_class_not_window_width(self):
        from types import SimpleNamespace as NS
        from unittest.mock import patch
        from mobile.workspaces.screen import device_label
        for idiom, expected in ((0, 'Phone'), (1, 'Tablet')):
            app = NS(_impl=type('Impl', (), {'__module__': 'toga_iOS.app'})())
            with patch.dict('sys.modules', {'rubicon': NS(), 'rubicon.objc': NS(
                    ObjCClass=lambda name: NS(currentDevice=NS(userInterfaceIdiom=idiom)))}):
                self.assertEqual(device_label(app), expected)
        for width, expected in ((400, 'Phone'), (700, 'Tablet')):
            native = NS(getResources=lambda: NS(getConfiguration=lambda: NS(smallestScreenWidthDp=width)))
            app = NS(_impl=type('Impl', (), {'__module__': 'toga_android.app', 'native': native})())
            self.assertEqual(device_label(app), expected)

    def test_workspace_display_labels_preserve_filter_keys(self):
        app = self.app
        app.show_workspaces()
        self.assertEqual(app.folder_local_buttons['Rclone'].text, 'Rclone Copies')
        self.assertEqual(app.folder_local_buttons['Others'].text, 'On My Phone')
        app.change_folder_source('rclone')
        self.assertEqual(list(app.folder_subtab_header.children), [app.folder_cloud_tabs])
        remotes_tab, = app.folder_cloud_tabs.children
        self.assertEqual(remotes_tab.text, 'Rclone Remotes')
        self.assertEqual(remotes_tab.style.font_weight, 'bold')
        self.assertEqual(remotes_tab.style.height, app.folder_local_buttons['Rclone'].style.height)
        self.assertEqual(list(app.folder_picker_header.children),
                         [app.folder_credential_row])
        self.assertEqual(app.folder_picker_header.style.direction, 'row')
        self.assertIs(app.folder_credential.parent, app.folder_credential_row)
        app.change_folder_source('Network shares')
        self.assertEqual([button.text for button in app.folder_subtab_header.children[0].children],
                         ['Computer', 'reMarkable'])
        app.change_folder_source('Local')
        self.assertEqual(list(app.folder_subtab_header.children), [app.folder_local_tabs])

    def test_native_review_uses_dedicated_managed_folder_route(self):
        from mobile_build.tests.support.app import mobile_app
        from mobile_build.native_tests.tests.logisticsmobile.ui_review import open_review_folder_from_shared_files
        from services.documents.collection_drive import collection_path
        from unittest.mock import patch

        for shared in (False, True):
            with self.subTest(shared_documents=shared), TemporaryDirectory() as root, \
                    patch.dict(_shared_local_roots), mobile_app(root=Path(root) / 'private') as app:
                if shared:
                    documents = Path(root) / 'Documents'
                    documents.mkdir()
                    use_shared_local(app.private_root, documents)
                    (documents / 'Shared note.txt').write_text('Shared sibling')
                folder = collection_path(app.private_root) / 'UI Review'
                folder.mkdir(parents=True)
                (folder / 'Meeting notes.md').write_text('# Meeting notes')
                app.show_cloud(present=False)
                app.show_workspaces()
                app.folder_source_buttons['Local'].on_press()
                app.folder_local_buttons['Others'].on_press()
                app.loop.run_until_complete(app.folder_buttons['All files'].on_press())
                if shared:
                    self.assertIn('Shared note.txt', [entry.label for entry in app.file_browser.entries])
                app.loop.run_until_complete(open_review_folder_from_shared_files(app))
                self.assertEqual(app.file_provider.root, collection_path(app.private_root))
                self.assertEqual(app.file_path, 'UI Review')

    def test_open_workspace_retains_selection_until_return_to_overview(self):
        app = self.app
        (app.private_root / 'LocalFiles' / 'Notes').mkdir(parents=True)
        app.show_workspaces()
        app.loop.run_until_complete(app.folder_buttons['Received Files'].on_press())
        self.assertEqual(app.incoming_notice.text, '')
        self.assertEqual(app.incoming_notice.style.display, 'none')
        selected = app.folder_buttons['Received Files']
        self.assertTrue(selected._workspace_selected)
        self.assertEqual(selected.style.font_weight, 'bold')
        app.show_workspaces()
        self.assertIs(app.folder_buttons['Received Files'], selected)
        self.assertFalse(selected._workspace_selected)
        app.change_folder_source('rclone')
        app.change_folder_source('Local')
        self.assertFalse(app.folder_buttons['Received Files']._workspace_selected)
        app.loop.run_until_complete(app.folder_buttons['All files'].on_press())
        self.assertFalse(selected._workspace_selected)
        self.assertTrue(app.folder_buttons['All files']._workspace_selected)

    def test_workspace_selection_updates_child_contrast_and_resets_on_route_back(self):
        app = self.app
        (app.private_root / 'LocalFiles' / 'Notes').mkdir(parents=True)
        app.show_workspaces()
        app.loop.run_until_complete(app.folder_buttons['Received Files'].on_press())
        tab = next(tab for tab in app.folder_tab_views.values() if tab.selected_name == 'Received Files')
        row = next(row for row in tab.nodes.values() if row.name == 'Received Files')
        for control in (row.button, row.indicator, row.menu):
            self.assertTrue(control._impl._surface_eink_selected)
            self.assertIsNotNone(control._impl._surface_roles[1])
            self.assertEqual(control._impl._surface_roles[0], 'transparent')
        app.routes.back()
        self.assertIsNone(tab.selected_name)
        for control in (row.button, row.indicator, row.menu):
            self.assertFalse(control._impl._surface_eink_selected)

    def test_failed_workspace_open_keeps_previous_selection(self):
        from unittest.mock import AsyncMock, patch
        app = self.app
        (app.private_root / 'LocalFiles' / 'Notes').mkdir(parents=True)
        app.show_workspaces()
        app.loop.run_until_complete(app.folder_buttons['Received Files'].on_press())
        with patch.object(app.folder_controller(), '_open_picker_folder', new=AsyncMock(return_value=False)):
            app.loop.run_until_complete(app.folder_buttons['All files'].on_press())
        self.assertTrue(app.folder_buttons['Received Files']._workspace_selected)
        self.assertFalse(app.folder_buttons['All files']._workspace_selected)

    def test_tabs_isolate_sources_and_reset_rclone_credential(self):
        from types import SimpleNamespace
        app = self.app
        app.cloud_client = SimpleNamespace(generation=0, cancel=lambda: None, package_records=[
            dict(package_name='Personal.zip', remotes=['Personal drive']),
            dict(package_name='Work.zip', remotes=['Work drive']),
            dict(package_name='Session network shares', remotes=['Home Mac'])])
        app.set_loaded_remote_names(['Personal drive', 'Work drive', 'Home Mac'])
        app.remember_credential_association('Personal.zip', ['Personal drive'], session_only=True)
        app.remember_credential_association('Work.zip', ['Work drive'], session_only=True)
        app.remember_credential_association('Session network shares', ['Home Mac'], session_only=True)
        (app.private_root / 'LocalFiles' / 'Notes').mkdir(parents=True)
        app.show_workspaces()
        self.assertEqual(app.folder_source, 'Local')
        self.assertEqual(set(app.folder_buttons), {'All files', 'Received Files'})
        app.change_folder_source('rclone')
        self.assertEqual(set(app.folder_buttons), {'Personal drive', 'Work drive'})
        self.assertEqual(set(app.folder_credentials), {'All', 'Personal', 'Work'})
        app.folder_credential.value = 'Personal'
        self.assertEqual(set(app.folder_buttons), {'Personal drive'})
        app.folder_source_buttons['rclone'].on_press()
        self.assertEqual(app.folder_credential.value, 'Personal')
        app.folder_source_buttons['Local'].on_press()
        self.assertEqual(set(app.folder_buttons), {'All files', 'Received Files'})
        self.assertFalse(app.folder_picker_header.children)
        app.folder_source_buttons['Network shares'].on_press()
        self.assertEqual(set(app.folder_buttons), {'Home Mac'})
        self.assertFalse(app.folder_picker_header.children)
        app.show_workspaces()
        self.assertEqual(app.folder_source, 'Network shares')
        app.folder_source_buttons['rclone'].on_press()
        self.assertEqual(app.folder_credential.value, 'All')
        self.assertEqual(set(app.folder_buttons), {'Personal drive', 'Work drive'})
        self.assertIs(app.folder_picker_header.children[0], app.folder_credential_row)

    def test_source_actions_follow_tab_without_leaving_empty_toolbar_or_duplicate_share(self):
        app = self.app
        app.show_workspaces()
        self.assertEqual(list(app.folder_source_actions.children), [])
        app.change_folder_source('rclone')
        self.assertEqual(list(app.folder_source_actions.children), [app.folder_add_remote_button])
        app.transfer_busy = True
        app.refresh_transfer_status()
        self.assertEqual(list(app.folder_source_actions.children), [app.folder_add_remote_button])
        self.assertIsNone(app.folder_add_share_button.parent)
        self.assertEqual(app.folder_source_actions.style.margin_bottom, 12)
        app.transfer_busy = False
        app.change_folder_source('Local')
        self.assertEqual(list(app.folder_source_actions.children), [])
        self.assertEqual(app.folder_source_actions.style.margin_bottom, 0)
        self.assertIsNotNone(app.folder_transfers_button.parent)
        self.assertIsNone(app.folder_add_share_button.parent)
        app.change_folder_source('Network shares')
        self.assertEqual(list(app.folder_source_actions.children), [app.folder_add_share_button])
        self.assertIsNotNone(app.folder_transfers_button.parent)
        self.assertFalse(app.folder_picker_header.children)
        self.assertFalse(any(getattr(child, 'text', '') == 'Add share…'
                             for child in app.folder_list.children))
        app.show_workspaces()
        self.assertEqual(list(app.folder_source_actions.children), [app.folder_add_share_button])
        app.change_folder_source('rclone')
        self.assertEqual(list(app.folder_source_actions.children), [app.folder_add_remote_button])
        self.assertIsNone(app.folder_add_share_button.parent)
        self.assertIn(app.folder_credential_row, app.folder_picker_header.children)

    def test_workspaces_transfers_opens_native_overview_and_explains_locked_downloads(self):
        app = self.app
        app.show_workspaces()
        for source in ('Local', 'rclone', 'Network shares'):
            with self.subTest(source=source):
                app.change_folder_source(source)
                self.assertEqual(app.folder_source, source)
                node = app.folder_transfers_button
                while node is not None and node is not app.folder_picker_view:
                    node = node.parent
                self.assertIs(node, app.folder_picker_view)
        app.folder_transfers_button.on_press()
        surface = app.transfer_controller()._transfers_overview
        self.assertIsNone(surface.web)
        fallback = surface.native_fallback
        app.loop.run_until_complete(app.transfer_controller().refresh_transfer_history())
        labels = [getattr(item, '_settings_source_text', item.text) for item in fallback.history.children]
        self.assertIn('Interrupted downloads', labels)
        self.assertIn('Unlock the original connection to see interrupted downloads.', labels)
        self.assertIn('Completed transfers', labels)

    def test_folder_view_preserves_full_names_and_is_shared_and_saved(self):
        from unittest.mock import patch
        from mobile.app.preferences import Preferences

        app = self.app
        choices = {
            'Example-Server-Lib': dict(source='Remote', kind='remote', remote='Example-Server-Lib',
                                      value='Example-Server-Lib'),
            'Home-Server-Books': dict(source='Remote', kind='remote', remote='Home-Server-Books',
                                      value='Home-Server-Books', catalog_category='Home Server'),
            'Local-Server-Music': dict(source='Local', kind='job', remote='Local-Server-Music', value='music'),
        }
        with patch.object(app.folder_controller(), 'folder_choices', return_value=choices):
            app.show_workspaces()
            app.change_folder_source('rclone')
            self.assertEqual(app.folder_buttons['Example-Server-Lib'].text, 'Lib')
            app.folder_view_toggle.on_press()
            self.assertEqual(app.folder_buttons['Example-Server-Lib'].text, 'Example-Server-Lib')
            self.assertFalse(app.folder_tree_buttons)

            app.change_folder_source('Network shares')
            self.assertEqual(app.folder_buttons['Home-Server-Books'].text, 'Home-Server-Books')
            self.assertFalse(app.folder_picker_header.children)
            app.change_folder_source('Local')
            app.folder_local_buttons['Rclone'].on_press()
            self.assertEqual(app.folder_buttons['Local-Server-Music'].text, 'Local-Server-Music')
            self.assertEqual(Preferences(app.preferences.path.parent).values['workspace_folder_view'], 'list')

            # Build fresh controls from the persisted preference.
            app.preferences.reload()
            app.build_folder_picker(choices=choices)
            self.assertEqual(app.folder_view_toggle.control_icon, 'contents')
            self.assertEqual(app.folder_buttons['Local-Server-Music'].text, 'Local-Server-Music')
            app.folder_view_toggle.on_press()
            self.assertEqual(app.folder_buttons['Local-Server-Music'].text, 'Music')
            self.assertEqual(Preferences(app.preferences.path.parent).values['workspace_folder_view'], 'hierarchy')

    def test_local_subtabs_isolate_managed_copies_and_preserve_ordinary_names(self):
        app = self.app
        app.show_workspaces()
        ordinary = dict(source='Local', kind='local', name='Notes-2026-10', value='Notes-2026-10')
        managed = dict(source='Local', kind='job', name='Server-Books', remote='Server-Books', value='job')
        encrypted = dict(source='LocalCrypt', kind='crypt', name='Private', remote='Private', value='Private - Encrypted Copy')
        browser = dict(source='Local', kind='shared-local', name='Shared Files', value='', browser_root=True)
        choices = {'Notes-2026-10': ordinary, 'Server-Books': managed, 'Private': encrypted, 'All files': browser}
        app.update_folder_list(choices)
        self.assertEqual(set(app.folder_buttons), {'All files'})
        self.assertEqual(app.folder_tree_buttons, {})
        self.assertNotIn('Notes-2026-10', app.folder_buttons)
        app.folder_local_buttons['Rclone'].on_press()
        self.assertEqual(set(app.folder_buttons), {'Server-Books', 'Private'})
        self.assertIn(('Server',), app.folder_tree_buttons)
        app.folder_local_buttons['Others'].on_press()
        self.assertEqual(set(app.folder_buttons), {'All files'})
        # One name can identify both a managed and an ordinary copy. Switching
        # groups must not lose the other copy or borrow its actions.
        shared_name = 'Server-Books'
        choices[shared_name] = dict(managed, copies=[managed, dict(ordinary, name=shared_name)])
        app.update_folder_list(choices)
        self.assertNotIn(shared_name, app.folder_buttons)
        app.folder_local_buttons['Rclone'].on_press()
        self.assertEqual(app.folder_picker_choices[shared_name]['kind'], 'job')
        app.folder_local_buttons['Others'].on_press()
        self.assertNotIn(shared_name, app.folder_buttons)
        app.change_folder_source('rclone')
        self.assertEqual(list(app.folder_subtab_header.children), [app.folder_cloud_tabs])
        app.change_folder_source('Local')
        self.assertTrue(app.folder_subtab_header.children)

    def test_local_rclone_credential_filters_offline_copies_and_defaults_to_all(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        app = self.app
        app.cloud_client = SimpleNamespace(generation=0, cancel=lambda: None, package_records=[
            dict(package_name='Personal.zip', remotes=['Drive']),
            dict(package_name='Work.zip', remotes=['Vault'])])
        app.show_workspaces()
        personal = dict(source='Local', kind='job', remote='Drive', value='personal')
        work = dict(source='LocalCrypt', kind='crypt', remote='Vault', value='work')
        ordinary = dict(source='Local', kind='local', value='Notes')
        choices = {'Drive': dict(personal, copies=[personal]),
                   'Vault': dict(work, copies=[work]), 'Notes': ordinary}
        with patch.object(app.folder_controller(), 'folder_choices', return_value=choices):
            app.update_folder_list(choices)
            app.folder_local_buttons['Rclone'].on_press()
            self.assertIn(app.folder_credential_row, app.folder_picker_header.children)
            self.assertEqual(app.folder_credential.value, 'All')
            self.assertEqual(set(app.folder_buttons), {'Drive', 'Vault'})
            app.folder_credential.value = 'Personal'
            self.assertEqual(set(app.folder_buttons), {'Drive'})
            app.folder_local_buttons['Rclone'].on_press()
            self.assertEqual(app.folder_credential.value, 'Personal')
            app.folder_credential.value = 'Work'
            self.assertEqual(set(app.folder_buttons), {'Vault'})
            app.folder_local_buttons['Others'].on_press()
            self.assertFalse(app.folder_picker_header.children)
            self.assertEqual(set(app.folder_buttons), set())
            app.folder_local_buttons['Rclone'].on_press()
            self.assertEqual(app.folder_credential.value, 'All')
            self.assertEqual(set(app.folder_buttons), {'Drive', 'Vault'})

    def test_loaded_network_share_packages_never_enter_cloud_credential_filter(self):
        from types import SimpleNamespace
        app = self.app
        app.cloud_client = SimpleNamespace(cancel=lambda: None, package_records=[
            dict(package_name='Network shares', remotes=['Mac']),
            dict(package_name='Session network shares', remotes=['NAS']),
            dict(package_name='Personal.zip', remotes=['Drive']),
        ])
        app.cloud_remote.items = ['Mac', 'NAS', 'Drive']
        app.change_folder_source('rclone')
        self.assertEqual(set(app.folder_credentials), {'All', 'Personal'})
        self.assertEqual(set(app.folder_buttons), {'Drive'})

    def test_setup_actions_disappear_for_configured_connections_and_return_when_removed(self):
        app = self.app
        app.show_workspaces()
        app.remember_credential_association('Personal.zip', ['Drive'], session_only=True)
        app.remember_credential_association('Session network shares', ['Mac'], session_only=True)
        app.change_folder_source('Network shares')
        self.assertEqual(list(app.folder_source_actions.children), [])
        self.assertEqual(app.folder_source_actions.style.margin_bottom, 0)
        app.change_folder_source('rclone')
        self.assertEqual(list(app.folder_source_actions.children), [])
        # Filtering every workspace out must not offer to add an existing connection.
        app.update_folder_list({})
        self.assertEqual(list(app.folder_source_actions.children), [])
        app.session_credential_packages = []
        app.update_folder_list(app.folder_choices())
        self.assertEqual(list(app.folder_source_actions.children), [app.folder_add_remote_button])
        app.change_folder_source('Network shares')
        self.assertEqual(list(app.folder_source_actions.children), [app.folder_add_share_button])

    def test_retained_locked_connections_suppress_setup_actions(self):
        from unittest.mock import patch
        app = self.app
        with patch.object(app, 'retained_credential_associations', return_value=[
                dict(zip='Personal.zip', remotes=['Drive']),
                dict(zip='Network shares', remotes=['Mac'])]):
            app.change_folder_source('rclone')
            self.assertEqual(list(app.folder_source_actions.children), [])
            app.change_folder_source('Network shares')
            self.assertEqual(list(app.folder_source_actions.children), [])

    def test_empty_cloud_add_remote_opens_connection_settings(self):
        app = self.app
        app.show_workspaces()
        app.change_folder_source('rclone')
        app.folder_add_remote_button.on_press()
        self.assertEqual(app.native_host.state.destination, 'settings')
        self.assertEqual(app.routes.screens['settings'][-1][0], 'connections')

    def test_browsable_siblings_use_list_titles_and_groups_use_plain_headings(self):
        app = self.app
        names = ['Server-Lib-Books', 'Server-Perforce', 'Server-Perforce-2']
        choices = {}
        for name in names:
            copy = dict(name=name, source='Remote', kind='remote', value=(name, ''), remote=name)
            choices[name] = dict(copy, copies=[copy])
        app.folder_source = 'rclone'
        app.update_folder_list(choices)
        group = app.folder_tree_buttons[('Server', 'Lib')]
        folder = app.folder_buttons['Server-Perforce']
        self.assertEqual(group.style.font_size, folder.style.font_size)
        self.assertEqual(folder.style.font_size, 17)
        self.assertEqual(group.style.font_weight, 'bold')
        self.assertEqual(folder.style.font_weight, 'normal')
        self.assertEqual(group.parent.style.height, folder.parent.style.height)
        self.assertEqual(group._impl._surface_roles[1], 'text')
        self.assertEqual(folder._impl._surface_roles[1], 'text')
        self.assertFalse(folder.parent._impl._surface_eink_outlined)
        self.assertFalse(group._impl._surface_eink_outlined)
        for heading in app.folder_tree_buttons.values():
            self.assertEqual(list(heading.parent.children), [heading])
            self.assertEqual(heading._impl._surface_roles[1], 'text')
        self.assertFalse(hasattr(group, 'on_press'))
        self.assertEqual([child.control_icon for child in folder.parent.children
                          if hasattr(child, 'control_icon')], ['folder', 'more'])
        menu = folder.parent.children[-1]
        self.assertGreaterEqual(folder.parent.children[0].style.width, 48)
        self.assertGreaterEqual(menu.style.width, 48)
        self.assertGreaterEqual(menu.style.height, 48)

    def test_source_controls_keep_full_targets_and_consistent_native_text_size(self):
        app = self.app
        app.show_workspaces()
        for control in [*app.folder_source_buttons.values(), app.folder_credential,
                        app.folder_transfers_button, app.folder_add_share_button,
                        app.folder_add_remote_button]:
            self.assertGreaterEqual(control.style.height, 48)
            self.assertEqual(control.style.font_size, 16)

    def test_all_files_child_back_returns_to_shared_root_before_workspaces(self):
        app = self.app
        documents = Path(self.directory.name) / 'Documents'
        (documents / 'Other').mkdir(parents=True)
        (documents / 'note.md').write_text('# Shared root')
        use_shared_local(app.private_root, documents)
        for system_back in (False, True):
            with self.subTest(system_back=system_back):
                app.show_workspaces()
                overview = app.body
                app.loop.run_until_complete(app.folder_buttons['All files'].on_press())
                browser = app.body
                other = next(row for row in app.file_rows.values() if row['name'] == 'Other')
                app.loop.run_until_complete(app.browser_file_folder(other))
                if system_back:
                    self.assertTrue(app.routes.system_back())
                    app.loop.run_until_complete(app.routes.back_task)
                else:
                    app.loop.run_until_complete(app.parent_file_folder())
                self.assertIs(app.body, browser)
                self.assertEqual(app.file_provider.root, documents)
                self.assertEqual({row['name'] for row in app.file_rows.values()}, {'Other', 'note.md'})
                if system_back:
                    self.assertTrue(app.routes.system_back())
                else:
                    app.loop.run_until_complete(app.parent_file_folder())
                self.assertIs(app.body, overview)

    def test_ios_local_tab_opens_files_beside_local_and_other_subfolders(self):
        app = self.app
        documents = Path(self.directory.name) / 'Documents'
        (documents / 'Local' / 'Managed').mkdir(parents=True)
        (documents / 'Notes').mkdir()
        (documents / 'note.md').write_text('# Shared root')
        (documents / 'Notes' / 'nested.txt').write_text('Nested file')
        use_shared_local(app.private_root, documents)
        app.show_workspaces()
        app.change_folder_source('Local')
        self.assertEqual(set(app.folder_buttons), {'All files', 'Received Files'})
        self.assertEqual(list(app.folder_buttons)[-1], 'All files')
        self.assertEqual(app.folder_buttons['All files'].text, 'Shared Files')
        app.loop.run_until_complete(app.folder_buttons['All files'].on_press())
        self.assertEqual(app.file_provider.root, documents)
        self.assertEqual(app.file_source_buttons, {})
        self.assertIsNone(app.file_source_tabs.parent)
        header = app.file_browser.location_bar
        self.assertIs(header.parent.children[0], header)
        self.assertIs(app.file_browser.location_bar.children[-1], app.file_actions_button)
        self.assertEqual(app.file_actions_button.control_icon, 'overflow')
        self.assertIsNone(app.file_storage.parent)
        self.assertEqual({row['name'] for row in app.file_rows.values()}, {'Notes', 'note.md'})
        self.assertNotIn('Local', [row.title for row in app.file_browser.native_list.data])
        self.assertNotIn('Received Files', [row.title for row in app.file_browser.native_list.data])
        app.loop.run_until_complete(app.browser_file_location(('Local files', '')))
        self.assertEqual(app.file_provider.root, documents / 'Local')
        self.assertEqual(app.file_browser.location_bar.folder_name.text, 'Local')
        self.assertEqual(app.file_source_buttons, {})
        self.assertEqual(app.file_browser.location_bar.parent_button.control_icon, 'back')
        app.loop.run_until_complete(app.browser_file_folder(next(iter(app.file_rows.values()))))
        self.assertEqual(app.file_path, 'Managed')
        app.loop.run_until_complete(app.parent_file_folder())
        self.assertEqual(app.file_provider.root, documents / 'Local')
        app.loop.run_until_complete(app.parent_file_folder())
        self.assertEqual(app.file_provider.root, documents)
        self.assertEqual(app.file_path, '')
        self.assertEqual(app.file_browser.location_bar.folder_name.text, 'On this device')
        self.assertEqual(app.file_browser.location_bar.parent_button.control_icon, 'back')
        with self.assertRaises(ValueError):
            app.file_provider.entry('Local')
        from commonUtils.search.providers import search_resources
        (documents / 'Local' / 'Managed' / 'find-me.txt').write_text('collection content')
        result = search_resources(app.file_provider, '', 'find-me')
        self.assertTrue(result.complete)
        self.assertEqual(result.rows, [])
        app.file_browser.show_tiles()
        self.assertNotIn('Local', [button.text for button in app.file_browser.buttons.values()])
        app.show_workspaces()
        app.loop.run_until_complete(app.folder_buttons['All files'].on_press())
        app.loop.run_until_complete(app.browser_file_location(('Local files', 'Managed')))
        self.assertEqual(app.file_provider.root, documents / 'Local')
        self.assertEqual(app.file_path, 'Managed')
        app.show_workspaces()
        app.loop.run_until_complete(app.folder_buttons['All files'].on_press())
        app.loop.run_until_complete(app.browser_file_location(('Shared files', 'Notes')))
        self.assertEqual(app.file_path, 'Notes')
        self.assertEqual({row['name'] for row in app.file_rows.values()}, {'nested.txt'})

    def test_unified_root_preserves_collection_mutations_pins_and_editor_identity(self):
        from unittest.mock import AsyncMock, patch
        from commonUtils.runtime.resources.mutations import delete_resource
        from mobile.files.local_sources import shared_files
        app = self.app
        documents = Path(self.directory.name) / 'Documents'
        managed = documents / 'Local' / 'Managed'
        managed.mkdir(parents=True)
        (managed / 'note.txt').write_text('Keep this content')
        use_shared_local(app.private_root, documents)
        provider = shared_files(app.private_root)
        with self.assertRaises(ValueError):
            provider.rename('Local', 'Renamed')
        with self.assertRaises(ValueError):
            delete_resource(provider, 'Local')
        self.assertEqual((managed / 'note.txt').read_text(), 'Keep this content')
        app.loop.run_until_complete(app.show_files())
        self.assertEqual(app.file_provider.root, documents)
        # A recursive search result uses the same editor provider/key as a file
        # opened from a managed workspace or the collection's own browser.
        app.browser_file_selected(provider.entry('Local/Managed/note.txt'))
        with patch.object(app, 'open_crypt', new_callable=AsyncMock) as opened:
            app.loop.run_until_complete(app.read_managed_file())
        self.assertEqual(opened.call_args.kwargs['copies'].provider.root, documents / 'Local')
        self.assertEqual(opened.call_args.kwargs['key'], 'Managed/note.txt')
        app.loop.run_until_complete(app.browser_file_location(('Shared files', 'Local/Managed')))
        self.assertEqual(app.file_provider.root, documents / 'Local')
        self.assertEqual(app.file_path, 'Managed')
        self.assertFalse(any('pin' in title.lower() for title, _ in app.file_item_commands(
            row=app.file_provider.entry('Managed/note.txt'))))

    def test_encrypted_workspace_keeps_one_location_header_without_source_strip(self):
        app = self.app
        app.loop.run_until_complete(app.show_files())
        header = app.file_browser.location_bar
        parent = header.parent
        self.assertIsNone(app.file_source_tabs.parent)
        self.assertIs(parent.children[0], header)
        app.file_changing_location = True
        try:
            app.file_roots['Secret - Encrypted Copy'] = 'Secret'
            app.file_storage.items = list(app.file_roots)
            app.file_storage.value = 'Secret - Encrypted Copy'
            app.refresh_file_source_tabs()
            app.refresh_file_source_tabs()
            self.assertIsNone(app.file_source_tabs.parent)
            self.assertEqual(app.file_source_buttons, {})
            self.assertIs(parent.children[0], header)
            self.assertEqual(app.file_storage.value, 'Secret - Encrypted Copy')
            app.file_storage.value = 'Local files'
            app.refresh_file_source_tabs()
            self.assertIsNone(app.file_source_tabs.parent)
            self.assertIs(parent.children[0], header)
            self.assertIs(header.children[-1], app.file_actions_button)
        finally:
            app.file_changing_location = False

    def test_ios_imported_and_synced_folders_open_directly_above_browse_all(self):
        from mobile_build.tests.support.mirror import MirrorClient
        app = self.app
        documents = Path(self.directory.name) / 'Documents'
        (documents / 'Local' / 'Imported').mkdir(parents=True)
        use_shared_local(app.private_root, documents)
        job, _ = app.mirror_store().create(MirrorClient(), 'Drive', 'folder', storage='Local')
        app.show_workspaces()
        self.assertNotIn('Imported', app.folder_buttons)
        self.assertNotIn(job['target'], app.folder_buttons)
        app.folder_local_buttons['Rclone'].on_press()
        self.assertIn(job['target'], app.folder_buttons)
        self.assertNotIn('Collection', app.folder_buttons)
        self.assertNotIn('All files', app.folder_buttons)
        app.loop.run_until_complete(app.folder_buttons[job['target']].on_press())
        self.assertEqual(app.file_provider.root, documents / 'Local')
        self.assertEqual(app.file_path, job['target'])
        app.show_workspaces()
        app.folder_local_buttons['Others'].on_press()
        app.loop.run_until_complete(app.folder_buttons['All files'].on_press())
        app.loop.run_until_complete(app.browser_file_location(('Local files', 'Imported')))
        self.assertEqual(app.file_path, 'Imported')

    def test_local_shortcut_lists_only_requested_folder_on_cold_and_reused_browser(self):
        from unittest.mock import patch
        from services.documents.collection_drive import CollectionFiles
        app = self.app
        documents = Path(self.directory.name) / 'Documents'
        folder = documents / 'Local' / 'Server-Lib-Calibre'
        folder.mkdir(parents=True)
        (folder / 'book.epub').write_text('fixture')
        use_shared_local(app.private_root, documents)
        app.show_workspaces()
        original = CollectionFiles.list
        listed = []
        def listing(provider, path='', **kwargs):
            listed.append(path)
            return original(provider, path, **kwargs)
        for _ in range(2):
            with patch.object(CollectionFiles, 'list', new=listing):
                self.assertTrue(app.loop.run_until_complete(
                    app.browse_hub_folder('Server-Lib-Calibre')))
            self.assertEqual(listed, ['Server-Lib-Calibre'])
            self.assertEqual(app.file_storage.value, 'Local files')
            self.assertEqual(app.file_path, 'Server-Lib-Calibre')
            self.assertEqual({row['name'] for row in app.file_rows.values()}, {'book.epub'})
            app.show_workspaces()
            listed.clear()

    def test_recycled_browser_keeps_folder_navigation_scroll_contract(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from mobile.files.folder_navigation import FolderScreen
        app = self.app
        app.loop.run_until_complete(app.show_files())
        browser = app.file_browser
        self.assertIs(browser._scroll, browser)
        native = browser.native_list._impl
        with patch.object(native, 'get_vertical_position', return_value=84, create=True), \
                patch.object(native, 'get_max_vertical_position', return_value=120, create=True), \
                patch.object(native, 'set_vertical_position', create=True) as set_position:
            routes = app.routes
            screen = FolderScreen(app.files_view, browser, app.browser_file_location,
                                  'Local files', '', 'browser')
            routes.folders.screens['files', 'browser'] = screen
            with patch.object(routes, 'screens', {'files': [('browser', app.files_view, None)]}), \
                    patch.object(routes.host, 'state', SimpleNamespace(destination='files')), \
                    patch('mobile.files.folder_navigation.native_snapshot', Mock(return_value=None)):
                routes.folders.capture()
            self.assertEqual(screen.scroll, 84)
            browser._scroll.vertical_position = min(screen.scroll, browser._scroll.max_vertical_position)
            set_position.assert_called_once_with(84)

    def test_workspace_parent_button_returns_to_hub_after_visiting_child(self):
        app = self.app
        folder = app.private_root / 'LocalFiles' / 'Projects'
        (folder / 'Child').mkdir(parents=True)
        app.show_workspaces()
        app.loop.run_until_complete(app.browse_hub_folder('Projects'))
        app.loop.run_until_complete(app.browser_file_folder(
            next(row for row in app.file_rows.values() if row['name'] == 'Child')))
        app.loop.run_until_complete(app.parent_file_folder())
        self.assertEqual(app.file_path, 'Projects')
        app.loop.run_until_complete(app.parent_file_folder())
        self.assertFalse(app.routes.screens['files'])
        self.assertEqual(app.native_host.state.destination, 'files')

    def test_mapped_copies_also_appear_locally(self):
        from mobile.workspaces.folder_choices import source_choices
        choices = {'Offline': dict(source='Local', kind='job', remote='Drive', copies=[
            dict(source='Local', remote='Drive'), dict(source='Remote', remote='Drive')]),
            'Share copy': dict(source='Local', kind='job', remote='Mac', copies=[])}
        self.assertEqual(set(source_choices(choices, 'rclone', {'Mac'})), {'Offline'})
        self.assertEqual(set(source_choices(choices, 'Network shares', {'Mac'})), {'Share copy'})
        self.assertEqual(set(source_choices(choices, 'Local', {'Mac'})), {'Offline', 'Share copy'})

    def test_rows_show_storage_for_selected_tab(self):
        from mobile_build.tests.support.mirror import MirrorClient
        class Client(MirrorClient):
            def cancel(self): pass
        app = self.app
        app.cloud_client = Client()
        app.set_loaded_remote_names(['Remote', 'Secret', 'Online'])
        store = app.mirror_store()
        local, _ = store.create(app.cloud_client, 'Remote', 'folder', storage='Local')
        crypt, _ = store.create(app.cloud_client, 'Secret', 'folder', storage='LocalCrypt')
        (app.private_root / 'LocalFiles' / 'Notes').mkdir(parents=True)
        app.cloud_crypt_remotes = {'Secret'}
        app.show_workspaces()
        self.assertNotIn('Online', app.folder_buttons)

        def icons(name):
            return [child.control_icon for child in app.folder_buttons[name].parent.children
                    if getattr(child, 'control_icon', '').startswith('folder')]

        self.assertEqual(icons('Received Files'), ['folder'])
        self.assertEqual(app.folder_buttons['All files'].text, 'Shared Files')
        app.folder_local_buttons['Rclone'].on_press()
        self.assertEqual(icons(local['target']), ['folder'])
        self.assertEqual(icons(crypt['target']), ['folder_unlocked'])
        self.assertNotIn('Notes', app.folder_buttons)
        app.change_folder_source('rclone')
        self.assertEqual(icons('Online'), ['folder'])
        self.assertEqual(icons(local['target']), ['folder'])
        self.assertEqual(icons(crypt['target']), ['folder_unlocked'])
        store.target(crypt).rename(store.target(crypt).with_name('unmapped'))
        app.show_workspaces()
        self.assertEqual(icons('Secret'), ['folder_unlocked'])
        app.change_folder_source('Local')
        self.assertNotIn('Secret', app.folder_buttons)

    def test_sibling_encrypted_folders_have_independent_icon_state_and_accessible_names(self):
        from unittest.mock import patch
        app = self.app
        names = ['Server-LLib-Books', 'Server-LLib-Comics']
        choices = {}
        for name in names:
            copy = dict(name=name, source='Remote', kind='remote', value=(name, ''), remote=name)
            choices[name] = dict(copy, copies=[copy])
        app.cloud_crypt_remotes = set(names)
        app.folder_source = 'rclone'
        with patch.object(app, 'loaded_remote_names', return_value=[names[0]]):
            app.update_folder_list(choices)
        for name, expected in zip(names, ['folder_unlocked', 'folder_locked']):
            button = app.folder_buttons[name]
            self.assertEqual(button.parent.children[0].control_icon, expected)
            self.assertEqual(button.parent.children[0]._impl._surface_roles[1], expected)
            self.assertIn(expected.removeprefix('folder_'), button.accessible_name)
        self.assertFalse(hasattr(app.folder_tree_buttons[('Server', 'LLib')], 'on_press'))
        self.assertEqual([b.text for b in app.folder_source_buttons.values()], ['Local', 'Cloud', 'Server'])

    def test_tab_taps_open_matching_copy_and_menus_keep_same_mapping_actions(self):
        from unittest.mock import AsyncMock, patch
        from mobile_build.tests.support.mirror import MirrorClient
        app = self.app
        class Client(MirrorClient):
            def cancel(self): pass
        app.cloud_client = Client()
        app.set_loaded_remote_names(['Remote', 'Secret'])
        store = app.mirror_store()
        jobs = [store.create(app.cloud_client, remote, 'folder', storage=storage)[0]
                for remote, storage in [('Remote', 'Local'), ('Secret', 'LocalCrypt')]]
        app.show_workspaces()
        for job in jobs:
            menus = []
            for tab, expected in [('Local', 'job'), ('rclone', 'job-remote')]:
                app.change_folder_source(tab)
                if tab == 'Local':
                    app.folder_local_buttons['Rclone'].on_press()
                name = job['target']
                with patch.object(app, 'open_picker_folder', new=AsyncMock(return_value=True)) as opened:
                    app.loop.run_until_complete(app.folder_buttons[name].on_press())
                    target = opened.call_args.args[0]
                    self.assertEqual(target['kind'], expected)
                    self.assertEqual(target['value'], job['id'])
                controls = list(dict(app.workspace_menu_actions(name)))
                self.assertIn('Pull…', controls)
                self.assertIn('Push…', controls)
                self.assertIn('Browse Remote', controls)
                self.assertIn('Delete local folder…', controls)
                menus.append(controls)
            self.assertEqual(*menus)
