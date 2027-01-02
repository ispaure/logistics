"""Bounded checks for content rendered by the actual native WebView."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
import json
import os
import sys
import time

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
TRANSFER_DIAGNOSTIC_DELAY = 15


def signal_ios_webview_stall(expected):
    if sys.platform == 'ios':
        print('LOGISTICS_NATIVE_WEBVIEW_STALL=' + json.dumps(dict(
            pid=os.getpid(), expected=expected[:40], sent_ns=time.time_ns())), flush=True)


def signal_transfer_stall(surface):
    """Keep host diagnostics when bounded app recovery rescues the screen."""
    if (sys.platform == 'ios' and not getattr(surface, 'injected_renderer_stall', False)
            and not getattr(surface, '_native_stall_capture_sent', False)):
        surface._native_stall_capture_sent = True
        signal_ios_webview_stall('Transfer details')


async def transfer_evaluate(view, script, *, timeout=1):
    """A retired renderer cannot hold the recovery-aware native driver open."""
    task = asyncio.ensure_future(view.evaluate_javascript(script))
    try:
        done, _ = await asyncio.wait((task,), timeout=timeout)
        return (True, task.result()) if done else (False, None)
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


def verify_native_transfer_fallback(surface):
    """Require attached native widgets containing the acknowledged model."""
    from commonUtils.ui.native.keyboard import native_value
    fallback = surface.native_fallback
    assert not surface.closed and fallback is not None and fallback.parent is surface
    assert surface.ready and surface.pending is None and surface.revision > 0
    assert surface.delivered_revision == surface.revision, 'Native transfer model was not acknowledged'
    assert fallback.surface is surface, 'Retired native transfer controls'
    impl = fallback._impl
    platform = next((base.__module__ for base in type(impl).__mro__
        if base.__module__.startswith(('toga_iOS.', 'toga_android.'))), '')
    native = impl.native
    if platform.startswith('toga_iOS.'):
        assert native_value(native.window) is not None, 'Native transfer view is detached'
        bounds = native_value(native.bounds)
        assert bounds.size.width > 0 and bounds.size.height > 0, 'Native transfer view has no layout'
        node = native
        for _ in range(12):
            if node is None:
                break
            assert not node.isHidden() and float(native_value(node.alpha)) > 0, 'Native transfer view is hidden'
            node = native_value(node.superview)
        def text(widget):
            value = str(native_value(widget._impl.native.text) or '')
            # Toga iOS 0.5.7 encodes an empty UILabel as exactly U+200B to
            # preserve intrinsic size; its own get_text decodes this sentinel.
            return '' if value == '\u200b' else value
    elif platform.startswith('toga_android.'):
        assert native.isAttachedToWindow(), 'Native transfer view is detached'
        assert int(native.getVisibility()) == 0 and native.isShown(), 'Native transfer view is hidden'
        assert native.getWidth() > 0 and native.getHeight() > 0, 'Native transfer view has no layout'
        def text(widget):
            value = widget._impl.native.getText()
            # Chaquopy converts TextView String values to Python str; other
            # CharSequence implementations retain their Java proxy.
            return value if isinstance(value, str) else str(value.toString())
    else:
        raise AssertionError('Transfer fallback requires actual iOS or Android widgets')
    model = surface.model
    if model.get('mode') == 'overview':
        phase = model.get('phase')
        active = model.get('busy') or phase in ('failed', 'conflict', 'cancelled')
        assert (fallback.active_card is not None) == bool(active)
        assert fallback.history in fallback.body.children
        assert fallback.card not in fallback.body.children
        return dict(renderer='native', mode='overview', revision=surface.revision,
                    recoveries=surface.recovery_count)
    assert text(fallback.title), 'Native transfer title is missing'
    buttons = {getattr(button, '_settings_source_text', button.text): button
               for button in fallback.buttons.children}
    if model.get('mode') == 'progress':
        from features.rclone.transfers.mobile.transfer_captions import progress_fields, progress_status
        phase = model.get('phase', 'idle')
        notice = progress_status(model)
        assert getattr(fallback.status, '_settings_source_text', text(fallback.status)) == notice
        assert text(fallback.status) == fallback.status.text, 'Native transfer status was not drawn'
        expected = progress_fields(model) if phase != 'idle' else ()
        actual = [[cell.children for cell in row.children] for row in fallback.fields.children]
        assert [len(row) for row in actual] == [len(row) for row in expected], 'Native transfer fields are missing'
        for controls, fields in zip(actual, expected):
            for (label, value), (name, detail) in zip(controls, fields):
                assert getattr(label, '_settings_source_text', text(label)) == name and text(label) == label.text
                assert getattr(value, '_settings_source_text', text(value)) == detail and text(value) == value.text, (
                    f'Native transfer field {name} is stale')
        if phase != 'idle' and model.get('percentage') is not None:
            assert text(fallback.amount) == f"{model['percentage']:.0f}%", 'Native progress percentage is stale'
        if phase == 'idle':
            assert 'Continue browsing' not in buttons
        else:
            assert 'Continue browsing' in buttons and buttons['Continue browsing'].enabled
        if model.get('busy'):
            assert 'Stop transfer' in buttons
            assert buttons['Stop transfer'].enabled == (model.get('phase') != 'stopping')
    elif model.get('mode') == 'review':
        paths = 'Source: ' + model.get('source', '—') + '\nDestination: ' + model.get('destination', '—')
        drawn_paths = text(fallback.paths)
        assert getattr(fallback.paths, '_settings_source_text', drawn_paths) == paths, 'Native transfer endpoints are stale'
        assert drawn_paths == fallback.paths.text, 'Native transfer endpoints are stale'
        from features.rclone.transfers.mobile.transfer_captions import review_fields, review_page_caption, review_status

        def source(widget):
            assert text(widget) == widget.text
            return getattr(widget, '_settings_source_text', widget.text)

        assert (text(fallback.status) == fallback.status.text and
                getattr(fallback.status, '_settings_source_text', fallback.status.text) == review_status(model)
                ), 'Native review notice is stale'
        assert 'no undo' in ' '.join(text(fallback.metrics).split())
        fields = [tuple(tuple(source(control) for control in cell.children) for cell in row.children)
                  for row in fallback.fields.children]
        assert fields == review_fields(model)
        rows = []
        for card in fallback.rows.children:
            name, kind = card.children[0].children
            rows.append((source(kind).lower(), source(name)))
        assert rows == list(model.get('rows', ())), 'Native review rows are stale'
        approve = buttons.get('Start ' + model.get('operation', 'transfer').lower())
        if model.get('complete') or model.get('can_confirm'):
            assert approve is not None and approve.enabled == bool(model.get('can_confirm'))
        early = buttons.get('Skip preview and start')
        assert (early is not None) == bool(model.get('can_early') and not model.get('complete'))
        assert 'Cancel review' in buttons and buttons['Cancel review'].enabled
        page, size, total = model.get('page', 0), model.get('page_size', 30), model.get('total', 0)
        assert source(fallback.review_page) == review_page_caption(model)
        assert fallback.review_previous.enabled == (page > 0)
        assert fallback.review_next.enabled == ((page + 1) * size < total)
    else:
        raise AssertionError('Unexpected transfer mode for native acceptance')
    return dict(renderer='native', mode=model['mode'], revision=surface.revision,
                recoveries=surface.recovery_count)


async def wait_for_transfer_surface(surface, *, timeout=45):
    """Follow one rebuilt view or verify the supported native progress UI."""
    loop = asyncio.get_running_loop()
    started = loop.time()
    deadline = started + timeout
    signalled = False
    last = None
    while loop.time() < deadline:
        assert not surface.closed, 'Transfer surface closed before rendering'
        assert surface.model.get('mode') in ('progress', 'overview'), 'Unexpected transfer surface mode'
        if surface.recovery_count:
            signal_transfer_stall(surface)
        if getattr(surface, 'native_fallback', None) is not None:
            try:
                proof = verify_native_transfer_fallback(surface)
            except AssertionError as error:
                last = str(error)
            else:
                print('LOGISTICS_NATIVE_TRANSFER_SURFACE=' + json.dumps(proof), flush=True)
                return proof
        else:
            web = surface.web
            if web is not None and surface.ready:
                try:
                    answered, value = await transfer_evaluate(web,
                        'String(document.body ? document.body.textContent || "" : "")',
                        timeout=min(1, max(.001, deadline - loop.time())))
                except RuntimeError as error:
                    last = str(error)
                else:
                    if web is surface.web and answered:
                        if not isinstance(value, str):
                            raise RuntimeError('Transfer body text did not return a string.')
                        last = value[:300]
                        if ('Transfer details' in value and 'Choose a remote to pull' not in value
                                and surface.pending is None and surface.delivered_revision == surface.revision):
                            proof = dict(renderer='web', mode=surface.model['mode'],
                                revision=surface.revision, recoveries=surface.recovery_count)
                            print('LOGISTICS_NATIVE_TRANSFER_SURFACE=' + json.dumps(proof), flush=True)
                            return proof
        if not signalled and loop.time() - started >= TRANSFER_DIAGNOSTIC_DELAY:
            signalled = True
            signal_transfer_stall(surface)
        await asyncio.sleep(.1)
    raise RuntimeError(f'Transfer surface did not render after bounded recovery; last={last!r}')


def native_state(view):
    """Capture attachment/loading evidence only after a real render failure."""
    state = {}
    try:
        impl = getattr(view, '_impl', None)
        from .navigation_trace import lifecycle_snapshot
        counts = lifecycle_snapshot()
        if counts is not None:
            state.update(view_index=getattr(view, '_native_view_index', None), lifecycle=counts)
        state.update(backend=type(impl).__module__, parent=getattr(view, 'parent', None) is not None,
                     navigation=getattr(view, '_native_policy_trace', []))
        if impl is None:
            return state
        native = impl.native
        platform = next((base.__module__ for base in type(impl).__mro__
                         if base.__module__.startswith(('toga_iOS.', 'toga_android.'))), '')
        state['platform_backend'] = platform
        if platform.startswith('toga_iOS.'):
            from commonUtils.ui.native.keyboard import native_value
            from rubicon.objc import SEL
            state['load_events'] = getattr(view, '_native_load_trace', [])
            state['allowed_url'] = getattr(impl, '_allowed_url', None)
            state['progress'] = float(native_value(native.estimatedProgress))
            # Optional WebKit SPI is diagnostic-only, never a runtime dependency.
            # It distinguishes a missing provisional process from a live stall.
            for selector, key, convert in (
                    ('_webProcessIdentifier', 'web_process_pid', int),
                    ('_provisionalWebProcessIdentifier', 'provisional_process_pid', int),
                    ('_webProcessIsResponsive', 'web_process_responsive', bool)):
                if native.respondsToSelector(SEL(selector)):
                    state[key] = convert(native_value(getattr(native, selector)))
            state['loading'] = bool(native.isLoading())
            state['window'] = native_value(native.window) is not None
            chain = []
            node = native
            while node is not None and len(chain) < 12:
                bounds = native_value(node.bounds)
                chain.append(dict(hidden=bool(node.isHidden()), alpha=float(native_value(node.alpha)),
                    width=float(bounds.size.width), height=float(bounds.size.height)))
                node = native_value(node.superview)
            state['ancestors'] = chain
        elif platform.startswith('toga_android.'):
            state.update(attached=bool(native.isAttachedToWindow()), visibility=int(native.getVisibility()),
                         width=int(native.getWidth()), height=int(native.getHeight()))
    except Exception as error:
        state['diagnostic_error'] = str(error)
    return state


def _consume_retired_query(query):
    if not query.cancelled():
        query.exception()


async def _current_web_text(view, get_view, script):
    if get_view is None:
        return await view.evaluate_javascript(script)
    query = asyncio.ensure_future(view.evaluate_javascript(script))
    try:
        while get_view() is view:
            done, _ = await asyncio.wait((query,), timeout=.1)
            if done:
                return query.result()
        return None
    finally:
        # WebKit may still deliver this completion after the view is retired.
        query.add_done_callback(_consume_retired_query)


async def wait_for_text(view, expected, *, absent=None, timeout=30, get_view=None,
                        script='String(document.body ? document.body.textContent || "" : "")'):
    """Require text from the original view or a current view resolved by its owner."""
    last = None

    def current():
        return get_view() if get_view is not None else view

    async def loaded():
        nonlocal last
        while True:
            candidate = current()
            if candidate is None:
                await asyncio.sleep(.1)
                continue
            try:
                value = await _current_web_text(candidate, get_view, script)
            except RuntimeError as error:
                if current() is not candidate:
                    continue
                # WKWebView can reject evaluation while replacing a document.
                # An error never counts as cleared/rendered content; retry until
                # the replacement actually returns the required text.
                if 'WKErrorDomain Code=5' not in str(error):
                    raise
                last = str(error)
                await asyncio.sleep(.1)
                continue
            if current() is not candidate:
                continue
            if not isinstance(value, str):
                raise RuntimeError('WebView body text did not return a string.')
            last = value
            if expected in str(value) and (absent is None or absent not in str(value)):
                return value
            await asyncio.sleep(.1)
    # Toga Android can re-enter its cooperative loop from native callbacks;
    # asyncio's current-task timeout context is not reliable at that boundary.
    # wait() uses a loop timer without requiring a current-task context.
    task = asyncio.create_task(loaded())
    first_wait = min(timeout, 15)
    done, _ = await asyncio.wait([task], timeout=first_wait)
    if not done and timeout > first_wait:
        state = native_state(current())
        if state.get('platform_backend', '').startswith('toga_iOS.'):
            # Capture the still-running process before the final failure exits
            # the app. This does not extend the existing render deadline.
            # Briefcase truncates individual app log lines around 1 KiB. Keep
            # this host-control signal small; full state is reported on failure.
            signal_ios_webview_stall(expected)
        done, _ = await asyncio.wait([task], timeout=timeout - first_wait)
    if not done:
        failed_view = current()
        state = native_state(failed_view)
        print('LOGISTICS_NATIVE_WEBVIEW_STATE=' + json.dumps(state), flush=True)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        if sys.platform == 'ios' and state.get('platform_backend', '').startswith('toga_iOS.'):
            # Acceptance has already failed; do not await or accept a late
            # render. Keep the process and native view available while the
            # hosted sampler enumerates symbols and captures thread stacks.
            # Exiting during that work can leave only a binary-image inventory.
            await asyncio.sleep(60)
        try:
            url = failed_view.url
        except (AttributeError, RuntimeError) as error:
            state['url_error'] = str(error)
            url = None
        raise RuntimeError(f'WebView did not render {expected!r}; last value={last!r}, url={url!r}, native={state!r}') from None
    return await task
