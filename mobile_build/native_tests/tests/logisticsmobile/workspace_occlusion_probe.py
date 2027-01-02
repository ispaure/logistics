"""Retained folder bars across real Island changes and library dismissal."""

import asyncio
import json
from pathlib import Path
import traceback

from commonUtils.testing.stages import TestStage
from .adaptive_shell_probe import ShellProbe
from .rotation_checks import rotate

TEST_STAGE = TestStage.REGRESSION


class WorkspaceOcclusionProbe(ShellProbe):
    async def check(self):
        self.output = Path(self.paths.cache) / 'shell-qa'
        self.output.mkdir(exist_ok=True)
        self.report = dict(success=False, screens=[], checks=[])
        try:
            for _ in range(400):
                if not getattr(self, '_startup_in_progress', False):
                    break
                await asyncio.sleep(.1)
            from services.documents.collection_drive import collection_path
            root = collection_path(self.private_root)
            (root / 'Island fixture/Movies').mkdir(parents=True, exist_ok=True)
            for index in range(6):
                (root / f'Island fixture/Movies/Fixture {index}.txt').write_text('Fixture')
            from mobile.ui.appearance.theme import configure_android_eink
            from services.skins.profile import CONTRAST, SIMULATE

            self.preferences.save(**{CONTRAST: 'high-contrast', SIMULATE: 'true'})
            configure_android_eink(self)
            self.refresh_native_theme()
            await rotate(self, 'portrait', settle=.6)
            self.show_workspaces()
            await self.show_files(location=('Local files', 'Island fixture/Movies'))
            await self.record('folder-idle')
            browser = self.file_browser
            names = [entry.label for entry in browser.entries]
            for phase in ('audio', 'stopped'):
                await self.wait_phase(phase, require_geometry=False)
                await rotate(self, 'portrait', settle=.6)
                await self.record('folder-' + phase)
                assert self.file_browser is browser
                assert [entry.label for entry in browser.entries] == names
            samples = self.report['screens'][:3]
            assert len({(row['width'], row['height']) for row in samples}) == 1
            regions = [row['native']['occlusions'] for row in samples]
            assert regions[0] == regions[2], regions
            assert not [row for row in samples if row['native']['collisions']], samples
            outlines = [row['ink_status'] for row in samples]
            assert outlines[0]['expected'] and outlines[0]['painted'] == outlines[0]['expected'], outlines
            assert outlines[1]['painted'] == outlines[1]['expected'], outlines
            if regions[1] != regions[0]:
                assert outlines[1]['painted'] != outlines[0]['painted'], outlines
            assert outlines[2] == outlines[0], outlines
            await rotate(self, 'landscape-right', settle=.6)
            await self.record('folder-landscape-high-contrast')
            self.preferences.save(**{CONTRAST: 'standard'})
            configure_android_eink(self)
            self.refresh_native_theme()
            await asyncio.sleep(.4)
            await self.record('folder-landscape-standard')
            contrast, standard = self.report['screens'][-2:]
            assert contrast['list_geometry']['frame'] == standard['list_geometry']['frame'], (contrast, standard)
            assert contrast['list_geometry']['outline'] == 1 and contrast['list_geometry']['radius'] == 16, contrast
            assert standard['list_geometry']['outline'] == 0, standard
            assert any({'Search this folder', 'Show tiles'} <= set(group['labels'])
                       and group['frame'][0] > contrast['width'] - 84
                       and group['frame'][3] > group['frame'][2]
                       for group in contrast['visible_control_groups']), contrast
            assert 'Back' in contrast['leading'], contrast
            self.preferences.save(**{CONTRAST: 'high-contrast'})
            configure_android_eink(self)
            for style in (2, 1):
                self.main_window._impl.native.overrideUserInterfaceStyle = style
                await asyncio.sleep(.4)
                await self.record(f'folder-palette-{style}')
                ink = '#ffffff' if style == 2 else '#000000'
                assert self.report['screens'][-1]['outline_colors'] == {name: ink for name in ('status', 'tabs', 'list')}
            self.main_window._impl.native.overrideUserInterfaceStyle = 0
            self.show_documents_hub()
            from commonUtils.runtime.resources.local import LocalFiles
            hub = self.hub_controller()
            await hub.browse_document_library('Local files', provider=LocalFiles(root),
                folder='Island fixture', title='Island fixture')
            drawer = self.adaptive.browsers['documents']
            assert hub._document_collection_navigation.parent is drawer.library_sidebar
            await self.record('library-open')
            back, = drawer.library_toolbar_leading()
            tools = drawer.library_toolbar_buttons()
            back._impl.native.sendActionsForControlEvents(1 << 6)
            await asyncio.sleep(.4)
            assert hub.visible_library_drawer() is None
            actions = self.routes.roots['documents'].children[0]._ios_toolbar_buttons()
            assert back not in actions and not any(tool in actions for tool in tools)
            assert {button.accessible_name for button in actions} >= {'New document', 'Search documents'}
            await self.record('library-closed')
            assert not self.report['screens'][-1]['native']['collisions']
            self.report['checks'] = ['portrait-status-outline', 'retained-workspace-folder-actions',
                                     'stable-skin-layout', 'native-library-back-restores-documents-actions']
            self.report['activity_changed_geometry'] = regions[0] != regions[1]
            self.report['success'] = True
        except BaseException:
            self.report['error'] = traceback.format_exc()
        finally:
            (self.output / 'result.json').write_text(json.dumps(self.report, indent=2))

    async def record(self, name):
        from ctypes import byref, c_double
        from rubicon.objc import ObjCClass
        from mobile.platform.ios.ink_controls import status_frames, status_regions
        from mobile.platform.ios.toolbar import vertical_edge

        sample = await super().record(name)
        window = self.main_window._impl.native
        adapter = self.native_host.adapter
        bounds = window.bounds.size
        regions = status_regions(window)
        expected = status_frames(regions, bounds.width, bounds.height, vertical_edge(adapter.controller))
        painted = []
        outlines = {}

        def border_color(view):
            if not view.layer.borderWidth or not view.layer.borderColor:
                return None
            color = ObjCClass('UIColor').colorWithCGColor(view.layer.borderColor)
            r, g, b, a = (c_double() for _ in range(4))
            assert color.getRed(byref(r), green=byref(g), blue=byref(b), alpha=byref(a))
            return '#' + ''.join(f'{round(channel.value * 255):02x}' for channel in (r, g, b))

        for view in getattr(adapter, '_ink_status_backings', ()):
            if view.isHidden():
                continue
            frame = view.convertRect(view.bounds, toView=window)
            painted.append((float(frame.origin.x), float(frame.origin.y),
                            float(frame.size.width), float(frame.size.height)))
            outlines['status'] = border_color(view)
        def rounded(frames):
            return [tuple(round(value, 2) for value in frame) for frame in frames]
        system = window.windowScene.statusBarManager.statusBarFrame
        status_bar = (float(system.origin.x), float(system.origin.y), float(system.size.width), float(system.size.height))
        sample['ink_status'] = dict(regions=regions, status_bar=status_bar,
                                    expected=rounded(expected), painted=rounded(painted))
        browser = self.file_browser
        if name.startswith('folder-') and browser is not None:
            table = browser.native_list._impl.native
            frame = table.convertRect(table.bounds, toView=window)
            sample['list_geometry'] = dict(
                frame=rounded([(frame.origin.x, frame.origin.y, frame.size.width, frame.size.height)])[0],
                outline=float(table.layer.borderWidth), radius=float(table.layer.cornerRadius))
            if table.layer.borderWidth:
                outlines['list'] = border_color(table)
        rail = adapter.destination_rail
        if rail is not None and not rail.view.isHidden() and rail.view.layer.borderWidth:
            outlines['tabs'] = border_color(rail.view)
        sample['outline_colors'] = outlines
        (self.output / 'progress.json').write_text(json.dumps(self.report, indent=2))
        return sample


def main():
    return WorkspaceOcclusionProbe('Workspace Island QA', 'io.github.ispaure.logisticsconventionsqa')
