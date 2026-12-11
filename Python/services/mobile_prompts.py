"""Window-scoped async decisions for Logistics mobile."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
from dataclasses import dataclass
from enum import IntEnum

import toga
from commonUtils.ui.native.keyboard import native_value
from commonUtils.ui.native.text_size import native_backend
from toga.dialogs import Dialog


class Role(IntEnum):
    DEFAULT = 0
    CANCEL = 1
    DESTRUCTIVE = 2


@dataclass(frozen=True)
class Action:
    id: str
    label: str
    role: Role = Role.DEFAULT


class _WindowPrompts:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.tasks = set()
        self.available = True

    async def run(self, render, valid):
        if not self.available:
            raise asyncio.CancelledError
        task = asyncio.current_task()
        self.tasks.add(task)
        try:
            async with self.lock:
                if self.available and valid():
                    result = await render()
                    return result if valid() else None
        finally:
            self.tasks.discard(task)

    def set_available(self, available):
        self.available = available
        if not available:
            for task in self.tasks:
                task.cancel()


def _scope(window):
    scope = vars(window).get('_logistics_prompts')
    if scope is None:
        scope = window._logistics_prompts = _WindowPrompts()
    return scope


def set_window_available(window, available):
    """Retire pending decisions on disconnect and when a host is retired."""
    if window is not None:
        _scope(window).set_available(available)


def _backend(window):
    return native_backend(window) if getattr(window, '_impl', None) is not None else ''


def _always_valid():
    return True


async def choose(window, prompt, *, render=None):
    """Return an explicit action ID or None on dismissal.

    A retained panel may render the same prompt instead of the native alert.
    Caller cancellation propagates through either renderer.
    """
    if render is None:
        async def render(request):
            return await window.dialog(request)
    return await _scope(window).run(lambda: render(prompt), prompt.valid)


async def message(window, title, body, *, severity='info', valid=_always_valid):
    """Await an OK acknowledgement or dismissal."""
    if severity not in ('info', 'error'):
        raise ValueError('Unknown prompt severity')
    if _backend(window).startswith(('toga_iOS.', 'toga_android.')):
        await choose(window, ChoicePrompt(title, body, [Action('ok', 'OK')],
                     kind=severity, valid=valid, animated=False))
    else:
        dialog = toga.ErrorDialog if severity == 'error' else toga.InfoDialog
        await _scope(window).run(lambda: window.dialog(dialog(title, body)), valid)


async def confirm(window, title, body, *, yes_no=False, destructive_label=None, valid=_always_valid):
    """Return True only for explicit approval."""
    native = _backend(window).startswith(('toga_iOS.', 'toga_android.'))
    if not destructive_label and not native:
        dialog = toga.QuestionDialog if yes_no else toga.ConfirmDialog
        return await _scope(window).run(lambda: window.dialog(dialog(title, body)), valid) is True
    approve = Action('approve', destructive_label or ('Yes' if yes_no else 'OK'),
                     Role.DESTRUCTIVE if destructive_label else Role.DEFAULT)
    decline = Action('decline', 'No' if yes_no else 'Cancel', Role.CANCEL)
    result = await choose(window, ChoicePrompt(title, body, [approve, decline], kind='confirm',
                          preferred=decline.id if destructive_label else None,
                          valid=valid, animated=False))
    return result == 'approve' or result is True


async def retry(window, title, body, *, valid=_always_valid):
    """Return True only when the user asks to try again.

    iOS and Android show Retry and Cancel. Desktop Toga dialogs have no custom
    labels, so they ask the same question with OK and Cancel.
    """
    if not _backend(window).startswith(('toga_iOS.', 'toga_android.')):
        return await _scope(window).run(
            lambda: window.dialog(toga.ConfirmDialog(title, body + '\n\nChoose OK to try again.')), valid) is True
    result = await choose(window, ChoicePrompt(
        title, body, [Action('retry', 'Retry'), Action('cancel', 'Cancel', Role.CANCEL)],
        kind='confirm', valid=valid, animated=False))
    return result == 'retry' or result is True


async def ios_presenter(window, valid=_always_valid):
    """Find a settled presenter in this UIWindow, including full-screen video."""
    from rubicon.objc import ObjCClass
    native = window._impl.native
    alert_class = ObjCClass('UIAlertController')
    for _ in range(30):
        if not valid():
            return None
        presenter = native.rootViewController
        while presenter is not None:
            if native_value(presenter.isBeingPresented) or native_value(presenter.isBeingDismissed):
                break
            following = presenter.presentedViewController
            if following is not None:
                presenter = following
            elif not presenter.isKindOfClass(alert_class) and native_value(presenter.view.window) == native:
                return presenter
            else:
                break
        await asyncio.sleep(.05)
    return None


class ChoicePrompt(Dialog):
    """Native alert data with an optional Android list presentation."""

    def __init__(self, title, message, actions, *, list_items=False, preferred=None,
                 kind='choice', valid=_always_valid, animated=True):
        self.title, self.message = title, message
        self.actions = tuple(actions)
        ids = {action.id for action in self.actions}
        if not ids or '' in ids or len(ids) != len(self.actions):
            raise ValueError('Prompt actions need unique, nonempty IDs')
        if preferred is not None and preferred not in ids:
            raise ValueError('Preferred action must be a prompt action')
        if sum(action.role == Role.CANCEL for action in self.actions) > 1:
            raise ValueError('A prompt can have one cancel action')
        if len(self.actions) > 3 and not list_items:
            raise ValueError('More than three actions require a list')
        self.list_items, self.preferred = list_items, preferred
        self.kind, self.valid, self.animated = kind, valid, animated
        self.native = None
        self._response = None

    async def _show(self, window):
        backend = _backend(window)
        if not backend.startswith(('toga_iOS.', 'toga_android.')):
            # Toga Dummy lets host checks inject symbolic action IDs.
            from toga.platform import get_factory
            future = asyncio.get_running_loop().create_future()
            get_factory().dialogs.QuestionDialog(title=self.title, message=self.message).show(window, future)
            return await future
        future = self._response = asyncio.get_running_loop().create_future()
        try:
            if backend.startswith('toga_iOS.'):
                return await self._show_ios(window, future)
            return await self._show_android(window, future)
        finally:
            # Invalidate Python callbacks before native teardown can call them.
            future.cancel()
            self._response = self.native = None

    async def _show_ios(self, window, future):
        from rubicon.objc import Block, ObjCClass, objc_id
        presenter = await ios_presenter(window, self.valid)
        if presenter is None:
            return None
        alert = self.native = ObjCClass('UIAlertController').alertControllerWithTitle(
            self.title, message=self.message, preferredStyle=1)
        alert_action = ObjCClass('UIAlertAction')
        blocks = []
        for action in self.actions:
            def selected(_sender, action=action):
                if not future.done():
                    future.set_result(action.id)
            block = Block(selected, None, objc_id)
            blocks.append(block)
            native_action = alert_action.actionWithTitle(
                action.label, style=int(action.role), handler=block)
            alert.addAction(native_action)
            if action.id == self.preferred:
                alert.preferredAction = native_action
        try:
            presenter.presentViewController(alert, animated=self.animated, completion=None)
            # UIKit action handlers run before the alert has left its presenter.
            # Keep the window slot and the callbacks until UIKit detaches it.
            while alert.presentingViewController is not None and self.valid():
                await asyncio.sleep(.02)
            return future.result() if future.done() else None
        finally:
            future.cancel()
            if alert.presentingViewController is not None and not native_value(alert.isBeingDismissed):
                alert.dismissViewControllerAnimated(self.animated, completion=None)

    async def _show_android(self, window, future):
        from android.app import AlertDialog
        from android.content import DialogInterface
        from android.graphics import Color
        from java import dynamic_proxy
        selected = None

        class Click(dynamic_proxy(DialogInterface.OnClickListener)):
            def __init__(self, ids):
                super().__init__()
                self.ids = ids

            def onClick(self, dialog, which):
                nonlocal selected
                if not future.done() and selected is None:
                    selected = self.ids[which] if which >= 0 else self.ids[0]

        class Dismiss(dynamic_proxy(DialogInterface.OnDismissListener)):
            def onDismiss(self, dialog):
                if not future.done():
                    future.set_result(selected)

        builder = AlertDialog.Builder(window.app._impl.native).setTitle(self.title)
        # Keep the pinned Toga generic alerts' explicit button modality.
        # Named decisions handle Back and outside touches as dismissal.
        if self.kind != 'choice':
            builder.setCancelable(False)
        if self.kind == 'error':
            from android import R
            builder.setIcon(R.drawable.ic_dialog_alert)
        actions = [action for action in self.actions if action.role != Role.CANCEL]
        cancel = next((action for action in self.actions if action.role == Role.CANCEL), None)
        listeners = []
        destructive = []

        def button(setter, action, which):
            listener = Click([action.id])
            listeners.append(listener)
            setter(action.label, listener)
            if action.role == Role.DESTRUCTIVE:
                destructive.append(which)

        if self.list_items:
            listener = Click([action.id for action in actions])
            listeners.append(listener)
            builder.setItems([action.label for action in actions], listener)
        else:
            builder.setMessage(self.message)
            slots = [(builder.setPositiveButton, -1), (builder.setNeutralButton, -3)] if cancel else [
                (builder.setPositiveButton, -1), (builder.setNegativeButton, -2),
                (builder.setNeutralButton, -3)]
            for (setter, which), action in zip(slots, actions):
                button(setter, action, which)
        if cancel is not None:
            button(builder.setNegativeButton, cancel, -2)

        dismissed = Dismiss()
        alert = self.native = builder.create()
        alert.setOnDismissListener(dismissed)
        try:
            alert.show()
            for which in destructive:
                alert.getButton(which).setTextColor(Color.rgb(190, 30, 45))
            if self.valid is _always_valid:
                return await future
            while not future.done() and self.valid():
                await asyncio.wait({future}, timeout=.1)
            return future.result() if future.done() else None
        finally:
            future.cancel()
            alert.setOnDismissListener(None)
            if alert.isShowing():
                alert.dismiss()
