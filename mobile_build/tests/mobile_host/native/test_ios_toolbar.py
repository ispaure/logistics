"""Adaptive native bar contracts: live state, grouping, menus and pose changes."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from mobile.platform.ios.toolbar import (
    action_edge, action_groups, bar_item, mount_actions, mount_leading, prepare_form, vertical_edge,
)


class Button:
    def __init__(self, icon, title):
        self.control_icon, self.accessible_name = icon, title
        self.text, self.enabled = '', True
        self._impl = NS(native=Mock(), set_enabled=Mock())
        self._impl.native.menu = None
        self._impl.native.imageForState.return_value = icon


class ToolbarTests(TestCase):
    def test_content_uses_owning_bar_axis_when_the_content_traits_are_horizontal(self):
        traits = self.controller.traitCollection
        traits.verticalBarEdge = 0
        self.controller.navigationController = NS(traitCollection=Mock(verticalBarEdge=2))
        self.assertEqual(vertical_edge(self.controller), 0)
        self.assertEqual(action_edge(self.controller), 2)

    def test_high_contrast_keeps_related_actions_in_one_group(self):
        from services.skins import media
        from services.skins.profile import Profile

        original = media.current()
        self.addCleanup(media.configure, original)
        media.configure(media.MediaPreferences(profile=Profile(high_contrast=True)))
        add, unlock, close = Button('compose', 'New document'), Button('storage_unlocked', 'Unlock'), Button('close', 'Close')
        add._toolbar_group = unlock._toolbar_group = 'home-actions'
        self.assertEqual(action_groups([add, unlock, close]), [[add, unlock], [close]])
        traits = self.controller.traitCollection
        with patch('mobile.platform.ios.ink_controls.flat_symbol', return_value='flat') as draw:
            bar_item(add, prominent=True, traits=traits)
            draw.assert_called_once_with('compose', traits, filled=False, size=44)
            draw.reset_mock()
            add.action_role = 'primary'
            bar_item(add, traits=traits)
            draw.assert_called_once_with('compose', traits, filled=True, size=44)

    def setUp(self):
        color = patch('mobile.ui.appearance.surfaces.apple_color', return_value='accent')
        color.start(); self.addCleanup(color.stop)
        self.items, self.groups = [], []
        def item_factory(*args, **kwargs):
            item = Mock(customView=None, style=0)
            item.respondsToSelector.return_value = True
            self.items.append(item)
            return item
        def group_factory(items, representativeItem):
            group = NS(barButtonItems=items)
            self.groups.append(group)
            return group
        item = Mock()
        item.alloc.return_value.initWithImage.side_effect = item_factory
        item.alloc.return_value.initWithBarButtonSystemItem.side_effect = item_factory
        group = Mock()
        group.alloc.return_value.initWithBarButtonItems.side_effect = group_factory
        group.fixedGroupWithRepresentativeItem.side_effect = lambda representative, items: group_factory(items, representative)
        deferred = Mock()
        deferred.elementWithUncachedProvider.side_effect = lambda callback: callback
        action = Mock()
        action.actionWithTitle.side_effect = lambda title, **kwargs: NS(title=title, **kwargs)
        self.objc = NS(ObjCClass=lambda name: {'UIBarButtonItem': item, 'UIBarButtonItemGroup': group,
            'UIDeferredMenuElement': deferred, 'UIAction': action,
            'UIImage': NS(systemImageNamed=lambda symbol: 'symbol:' + symbol)}[name], SEL=lambda name: name, Block=lambda f, *args: f,
            ObjCBlock=lambda completion, *args: completion, objc_id=object, ns_from_py=lambda value: value)
        self.patch = patch.dict('sys.modules', {'rubicon.objc': self.objc})
        self.patch.start();self.addCleanup(self.patch.stop)
        traits = Mock(verticalBarEdge=2)
        traits.respondsToSelector.return_value = True
        self.controller = NS(traitCollection=traits, navigationItem=Mock())
        self.owner = NS()

    def test_screen_drawer_is_optional_but_close_stays_direct(self):
        from mobile.platform.ios.toolbar import sync_screen
        app = NS(routes=NS(apple=True, screens={'chat': []}), main_window=object(),
                 native_host=NS(adapter=NS(content_controller=lambda destination: self.controller)))
        for icon, flexible in (('notes_files', True), ('close', False)):
            with self.subTest(icon=icon):
                button = Button(icon, 'Drawer' if flexible else 'Close')
                button.parent = None
                view = NS(_ios_toolbar_buttons=[], _ios_toolbar_leading=[button])
                with patch('mobile.platform.ios.toolbar.mount_actions') as actions, patch(
                        'mobile.platform.ios.toolbar.mount_leading') as leading:
                    sync_screen(app, view, 'chat')
                self.assertEqual(actions.call_args.kwargs['supplemental'], [button] if flexible else None)
                self.assertEqual(leading.call_count, 0 if flexible else 1)

    def test_retained_prominent_action_repaints_after_accent_change(self):
        from mobile.ui.palette import LIGHT, set_accent
        button = Button(None, 'Move here')
        button._toolbar_prominent = True
        self.addCleanup(set_accent)
        with patch('mobile.ui.appearance.surfaces.apple_color', side_effect=lambda role: LIGHT[role]):
            mount_actions(self.controller, self.owner, [button])
            item = button._ios_action_item
            set_accent(120, 100)
            mount_actions(self.controller, self.owner, [button])
            self.assertIs(button._ios_action_item, item)
            self.assertEqual(item.tintColor, LIGHT['accent'])

    def test_prominent_confirmation_uses_chosen_accent(self):
        self.assertEqual(bar_item(Button(None, 'Move here'), prominent=True).tintColor, 'accent')

    def test_primary_command_uses_accent_without_pinning_or_tinting_folder_icons(self):
        new, folder = Button('compose', 'New document'), Button('folder_hub', 'Open document')
        new.action_role = 'primary'
        items = mount_actions(self.controller, self.owner, [folder, new], overflow=False)
        self.assertIsNone(items[0].tintColor)
        self.assertEqual(items[1].tintColor, 'accent')
        self.assertIsNone(self.controller.navigationItem.pinnedTrailingGroup)

    def test_optional_actions_use_native_overflow_groups_and_restore_horizontal_placement(self):
        find, more = Button('find', 'Search this folder'), Button('more', 'Folder actions')
        more._impl.native.menu = NS(children=['folder-action'])
        mount_actions(self.controller, self.owner, [more], supplemental=[find])
        nav = self.controller.navigationItem
        self.assertEqual(nav.leadingItemGroups, [])
        self.assertEqual(nav.trailingItemGroups[0].barButtonItems, [find._ios_action_item])
        self.assertIsNone(find._ios_action_item.customView)
        children = []
        nav.additionalOverflowItems(lambda values: children.extend(values))
        self.assertEqual(children, ['folder-action'])
        retained = find._ios_action_item
        self.controller.traitCollection.verticalBarEdge = 0
        mount_actions(self.controller, self.owner, [more], supplemental=[find])
        self.assertEqual(nav.leadingItemGroups[0].barButtonItems, [retained])
        self.assertEqual(nav.trailingItemGroups[0].barButtonItems, [more._ios_action_item])

    def test_native_items_keep_live_enabled_state_and_menu(self):
        button = Button('find', 'Search files')
        button._impl.native.menu = NS(children=['live-menu'])
        item = bar_item(button)
        self.assertIsNone(item.customView)
        self.assertEqual(item.title, 'Search files')
        self.assertIs(item.menu, button._impl.native.menu)
        self.assertIsNone(item.target)
        self.assertIsNone(item.action)
        button._impl.set_enabled(False)
        self.assertFalse(item.enabled)
        self.assertIs(bar_item(button), item)
        button._impl.native.menu = NS(children=['refreshed-menu'])
        self.assertIs(bar_item(button).menu, button._impl.native.menu)

    def test_replacing_a_button_menu_updates_the_existing_rail_item(self):
        from mobile.ui.action_menu import set_apple_button_menu
        button = Button('more', 'Note actions')
        button._impl.native.menu = NS(children=['previous settings action'])
        item = bar_item(button)
        updated = NS(children=['current settings action'])
        set_apple_button_menu(button, updated)
        self.assertIs(item.menu, updated)
        self.assertIs(button._impl.native.menu, updated)

    def test_file_arrows_share_one_glass_group_and_remain_disabled_items(self):
        buttons = [Button(icon, icon) for icon in ('previous_comic', 'next_comic', 'more')]
        for button in buttons[:2]:
            button._toolbar_group = 'file-navigation'
        buttons[0].enabled = False
        mount_actions(self.controller, self.owner, buttons)
        self.assertEqual(action_groups(buttons), [buttons[:2], buttons[2:]])
        for button in buttons:
            self.assertFalse(button._ios_action_item.hidesSharedBackground)
        self.assertFalse(buttons[0]._ios_action_item.enabled)

    def test_borderless_actions_still_stand_apart(self):
        buttons = [Button(icon, icon) for icon in ('previous_comic', 'next_comic')]
        for button in buttons:
            button._toolbar_borderless = True
        self.assertEqual(action_groups(buttons), [[button] for button in buttons])

    def test_context_menu_keeps_primary_action_and_removed_menu_restores_target(self):
        button = Button('more', 'Document actions')
        button._impl.native.menu = NS(children=['menu'])
        button._impl.native.showsMenuAsPrimaryAction = False
        item = bar_item(button)
        self.assertIs(item.target, button._impl.native)
        button._impl.native.showsMenuAsPrimaryAction = True
        bar_item(button)
        self.assertIsNone(item.target)
        button._impl.native.menu = None
        bar_item(button)
        self.assertIs(item.target, button._impl.native)
        self.assertEqual(item.action, 'onPress:')

    def test_close_precedes_tools_and_save_is_pinned_separately(self):
        close, save, find, more = [Button(icon, icon) for icon in ('close', 'save', 'find', 'more')]
        mount_leading(self.controller, [close], replaces_back=True)
        mount_actions(self.controller, self.owner, [save, find, more])
        nav = self.controller.navigationItem
        self.assertFalse(nav.leftItemsSupplementBackButton)
        self.assertTrue(nav.hidesBackButton)
        self.assertEqual(nav.leadingItemGroups[0].barButtonItems, [close._ios_action_item])
        self.assertEqual(nav.pinnedTrailingGroup.barButtonItems, [save._ios_action_item])
        self.assertEqual(save._ios_action_item.style, 2)
        self.assertIsNone(save._ios_action_item.title)
        self.assertEqual(save._ios_action_item.accessibilityLabel, 'Save')
        self.assertEqual(save._ios_action_item.image, 'symbol:checkmark')
        self.assertIs(save._ios_action_item.target, save._impl.native)
        self.assertEqual(nav.trailingItemGroups[0].barButtonItems, [find._ios_action_item, more._ios_action_item])

    def test_duo_system_overflow_loads_refreshed_actions_and_restores_on_horizontal_pose(self):
        find, more = Button('find', 'Search'), Button('more', 'Actions')
        more._impl.native.menu = NS(children=['first'])
        mount_actions(self.controller, self.owner, [find, more])
        provider = self.controller.navigationItem.additionalOverflowItems
        more._impl.native.menu = NS(children=['current'])
        complete = Mock();provider(complete)
        complete.assert_called_once_with(['current'])
        self.assertEqual(self.controller.navigationItem.trailingItemGroups[0].barButtonItems, [find._ios_action_item])
        self.controller.traitCollection.verticalBarEdge = 0
        mount_actions(self.controller, self.owner, [find, more])
        self.assertIsNone(self.controller.navigationItem.additionalOverflowItems)
        self.assertEqual(self.controller.navigationItem.trailingItemGroups[0].barButtonItems,
                         [find._ios_action_item, more._ios_action_item])

    def test_older_os_and_nonvertical_context_do_not_need_device_detection(self):
        self.controller.traitCollection.respondsToSelector.return_value = False
        self.assertEqual(vertical_edge(self.controller), 0)

    def test_ios15_falls_back_to_native_item_arrays(self):
        self.controller.traitCollection.respondsToSelector.return_value = False
        self.controller.navigationItem.respondsToSelector.return_value = False
        close, save, find = [Button(icon, icon) for icon in ('close', 'save', 'find')]
        mount_leading(self.controller, [close], replaces_back=True)
        mount_actions(self.controller, self.owner, [save, find])
        self.assertEqual(self.controller.navigationItem.leftBarButtonItems, [close._ios_action_item])
        self.assertEqual(self.controller.navigationItem.rightBarButtonItems,
                         [save._ios_action_item, find._ios_action_item])

    def test_leading_projection_survives_rotation_and_reclaims_reused_controller(self):
        close = Button('close', 'Cancel')
        mount_leading(self.controller, [close], replaces_back=True)
        nav = self.controller.navigationItem
        original = nav.leadingItemGroups
        self.controller.traitCollection.verticalBarEdge = 0
        mount_leading(self.controller, [close], replaces_back=True)
        self.assertIs(nav.leadingItemGroups, original)
        close.accessible_name = 'Close configuration'
        mount_leading(self.controller, [close], replaces_back=True)
        self.assertIsNot(nav.leadingItemGroups, original)
        self.assertEqual(close._ios_action_item.title, 'Close configuration')
        owned = nav.leadingItemGroups
        nav.leadingItemGroups = []
        mount_leading(self.controller, [close], replaces_back=True)
        self.assertIsNot(nav.leadingItemGroups, owned)
        self.assertEqual(nav.leadingItemGroups[0].barButtonItems, [close._ios_action_item])
        nav.hidesBackButton = False
        mount_leading(self.controller, [close], replaces_back=True)
        self.assertTrue(nav.hidesBackButton)

    def test_legacy_leading_array_keeps_identity_until_live_state_changes(self):
        self.controller.navigationItem.respondsToSelector.return_value = False
        close = Button('close', 'Cancel')
        mount_leading(self.controller, [close], replaces_back=True)
        original = self.controller.navigationItem.leftBarButtonItems
        mount_leading(self.controller, [close], replaces_back=True)
        self.assertIs(self.controller.navigationItem.leftBarButtonItems, original)
        close.enabled = False
        mount_leading(self.controller, [close], replaces_back=True)
        self.assertFalse(close._ios_action_item.enabled)
        self.assertIsNot(self.controller.navigationItem.leftBarButtonItems, original)

    def test_system_occlusion_changes_leave_native_groups_and_actions_intact(self):
        close, find = Button('close', 'Close'), Button('find', 'Search')
        nav = self.controller.navigationItem
        with patch('mobile.platform.ios.toolbar.system_occlusions', return_value=((867, 0, 84, 120),)) as regions:
            mount_leading(self.controller, [close], replaces_back=True)
            mount_actions(self.controller, self.owner, [find])
            leading, trailing = nav.leadingItemGroups, nav.trailingItemGroups
            close_item, find_item = close._ios_action_item, find._ios_action_item
            regions.return_value = ((867, 0, 84, 212),)
            mount_leading(self.controller, [close], replaces_back=True)
            mount_actions(self.controller, self.owner, [find])
            self.assertIs(nav.leadingItemGroups, leading)
            self.assertIs(nav.trailingItemGroups, trailing)
            self.assertIs(close._ios_action_item, close_item)
            self.assertIs(find._ios_action_item, find_item)
            leading, trailing = nav.leadingItemGroups, nav.trailingItemGroups
            mount_leading(self.controller, [close], replaces_back=True)
            mount_actions(self.controller, self.owner, [find])
            self.assertIs(nav.leadingItemGroups, leading)
            self.assertIs(nav.trailingItemGroups, trailing)

    def test_status_and_explicit_groups_remain_separate(self):
        status, find, save, close = [Button(icon, icon) for icon in (None, 'find', 'save', 'close')]
        status._toolbar_group = 'transfer-status'
        self.assertEqual(action_groups([status, find, save, close]), [[status], [find], [save], [close]])

    def test_unchanged_layout_keeps_menu_groups_but_reclaims_changed_controller(self):
        find, more = Button('find', 'Search'), Button('more', 'Actions')
        more._impl.native.menu = NS(children=['current'])
        mount_actions(self.controller, self.owner, [find, more])
        nav = self.controller.navigationItem
        original_groups, original_provider = nav.trailingItemGroups, nav.additionalOverflowItems
        mount_actions(self.controller, self.owner, [find, more])
        self.assertIs(nav.trailingItemGroups, original_groups)
        self.assertIs(nav.additionalOverflowItems, original_provider)
        other = NS()
        mount_actions(self.controller, other, [Button('find', 'Other document')])
        mount_actions(self.controller, self.owner, [find, more])
        self.assertEqual(nav.trailingItemGroups[0].barButtonItems, [find._ios_action_item])
        self.assertIsNot(nav.additionalOverflowItems, original_provider)
        previous = nav.trailingItemGroups
        self.controller.traitCollection.verticalBarEdge = 0
        mount_actions(self.controller, self.owner, [find, more])
        self.assertIsNot(nav.trailingItemGroups, previous)
        self.assertIsNone(nav.additionalOverflowItems)


class FormToolbarTests(TestCase):
    def test_explicit_form_actions_preserve_callbacks_and_body_actions(self):
        import toga
        primary = toga.Button('Create document', on_press=Mock())
        cancel = toga.Button('Cancel', on_press=Mock())
        erase = toga.Button('Erase all data', on_press=Mock())
        page = toga.ScrollContainer(content=toga.Box(children=[primary, erase, cancel]))
        callback = primary.on_press
        # Exercise the iOS declaration gate using real widgets; extraction occurs
        # later, when the owning native controller exists.
        with patch.object(type(page._impl), '__module__', 'toga_iOS.widgets.scrollcontainer'):
            prepare_form(page, primary='Create document', cancel='Cancel')
        self.assertEqual(page._ios_toolbar_buttons, [primary])
        self.assertEqual(page._ios_toolbar_leading, [cancel])
        self.assertTrue(page._ios_toolbar_replaces_back)
        self.assertIs(primary.on_press, callback)
        self.assertIn(erase, page.content.children)
        self.assertFalse(hasattr(erase, '_toolbar_prominent'))

    def test_declared_form_wraps_and_unwraps_when_safe_width_changes(self):
        import toga
        from mobile.platform.ios.toolbar import fit_form
        label = toga.Label('Exclusions apply only to Push; excluded destination files are kept.')
        save = toga.Button('Save settings')
        page = toga.Box(children=[label, save])
        with patch.object(type(page._impl), '__module__', 'toga_iOS.widgets.box'):
            prepare_form(page, primary='Save settings')
        app = NS(adaptive=NS(content_width=Mock(return_value=350)))
        fit_form(app, page, 'files')
        self.assertIn('\n', label.text)
        app.adaptive.content_width.return_value = 1200
        fit_form(app, page, 'files')
        self.assertEqual(label.text, label._settings_source_text)
        self.assertNotIn('\n', label.text)
        self.assertIs(page.children[0], label)

    def test_android_keeps_form_content_unchanged(self):
        import toga
        button = toga.Button('Save settings')
        page = toga.Box(children=[button])
        prepare_form(page, primary='Save settings')
        self.assertFalse(hasattr(page, '_ios_toolbar_buttons'))
        self.assertEqual(list(page.children), [button])
