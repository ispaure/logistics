"""External display routing must opt into real UIKit sessions, not just paint a window."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from pathlib import Path
import plistlib
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import sys
import unittest
from unittest.mock import Mock, patch

from mobile_build.build_support.scene_build import configure
from features.video.casting.mobile.admission import CastAction, CastAdmission, CastOutput
from mobile.system.external_display import ExternalComicDisplay


class ExternalSceneActivationTests(unittest.TestCase):
    def test_sibling_selection_cannot_move_the_bound_video_even_during_retirement(self):
        admission = CastAdmission()
        output = ExternalComicDisplay(NS(cast_admission=admission))
        output.allowed_host = lambda host: host.active_host
        output.reader_cover = Mock()
        output.trace_ios = output.register_ios = output.diagnose_ios = output.sync_sharing_layout = Mock()
        backend = type('Backend', (), {'__module__': 'toga_iOS.test'})
        host_type = type('Host', (), {})
        a, b = host_type(), host_type()
        for host in (a, b):
            host.active_host = True
            host._impl = backend()
            host.video_player = NS(app=host, closed=False, hidden=False, native=Mock(), allowed=Mock(return_value=True))
        scene, window, picture = object(), NS(), NS()
        window.windowScene = scene
        output.ios['assigned'] = scene, window, picture
        output.select(a)
        player = a.video_player
        token = admission.transition(player, CastOutput.DISPLAY, CastAction.ACQUIRE)
        self.assertTrue(token)
        admission.transition(player, CastOutput.DISPLAY, CastAction.PREPARE, token)
        admission.transition(player, CastOutput.DISPLAY, CastAction.ACTIVE, token)

        output.select(b)
        self.assertEqual(output.ios_video, (player.native, picture))
        b.video_player.native.set_external_display.assert_not_called()
        player.native.revoke_external_display.assert_not_called()

        a.active_host = False
        player.closed = True
        admission.retire_player(player)
        output.refresh()
        player.native.revoke_external_display.assert_called_once_with()
        b.video_player.native.set_external_display.assert_not_called()

        admission.release_player(player)
        output.refresh()
        b.video_player.native.set_external_display.assert_called_once_with(picture)

    def test_manifest_declares_external_scene_roles_and_is_repeatable(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / 'LogisticsMobile'
            folder.mkdir()
            info = folder / 'LogisticsMobile-Info.plist'
            info.write_bytes(plistlib.dumps({'CFBundleIdentifier': 'preserved',
                'NSPhotoLibraryAddUsageDescription': 'stale',
                'UIApplicationSceneManifest': {'UISceneConfigurations': {}}}))
            main = folder / 'main.m'
            main.write_text('UIApplicationMain(argc, argv, nil, @"PythonAppDelegate")')
            configure(root)
            result = plistlib.loads(info.read_bytes())
            scenes = result['UIApplicationSceneManifest']['UISceneConfigurations']
            for role in ('UIWindowSceneSessionRoleExternalDisplayNonInteractive', 'UIWindowSceneSessionRoleExternalDisplay'):
                self.assertEqual(scenes[role][0]['UISceneDelegateClassName'], 'LogisticsSceneDelegate')
                self.assertEqual(scenes[role][0]['UISceneClassName'], 'UIWindowScene')
            self.assertEqual(result['CFBundleIdentifier'], 'preserved')
            # Notebook photos and the outer-display cover need the camera; nothing saves to Photos.
            self.assertIn('notebooks', result['NSCameraUsageDescription'])
            self.assertNotIn('NSPhotoLibraryAddUsageDescription', result)
            configure(root)
            self.assertEqual(plistlib.loads(info.read_bytes()), result)
            self.assertEqual(main.read_text().count('#import "../Support/ScrollingTitle.m"'), 1)
            self.assertTrue((root / 'Support/ScrollingTitle.m').is_file())
            self.assertEqual(main.read_text().count('#import "../Support/NotebookPhotoPicker.m"'), 1)
            self.assertTrue((root / 'Support/NotebookPhotoPicker.m').is_file())

    def test_ios27_registers_once_and_releases_previous_controller(self):
        delegate = object()
        output = ExternalComicDisplay(NS(external_scene_delegate=delegate))
        accessory, configuration = Mock(), Mock()
        factory = Mock()
        factory.alloc.return_value.initWithName.return_value = configuration
        def cls(name):
            return accessory if name == 'UISceneAccessory' else factory
        controller = Mock()
        host = NS(main_window=NS(_impl=NS(native=NS(rootViewController=controller))))
        with patch.dict(sys.modules, {'rubicon.objc': NS(ObjCClass=cls)}):
            output.register_ios(host)
            first = controller.registerSceneAccessory.return_value
            output.register_ios(host)
            controller.registerSceneAccessory.assert_called_once()
            self.assertIs(configuration.delegateClass, delegate)
            factory.alloc.return_value.initWithName.assert_called_with('Logistics comic display',
                sessionRole='UIWindowSceneSessionRoleExternalDisplayNonInteractive')
            other = Mock()
            host.main_window._impl.native.rootViewController = other
            output.register_ios(host)
            controller.unregisterSceneAccessory.assert_called_once_with(first)
            output.dispose()
            other.unregisterSceneAccessory.assert_called_once()
            self.assertIsNone(output.ios_registration)

    def test_older_ios_does_not_require_accessory_class(self):
        output = ExternalComicDisplay(NS())
        with patch.dict(sys.modules, {'rubicon.objc': NS(ObjCClass=Mock(side_effect=NameError))}):
            self.assertIsNone(output.register_ios_controller(NS()))
        self.assertIsNone(output.ios_registration)
