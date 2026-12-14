"""Hold real Android document routes open and report how they meet the display edge.

Launched by the test-mode app with ``LOGISTICS_DOCUMENT_EDGE_HOLD=1``. A host
driver writes ``cache/document-edge-probe/control.json`` with an increasing
``sequence`` and an ``action``: ``notes`` (a long Notes Library Markdown page),
``guide`` (the documentation guide), ``editor`` (the source text editor),
``formatted`` (the formatted Markdown editor), ``home`` (a route that keeps its
bottom margin), ``end`` (scroll the visible document to its last line) or
``stop``. After every action the app writes ``report.json`` with the bottom
margin, the bar height, the document surface's bottom and its last line's
bottom, so the driver can pair each screenshot with measured geometry.
See docs/development/architecture/editor-controls.md#document-area.
"""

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

from commonUtils.persistence import atomic_write_json
from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION

LAST_LINE = 'Final line of the document edge probe.'
LONG_MARKDOWN = '# Document edge\n\n' + ''.join(
    f'Paragraph {number}: the document reaches the display bottom and scrolls clear of the bar.\n\n'
    for number in range(1, 61)) + LAST_LINE + '\n'
LONG_TEXT = ''.join(f'Line {number}: source text under the system bar.\n' for number in range(1, 151)) + LAST_LINE

WEB_GEOMETRY = '''JSON.stringify((() => {
    const root = document.documentElement;
    const probe = document.createElement('div');
    probe.style.position = 'fixed';
    probe.style.paddingBottom = 'env(safe-area-inset-bottom)';
    document.body.appendChild(probe);
    const env = getComputedStyle(probe).paddingBottom;
    probe.remove();
    const editor = document.getElementById('document');
    const scroller = editor && editor.scrollHeight > editor.clientHeight ? editor : document.scrollingElement;
    const blocks = [...document.querySelectorAll('p, li, section')].filter(node => node.textContent.trim());
    const last = blocks[blocks.length - 1];
    const box = last ? last.getBoundingClientRect() : null;
    return {variable: getComputedStyle(root).getPropertyValue('--document-bottom-inset').trim(), env,
            inner_height: innerHeight, scroll_top: scroller.scrollTop, scroll_height: scroller.scrollHeight,
            client_height: scroller.clientHeight,
            scroller_padding: getComputedStyle(scroller === document.scrollingElement ? document.body : scroller).paddingBottom,
            last_bottom: box && box.bottom, last_text: last && last.textContent.trim().slice(-40)};
})())'''

WEB_END = '''(() => {
    const editor = document.getElementById('document');
    if (editor && editor.scrollHeight > editor.clientHeight) editor.scrollTop = editor.scrollHeight;
    else window.scrollTo(0, document.scrollingElement.scrollHeight);
    return true;
})()'''


def _window_bottom(native):
    from java import jarray, jint
    location = jarray(jint)([0, 0])
    native.getLocationInWindow(location)
    return int(location[1]) + int(native.getHeight())


def _document_surface(app):
    from mobile.documents.area import edge_surfaces, bottom_area
    body = app.routes.body()
    view = body.children[0] if body.children else None
    if view is None:
        return None, None, ()
    return view, bottom_area(view), edge_surfaces(view)


async def _web_ready(web, text):
    for _ in range(200):
        try:
            if await web.evaluate_javascript(f'document.body && document.body.innerText.includes({json.dumps(text)})'):
                return True
        except Exception:
            pass
        await asyncio.sleep(.1)
    return False


async def _report(app, action):
    import toga
    from android import R
    from java import jclass
    activity = app._impl.native
    content = activity.findViewById(R.id.content).getChildAt(0)
    chrome = jclass('io.github.ispaure.logisticsmobile.SystemChrome')
    decor = activity.getWindow().getDecorView()
    view, area, surfaces = _document_surface(app)
    adapter = app.native_host.adapter
    report = dict(action=action, display_height=int(decor.getHeight()),
                  density=float(activity.getResources().getDisplayMetrics().density),
                  content_bottom_margin=int(content.getLayoutParams().bottomMargin),
                  content_bottom=_window_bottom(content), document_bottom=bool(chrome.documentBottom()),
                  bar_inset=int(chrome.bottomInset(content)), navigation_mode=getattr(adapter, 'mode', None),
                  document_area=area is not None, surfaces=[])
    if adapter is not None and hasattr(adapter, 'impl'):
        root = adapter.impl.native
        report.update(root_bottom=_window_bottom(root), root_padding_bottom=int(root.getPaddingBottom()),
                      tab_content_bottom=_window_bottom(adapter.impl.native_content))
    if view is not None:
        report.update(route_bottom=_window_bottom(view._impl.native), route_margin_bottom=view.style.margin_bottom)
    for surface in surfaces:
        native = surface._impl.native
        entry = dict(kind=type(surface).__name__, bottom=_window_bottom(native),
                     padding_bottom=int(native.getPaddingBottom()))
        if isinstance(surface, toga.WebView):
            entry['page'] = json.loads(await surface.evaluate_javascript(WEB_GEOMETRY))
        else:
            layout = native.getLayout() if hasattr(native, 'getLayout') else None
            if layout is not None:
                from java import jarray, jint
                location = jarray(jint)([0, 0])
                native.getLocationInWindow(location)
                line = int(layout.getLineBottom(layout.getLineCount() - 1))
                entry['last_line_bottom'] = int(location[1]) + int(native.getPaddingTop()) + line - int(native.getScrollY())
                if hasattr(native, 'getClipToPadding'):
                    entry['clip_to_padding'] = bool(native.getClipToPadding())
        report['surfaces'].append(entry)
    return report


