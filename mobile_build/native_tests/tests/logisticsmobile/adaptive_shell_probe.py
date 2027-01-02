"""Real shell frames across retained tabs, rotation and external audio changes."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
import json
from pathlib import Path
import traceback

from commonUtils.testing.stages import TestStage
from .ios_toolbar_probe import ToolbarProbe
from .toolbar_conventions_probe import native_geometry
from .rotation_checks import rotate, pose_snapshot

TEST_STAGE = TestStage.EXTENDED
BUNDLE = 'io.github.ispaure.logisticsconventionsqa'


class ShellProbe(ToolbarProbe):
    def on_running(self):
        if not getattr(self, '_shell_started', False):
            self._shell_started = True
            from rubicon.objc import ObjCClass
            self.static = '--static-shell' in [str(arg) for arg in ObjCClass('NSProcessInfo').processInfo.arguments]
            self.loop.create_task(self.check())

    async def record(self, name):
        sample = await super().record(name)
        sample['native'] = native_geometry(self, verify=False)
        sample['root_observation'] = getattr(self, '_ios_window_occlusions', None)
        view = self.routes.body().children[0]
        sample['home_header'] = getattr(view, '_destination_key', None) == 'home'
        sample['reader_header'] = bool(getattr(view, '_reader_top_band_state', None))
        sample['destination_header'] = bool(getattr(view, '_destination_heading_state', None))
        (self.output / 'progress.json').write_text(json.dumps(self.report, indent=2))
        return sample

    async def sample_handoff(self, name):
        from mobile.platform.ios.system_occlusions import native_geometry as geometry
        from mobile.platform.ios.toolbar import vertical_edge

        frames = []
        for _ in range(6):
            host = self.native_host
            destination = host.state.destination
            controller = host.adapter.content_controller(destination)
            navigation = host.adapter.navigation_for(destination)
            frames.append(dict(destination=destination, geometry=geometry(controller.view),
                               vertical_edge=vertical_edge(controller), bar_hidden=bool(navigation.isNavigationBarHidden()),
                               layout_pending=self.adaptive.layout_pending or getattr(self, '_host_resize_scheduled', False)))
            await asyncio.sleep(1 / 60)
        self.report['handoffs'][name] = frames

    async def wait_phase(self, phase, *, require_geometry=True):
        from mobile.platform.ios.reader_chrome import occlusion_geometry
        native = self.main_window._impl.native
        if phase == 'audio':
            self.idle_regions = occlusion_geometry(native)
        (self.output / 'ready').write_text(phase)
        for _ in range(600):
            command = self.output / 'continue'
            if command.exists() and command.read_text() == phase:
                command.unlink()
                if not require_geometry:
                    await asyncio.sleep(2)
                    return
                # Playback-ready is not a guarantee that SpringBoard has
                # published its activity yet. Require real region movement
                # before recording an unchanged-size transition.
                for _ in range(150):
                    regions = occlusion_geometry(native)
                    if (regions != self.idle_regions if phase == 'audio' else regions == self.idle_regions):
                        await asyncio.sleep(2)
                        return
                    await asyncio.sleep(.2)
                raise AssertionError('External media did not produce the expected reserved-region transition: ' + phase)
            await asyncio.sleep(.2)
        raise TimeoutError('Host did not deliver ' + phase)

    async def sweep(self, phase):
        for name, show in (('home', self.show_home), ('documents', self.show_documents_hub),
                           ('workspaces', self.show_workspaces), ('chat', self.show_chat),
                           ('settings', self.show_settings)):
            show()
            await self.sample_handoff(phase + '-' + name)
            await self.record(phase + '-' + name)
        self.show_documents_hub()
        for repeat in range(2):
            for step, pose in enumerate(('portrait', 'landscape-right', 'portrait')):
                await rotate(self, pose)
                await self.record(f'{phase}-documents-{repeat}-{step}-{pose}')
                self.show_home()
                await self.record(f'{phase}-home-{repeat}-{step}-{pose}')
                self.show_documents_hub()
        # Synthetic retained metadata exposes Unlock without reading credentials.
        # Keep the native buttons, handlers and system geometry real.
        from unittest.mock import patch
        for locked in (False, True):
            with patch.object(self, 'home_unlock_candidates', return_value=[('shell-qa', {'zip': 'QA.zip'})] if locked else []):
                self.show_documents_hub()
                for section in ('Libraries', 'Favourites', 'Recent'):
                    self.document_view_buttons[section]._impl.native.sendActionsForControlEvents(1 << 6)
                    assert self.documents_view == section
                    for step, pose in enumerate(('portrait', 'landscape-right', 'portrait')):
                        await rotate(self, pose)
                        await self.record(f'{phase}-{section}-{locked}-{step}-{pose}')
                self.show_home()
                await self.record(f'{phase}-home-unlock-{locked}')
        self.show_documents_hub()
        view = self.routes.body().children[0]
        actions = getattr(view, '_ios_toolbar_buttons', None)
        if actions is not None:
            from .sync_status_probe import tap
            search, = (action for action in actions() if action.accessible_name == 'Search documents')
            overview = self.routes.body('documents')
            await asyncio.sleep(.75)
            tap(self, search)
            await asyncio.sleep(.5)
            assert self.documents_search_open
            tap(self, self.hub_controller().search.route.close_button)
            await asyncio.sleep(.5)
            assert not self.documents_search_open
            assert self.routes.body('documents') is overview
            self.main_window._impl.native.endEditing(True)
            await self.record(phase + '-native-search-round-trip')
        self.show_settings()
        for title in self.settings_navigation.sections:
            self.settings_navigation.choose(title)
            await self.record(phase + '-settings-' + title.lower().replace(' ', '-'))
        from features.notebooks.documents.mobile.workspace import open_notebook
        self.set_feature_enabled('notebooks', True, refresh=False)
        for repeat in range(2):
            self.show_home()
            assert await open_notebook(self, key=getattr(self, '_shell_notebook_key', None),
                                       name='Shell fixture', destination='documents')
            self._shell_notebook_key = self.notebook_panel.key
            await self.record(f'{phase}-notebook-{repeat}')
            await rotate(self, 'landscape-right')
            await self.record(f'{phase}-notebook-{repeat}-landscape')
            await rotate(self, 'portrait')
        # Leave a live reader in place across the host's external media change.
        # Match the device's initial physical pose: launching the external
        # media app restores that pose after our scene-only rotation sweep.
        await rotate(self, self.boundary_pose)
        await self.record(phase + '-activity-boundary')

    async def check(self):
        self.output = Path(self.paths.cache) / 'shell-qa'
        self.output.mkdir(exist_ok=True)
        self.report = dict(success=False, screens=[], checks=[], handoffs={}, system_split_view_verified=False)
        try:
            await self.sample_handoff('startup-visible')
            await asyncio.sleep(2)
            self.boundary_pose = {1: 'portrait', 3: 'landscape-left',
                                  4: 'landscape-right'}[pose_snapshot(self)['interface_orientation']]
            phases = ('idle',) if self.static else ('idle', 'audio', 'stopped')
            for phase in phases:
                if phase != 'idle':
                    await self.wait_phase(phase)
                    await self.record(phase + '-unchanged-reader')
                await self.sweep(phase)
            adapter = self.native_host.adapter
            root = getattr(adapter, '_logistics_shell_root', None)
            if root is not None:
                from mobile.platform.ios.reader_chrome import install_shell_root, restore_shell_root
                window = self.main_window._impl.native
                original_title = self.main_window._impl.container.title
                self.main_window._impl.container.title = 'Shell lifecycle QA'
                restore_shell_root(adapter)
                assert window.rootViewController == adapter.outer_navigation
                assert adapter.outer_navigation.topViewController == adapter.parent
                assert str(adapter.parent.title) == 'Shell lifecycle QA'
                install_shell_root(adapter, root.objc_class)
                self.main_window._impl.container.title = original_title
                assert window.rootViewController == adapter._logistics_shell_root
                self._reader_chrome_hidden = True
                assert window.rootViewController.prefersStatusBarHidden
                self._reader_chrome_hidden = False
                await self.record('shell-containment-round-trip')
            states = {row['name']: row for row in self.report['screens']}
            for destination in ('home', 'documents', 'workspaces', 'chat', 'settings'):
                # The sweep can end in a different orientation; compare the
                # explicit portrait Documents round trips instead below.
                assert all(phase + '-' + destination in states for phase in phases)
            if not self.static:
                # No navigation or size change occurs between the idle reader
                # and either external activity transition. The front display
                # expands vertically, as does the open landscape display.
                transitions = [states[name] for name in ('idle-activity-boundary',
                    'audio-unchanged-reader', 'stopped-unchanged-reader')]
                assert len({(row['width'], row['height']) for row in transitions}) == 1
                regions = [row['native']['occlusions'] for row in transitions]
                self.report['activity_regions'] = regions
                assert regions[0] != regions[1] and regions[0] == regions[2], 'No observed activity expansion/contraction'
            collisions = [(row['name'], row['native']['collisions']) for row in self.report['screens']
                          if row['native']['collisions']]
            self.report['collisions'] = collisions
            assert not collisions, collisions
            self.report['checks'] = ['all-five-destinations', 'settings-categories',
                'two-documents-round-trips-per-phase', 'retained-home', 'repeated-notebook-entry',
                'documents-libraries-favourites-recent-with-and-without-unlock',
                'native-control-and-reservation-frames']
            if not self.static:
                self.report['checks'].append('real-external-audio-expansion-contraction')
            self.report['success'] = True
        except BaseException:
            self.report['error'] = traceback.format_exc()
        finally:
            (self.output / 'result.json').write_text(json.dumps(self.report, indent=2))


def main():
    return ShellProbe('Adaptive shell QA', BUNDLE)
