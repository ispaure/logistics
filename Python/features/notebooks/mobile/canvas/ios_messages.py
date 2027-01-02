"""Deliver WKWebView canvas commands without routing their payload through navigation."""

from functools import cache

from commonUtils.ui.native.keyboard import native_value

_NAME = 'logisticsNotebook'


@cache
def _handler_type():
    from rubicon.objc import ObjCClass, objc_method, objc_property

    class LogisticsNotebookMessages(ObjCClass('NSObject')):
        receive = objc_property(object)

        @objc_method
        def userContentController_didReceiveScriptMessage_(self, controller, message) -> None:
            receive = self.receive
            if receive is not None:
                receive(message)

    return LogisticsNotebookMessages


def attach(web, navigate):
    native = web._impl.native
    configuration = native_value(native.configuration)
    controller = native_value(configuration.userContentController)
    handler = _handler_type().alloc().init()

    def receive(message):
        source = native_value(message.webView)
        frame = native_value(message.frameInfo)
        if source is not None and source.ptr == native.ptr and native_value(frame.isMainFrame):
            navigate(web, str(native_value(message.body)))

    handler.receive = receive
    controller.addScriptMessageHandler(handler, name=_NAME)

    def detach():
        handler.receive = None
        controller.removeScriptMessageHandlerForName(_NAME)

    return detach