async def _scroll_to_end(app):
    import toga
    _, _, surfaces = _document_surface(app)
    for surface in surfaces:
        native = surface._impl.native
        if isinstance(surface, toga.WebView):
            await surface.evaluate_javascript(WEB_END)
        elif hasattr(native, 'getLayout') and native.getLayout() is not None:
            total = int(native.getLayout().getHeight()) + int(native.getPaddingTop()) + int(native.getPaddingBottom())
            native.scrollTo(0, max(0, total - int(native.getHeight())))
        elif hasattr(native, 'fullScroll'):
            native.fullScroll(130)  # View.FOCUS_DOWN


async def _open_notes(app, state):
    from commonUtils.runtime.resources.local import LocalFiles
    from features.notes_library.mobile.library_sessions import open_library_session
    root = Path(app.paths.cache) / 'document-edge-probe' / 'Library'
    if not (root / 'Long.md').exists():
        (root / '.obsidian').mkdir(parents=True, exist_ok=True)
        (root / 'Long.md').write_text(LONG_MARKDOWN)
    owner = await open_library_session(app, LocalFiles(root), '', 'files')
    await asyncio.sleep(1)
    assert await owner.open_note('Long.md')
    assert await _web_ready(owner.web, LAST_LINE), 'Notes page did not render'


async def _open_guide(app, state):
    app.show_settings()
    app.settings_navigation.choose('Help')

    def descendants(widget):
        yield widget
        for child in widget.children:
            yield from descendants(child)
    button = next(child for child in descendants(app.settings_navigation.sections['Help'])
                  if getattr(child, 'text', '') == 'Mobile documentation')
    button.on_press()
    for _ in range(200):
        try:
            if await app.documentation.web.evaluate_javascript('Boolean(document.querySelector("h1"))'):
                break
        except Exception:
            pass
        await asyncio.sleep(.1)
    else:
        raise AssertionError('Guide did not render')


async def _open_editor(app, state, *, formatted):
    name = 'Edge.md' if formatted else 'Edge.txt'
    document = state.get(name)
    if document is None:
        document = state[name] = app.store.create(name, (LONG_MARKDOWN if formatted else LONG_TEXT).encode())
        app.refresh_documents()
    app.open_document(document.id)
    app.show_documents(edit=formatted)
    await asyncio.sleep(1)
    if formatted:
        assert await _web_ready(app.editor_view.formatted.view, LAST_LINE), 'Formatted editor did not render'


async def hold_document_edge(app):
    folder = Path(app.paths.cache) / 'document-edge-probe'
    folder.mkdir(parents=True, exist_ok=True)
    control, output = folder / 'control.json', folder / 'report.json'
    deadline = app.loop.time() + 120
    while getattr(app, '_startup_in_progress', False) and app.loop.time() < deadline:
        await asyncio.sleep(.1)
    sequence, state = 0, {}
    atomic_write_json(output, dict(sequence=0, ready=True))
    while True:
        await asyncio.sleep(.2)
        try:
            data = json.loads(control.read_text()) if control.exists() else {}
        except ValueError:
            continue  # Read again once the driver finishes writing.
        if data.get('sequence', 0) <= sequence:
            continue
        sequence, action = data['sequence'], data.get('action')
        report = dict(sequence=sequence, action=action)
        try:
            if action == 'stop':
                atomic_write_json(output, report | dict(success=True))
                return
            if action == 'notes':
                await _open_notes(app, state)
            elif action == 'guide':
                await _open_guide(app, state)
            elif action in ('editor', 'formatted'):
                await _open_editor(app, state, formatted=action == 'formatted')
            elif action == 'home':
                app.show_home()
            elif action == 'end':
                await _scroll_to_end(app)
            elif action != 'measure':
                raise ValueError('Unknown document edge action: ' + str(action))
            await asyncio.sleep(1)
            report |= await _report(app, action) | dict(success=True)
        except Exception:
            report |= dict(success=False, error=traceback.format_exc())
        atomic_write_json(output, report)
