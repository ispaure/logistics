"""Native document decisions use explicit destructive and cancel actions."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import asyncio
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock, patch

from services.documents.authoring.document_dialogs import DocumentDialog
from services.mobile_prompts import Action, ChoicePrompt, choose, confirm, ios_presenter, message, set_window_available


def two_choice_prompt():
    """A prompt with two non-destructive choices and no cancel button."""
    return ChoicePrompt('Open folder', 'Open this folder as a Notes Library, or browse its files.',
                        [Action('notes', 'Open as Notes Library'), Action('files', 'Browse Files')])


class ApplePresenter:
    def __init__(self, native_window, *, alert=False):
        self.view = NS(window=native_window)
        self.isBeingPresented = self.isBeingDismissed = False
        self.presentedViewController = None
        self.presentingViewController = None
        self.is_alert = alert
        self.actions = []
        self.presentViewController = Mock(side_effect=self.present)
        self.dismissViewControllerAnimated = Mock(side_effect=self.detach)

    def isKindOfClass(self, cls):
        return self.is_alert

    def present(self, alert, **options):
        self.presentedViewController = alert
        alert.presentingViewController = self

    def detach(self, *args, **options):
        self.presentingViewController.presentedViewController = None
        self.presentingViewController = None

    def addAction(self, action):
        self.actions.append(action)


def apple_window(*, secondary=False):
    base = type('Window', (), {'__module__': 'toga_iOS.window'})
    backend = type('SceneBackend', (base,), {}) if secondary else base
    native = NS()
    native.rootViewController = ApplePresenter(native)
    window = NS(_impl=backend())
    window._impl.native = native
    window.dialog = lambda dialog: dialog._show(window)
    return window, native.rootViewController


def apple_api(native):
    controller = NS(alertControllerWithTitle=lambda *args, **kwargs: ApplePresenter(native, alert=True))
    actions = NS(actionWithTitle=lambda title, **kwargs: NS(title=title, **kwargs))
    return {'rubicon.objc': NS(ObjCClass=lambda name: controller if name == 'UIAlertController' else actions,
                             Block=lambda callback, *args: callback, objc_id=object)}


class DocumentDialogTests(IsolatedAsyncioTestCase):
    async def test_apple_save_discard_cancel_and_delete_have_native_roles(self):
        for delete in (False, True):
            window, presenter = apple_window(secondary=True)
            with patch.dict('sys.modules', apple_api(window._impl.native)):
                dialog = DocumentDialog('Title', 'Message', delete=delete)
                task = asyncio.create_task(choose(window, dialog))
                await asyncio.sleep(0)
                alert = dialog.native
                expected = [('Delete', 2), ('Cancel', 1)] if delete else [
                    ('Save', 0), ('Quit without saving', 2), ('Cancel', 1)]
                self.assertEqual([(action.title, action.style) for action in alert.actions], expected)
                self.assertIs(alert.preferredAction, alert.actions[-1])
                presenter.presentViewController.assert_called_once_with(alert, animated=True, completion=None)
                alert.actions[0].handler(None)
                alert.actions[-1].handler(None)
                self.assertFalse(task.done(), 'The alert has yet to dismiss')
                alert.detach()
                self.assertEqual(await task, 'delete' if delete else 'save')
                self.assertIsNone(dialog.native)

    async def test_android_buttons_distinguish_browse_cancel_and_system_dismiss(self):
        for library, choice in ((False, 'save'), (False, 'discard'), (False, 'cancel'), (False, None),
                                (True, 'notes'), (True, 'files'), (True, None), (True, 'interrupt')):
            with self.subTest(library=library, choice=choice):
                backend = type('Window', (), {'__module__': 'toga_android.window'})
                builder, native = Mock(), Mock()
                builder.setTitle.return_value = builder
                builder.create.return_value = native
                native.isShowing.return_value = True
                modules = {
                    'android.app': NS(AlertDialog=NS(Builder=Mock(return_value=builder))),
                    'android.content': NS(DialogInterface=NS(OnClickListener=object, OnDismissListener=object)),
                    'java': NS(dynamic_proxy=lambda interface: object),
                    'android.graphics': NS(Color=NS(rgb=lambda *args: 123)),
                }
                window = NS(_impl=backend(), app=NS(_impl=NS(native=object())))
                window.dialog = lambda dialog: dialog._show(window)
                with patch.dict('sys.modules', modules):
                    dialog = two_choice_prompt() if library else DocumentDialog('Title', 'Message')
                    task = asyncio.create_task(choose(window, dialog))
                    await asyncio.sleep(0)
                    self.assertEqual(builder.setPositiveButton.call_args.args[0], 'Open as Notes Library' if library else 'Save')
                    self.assertEqual(builder.setNegativeButton.call_args.args[0], 'Browse Files' if library else 'Cancel')
                    if not library:
                        self.assertEqual(builder.setNeutralButton.call_args.args[0], 'Quit without saving')
                    dismiss = native.setOnDismissListener.call_args.args[0]
                    positive = builder.setPositiveButton.call_args.args[1]
                    if choice == 'interrupt':
                        task.cancel()
                        with self.assertRaises(asyncio.CancelledError):
                            await task
                        native.dismiss.assert_called_once_with()
                    else:
                        if choice is not None:
                            setter = (builder.setPositiveButton if choice in ('save', 'notes') else
                                      builder.setNeutralButton if choice == 'discard' else builder.setNegativeButton)
                            setter.call_args.args[1].onClick(native, -1)
                            await asyncio.sleep(0)
                            self.assertFalse(task.done())
                        native.isShowing.return_value = False
                        dismiss.onDismiss(native)
                        self.assertEqual(await task, choice)
                    self.assertIsNone(dialog.native)
                    positive.onClick(native, -1)
                    dismiss.onDismiss(native)
                    native.setOnDismissListener.assert_called_with(None)

    async def test_waits_for_dismissing_alert_and_retires_only_its_window(self):
        first_window, root = apple_window()
        second_window, second_root = apple_window(secondary=True)
        with patch.dict('sys.modules', apple_api(first_window._impl.native)):
            first = DocumentDialog('First', 'Body')
            second = two_choice_prompt()
            other = two_choice_prompt()
            initial = asyncio.create_task(choose(first_window, first))
            await asyncio.sleep(0)
            alert = first.native
            def dismiss(*args, **options):
                alert.isBeingDismissed = True
            alert.dismissViewControllerAnimated.side_effect = dismiss
            waiting = asyncio.create_task(choose(first_window, second))
            independent = asyncio.create_task(choose(second_window, other))
            initial.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await initial
            alert.actions[0].handler(None)
            self.assertIsNone(second.native)
            self.assertIs(second_root.presentedViewController, other.native)
            alert.detach()
            for _ in range(10):
                if second.native is not None:
                    break
                await asyncio.sleep(.02)
            self.assertIsNotNone(second.native)
            self.assertIs(root.presentedViewController, second.native)
            set_window_available(first_window, False)
            with self.assertRaises(asyncio.CancelledError):
                await waiting
            other.native.detach()
            self.assertIsNone(await independent)
            self.assertIsNone(root.presentedViewController)
            with self.assertRaises(asyncio.CancelledError):
                await choose(first_window, two_choice_prompt())

    async def test_message_waits_for_acknowledgement_and_confirmation_is_explicit(self):
        window = NS(dialog=AsyncMock())
        acknowledged = asyncio.Event()
        async def on_show(dialog):
            await acknowledged.wait()
        window.dialog.side_effect = on_show
        task = asyncio.create_task(message(window, 'Title', 'Body', severity='error'))
        await asyncio.sleep(0)
        self.assertFalse(task.done())
        acknowledged.set()
        await task
        window.dialog.side_effect = [False, None, True]
        for expected in (False, False, True):
            self.assertIs(await confirm(window, 'Title', 'Body'), expected)

    async def test_full_screen_video_and_menu_handoff_use_the_originating_window(self):
        window, root = apple_window(secondary=True)
        native = window._impl.native
        video = ApplePresenter(native)
        menu = ApplePresenter(native, alert=True)
        root.present(video)
        video.present(menu)
        with patch.dict('sys.modules', apple_api(native)):
            share_lookup = asyncio.create_task(ios_presenter(window))
            await asyncio.sleep(0)
            self.assertFalse(share_lookup.done())
            menu.detach()
            self.assertIs(await share_lookup, video)

            valid = True
            task = asyncio.create_task(confirm(window, 'Approve Bluetooth audio?', 'Body', valid=lambda: valid))
            await asyncio.sleep(0)
            alert = video.presentedViewController
            self.assertEqual([(action.title, action.style) for action in alert.actions],
                             [('OK', 0), ('Cancel', 1)])
            alert.actions[0].handler(None)
            valid = False
            self.assertFalse(await task)
            self.assertIsNone(video.presentedViewController)
            alert.actions[0].handler(None)


class DocumentCloseLifetimeTests(TestCase):
    def test_cancelled_dialog_releases_close_guard_so_document_can_retry(self):
        from mobile.reading.reader_lifecycle import ReaderLifecycle
        from unittest.mock import AsyncMock
        async def exercise():
            app = NS(active_host=True, workspace=NS(sessions={'doc': object()}, token=lambda key: (key, 0),
                accepts=lambda token: token == ('doc', 0)),
                     main_window=NS(dialog=AsyncMock(side_effect=asyncio.CancelledError)),
                     loop=asyncio.get_running_loop(), _reader_closing={'doc'})
            ReaderLifecycle.document_close_dialog(app, 'doc', 'Draft', Mock(), Mock())
            with self.assertRaises(asyncio.CancelledError):
                await app._document_close_tasks['doc']
            self.assertFalse(app._document_close_tasks)
            self.assertNotIn('doc', app._reader_closing)
        asyncio.run(exercise())
