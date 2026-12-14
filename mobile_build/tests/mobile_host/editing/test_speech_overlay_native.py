"""Native popup dismissal contracts, exercised without mobile runtimes."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, NonCallableMagicMock, patch

from mobile.reading.speech_overlay import SpeechOverlay


class NativeSpeechOverlayTests(TestCase):
    def overlay(self):
        panel = SimpleNamespace(_impl=SimpleNamespace(), overlay_height=212,
                                refresh=MagicMock(), hide=MagicMock())
        overlay = SpeechOverlay(panel, None, None)
        panel.hide.side_effect = overlay.close
        return overlay

    def test_android_outside_dismissal_detaches_content_and_listener(self):
        overlay = self.overlay()
        container = MagicMock()
        container.scale_in.side_effect = lambda value: value
        popup_type = MagicMock()
        popup = popup_type.return_value
        context = MagicMock()
        context.getResources().getDisplayMetrics().widthPixels = 400
        owner = SimpleNamespace(_impl=SimpleNamespace(native=MagicMock()))
        owner._impl.native.getContext.return_value = context
        modules = {
            'android.graphics.drawable': SimpleNamespace(ColorDrawable=MagicMock()),
            'android.view': SimpleNamespace(Gravity=SimpleNamespace(TOP=1, END=2)),
            'android.widget': SimpleNamespace(FrameLayout=MagicMock(), PopupWindow=popup_type),
            'android.util': SimpleNamespace(TypedValue=lambda: SimpleNamespace(data=0)),
            'toga_android.container': SimpleNamespace(Container=lambda: container),
            'java': SimpleNamespace(dynamic_proxy=lambda interface: object),
        }
        with patch.dict('sys.modules', modules):
            overlay.android(owner)
        self.assertTrue(popup_type.call_args.args[-1])  # Focusable for outside/Back dismissal.
        popup.setOutsideTouchable.assert_called_once_with(True)
        listener = popup.setOnDismissListener.call_args.args[0]
        listener.onDismiss()
        overlay.panel.hide.assert_called_once()
        popup.setOnDismissListener.assert_called_with(None)
        container.clear_content.assert_called_once()
        self.assertIsNone(overlay.popup)
        self.assertIsNone(overlay.container)
        overlay.close()  # Reader teardown after native dismissal is harmless.
        popup.dismiss.assert_called_once()

    def test_ios_observes_only_outside_taps_and_removes_observer(self):
        overlay = self.overlay()
        overlay.dim = True
        overlay.edge_panel = True
        overlay.full_height = True
        overlay.owner = SimpleNamespace(_impl=SimpleNamespace(native=MagicMock()))
        from toga.style import Pack
        def insets(top, left, bottom, right):
            return SimpleNamespace(top=top, left=left, bottom=bottom, right=right)
        overlay.panel._impl = type('ApplePanel', (), {'__module__': 'toga_iOS.widgets.box'})()
        overlay.panel.style = Pack(margin_bottom=12)
        scroll = SimpleNamespace(contentInset=insets(0, 0, 0, 0),
                                 verticalScrollIndicatorInsets=insets(0, 0, 0, 0))
        overlay.panel._bottom_scrolls = (SimpleNamespace(_impl=SimpleNamespace(native=scroll)),)

        class NSObject:
            def __init_subclass__(cls, **kwargs):
                super().__init_subclass__()

            @classmethod
            def alloc(cls):
                return cls()

            def init(self):
                return self

        gesture_type = MagicMock()
        gesture = gesture_type.alloc.return_value.initWithTarget.return_value
        native = NonCallableMagicMock()
        container = SimpleNamespace(native=native, content=None)
        window = MagicMock()
        window.bounds.size.width = 400
        window.bounds.size.height = 800
        window.safeAreaInsets.bottom = 20
        window.safeAreaInsets.left = window.safeAreaInsets.right = window.safeAreaInsets.top = 0
        app = SimpleNamespace(main_window=SimpleNamespace(_impl=SimpleNamespace(native=window)))
        modules = {
            'rubicon.objc': SimpleNamespace(
                ObjCClass=lambda name: NSObject if name == 'NSObject' else gesture_type if name == 'UITapGestureRecognizer' else MagicMock(),
                ObjCProtocol=lambda name: name, objc_method=lambda method: method,
                SEL=lambda name: name, CGRect=lambda origin, size: (origin, size), UIEdgeInsets=insets),
            'toga_iOS.container': SimpleNamespace(Container=lambda **kwargs: container),
        }
        with patch.dict('sys.modules', modules), patch('mobile.reading.speech_overlay._apple_dismissal', None), \
                patch('mobile.platform.ios.reader_chrome.occlusion_geometry', return_value=[]):
            overlay.apple(app)
            self.assertEqual(native.layer.cornerRadius, 16)
            self.assertTrue(native.clipsToBounds)
            self.assertEqual(native.frame, ((80.0, 0.0), (320, 800.0)))
            self.assertEqual(overlay.panel.style.margin_bottom, 0)
            self.assertEqual(scroll.contentInset.bottom, 32)
            delegate = overlay.dismissal
            backdrop = overlay.backdrop
            self.assertIsNotNone(backdrop)
            self.assertTrue(native.accessibilityViewIsModal)
            child = SimpleNamespace(superview=native)
            outside = SimpleNamespace(superview=None)
            self.assertFalse(delegate.gestureRecognizer_shouldReceiveTouch_(gesture, SimpleNamespace(view=child)))
            self.assertTrue(delegate.gestureRecognizer_shouldReceiveTouch_(gesture, SimpleNamespace(view=outside)))
            overlay.anchor = SimpleNamespace(_impl=SimpleNamespace(native=outside))
            self.assertFalse(delegate.gestureRecognizer_shouldReceiveTouch_(gesture, SimpleNamespace(view=outside)))
            overlay.anchor = None
            self.assertTrue(gesture.cancelsTouchesInView)
            window.addGestureRecognizer.assert_called_once_with(gesture)
            delegate.outsideTap_(gesture)
            overlay.panel.hide.assert_called_once()
            window.removeGestureRecognizer.assert_called_once_with(gesture)
            native.removeFromSuperview.assert_called_once()
            backdrop.removeFromSuperview.assert_called_once()
            self.assertIsNone(overlay.backdrop)
            self.assertIsNone(delegate.overlay)
            self.assertIsNone(overlay.container)
            self.assertEqual(scroll.contentInset.bottom, 12)
            delegate.outsideTap_(gesture)  # No stale callback after teardown.
            overlay.panel.hide.assert_called_once()

    def test_android_modal_drawer_dims_window_and_restores_on_dismiss(self):
        from mobile.ui.palette import argb
        overlay = self.overlay()
        overlay.dim = True
        container = MagicMock()
        container.scale_in.side_effect = lambda value: value
        context = MagicMock()
        context.getResources().getDisplayMetrics().widthPixels = 400
        owner = SimpleNamespace(_impl=SimpleNamespace(native=MagicMock()))
        owner._impl.native.getContext.return_value = context
        root = MagicMock()
        params = SimpleNamespace(flags=0, dimAmount=0)
        root.getRootView().getLayoutParams.return_value = params
        edge = MagicMock()
        modules = {
            'android.graphics.drawable': SimpleNamespace(ColorDrawable=MagicMock(), GradientDrawable=lambda: edge),
            'android.view': SimpleNamespace(Gravity=SimpleNamespace(TOP=1, END=2),
                WindowManager=SimpleNamespace(LayoutParams=SimpleNamespace(FLAG_DIM_BEHIND=2))),
            'android.widget': SimpleNamespace(FrameLayout=lambda context: root, PopupWindow=MagicMock()),
            'android.util': SimpleNamespace(TypedValue=lambda: SimpleNamespace(data=0)),
            'toga_android.container': SimpleNamespace(Container=lambda: container),
            'java': SimpleNamespace(dynamic_proxy=lambda interface: object),
        }
        with patch.dict('sys.modules', modules), patch('mobile.ui.palette.eink_enabled', return_value=True):
            overlay.android(owner)
        root.setForeground.assert_called_once_with(edge)
        edge.setStroke.assert_called_once_with(1, argb('#000000'))
        overlay.popup.setElevation.assert_called_once_with(0)
        self.assertEqual(params.flags, 2)
        self.assertEqual(params.dimAmount, .35)
        context.getSystemService('window').updateViewLayout.assert_called_once_with(root.getRootView(), params)
        overlay.close()
        self.assertIsNone(overlay.popup)
