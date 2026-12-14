"""Exercise the mobile notebook HTML in WebEngine at phone/tablet dimensions.

This checks real browser layout, pointer input and shared bridge round trips;
it does not certify an Android or iOS native host or physical stylus behavior.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
import json
from pathlib import Path

from commonUtils.ui import pyside as qt
from PySide6.QtTest import QTest
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineScript
from PySide6.QtWebEngineWidgets import QWebEngineView
from features.notebooks.ink.bridge import Bridge
from features.notebooks.ink.protocol import update_script
from features.notebooks.ink.mobile.brush_presets import PREFERENCE, change_preset, read_presets
from features.notebooks.ink.mobile.surface import mobile_editor_html
from features.notebooks.documents.notebook import Notebook
from features.notebooks.ink.commands import Editor
from features.notebooks.documents.recovery import Repository
from logistics_build.build_retention import scratch
from features.notebooks.tests.desktop.webengine_driver import javascript, wait_until
from mobile_build.native_tests.tests.logisticsmobile.notebook_pointer_checks import (
    POINTER_CHECKS, POINTER_READY, POINTER_FINGER_CHECKS, POINTER_CLEANUP,
    pointer_report as decode_pointer_report,
)
from mobile_build.native_tests.tests.logisticsmobile.notebook_chrome_checks import CHROME_CHECKS
from mobile_build.native_tests.tests.logisticsmobile.notebook_input_checks import INPUT_CHECKS
from features.notebooks.ink.previews import page_previews
from mobile.ui.palette import EINK_CSS
from mobile.app.preferences import Preferences


def check_pointer_input(js):
    """Use the shared two-phase fixture and wait for the real release guard."""
    failure, owned = None, True
    try:
        initial = decode_pointer_report(js(POINTER_CHECKS))
        assert initial.get('release_grace_blocked') is True, initial
        wait_until(lambda: decode_pointer_report(js(POINTER_READY)).get('blocked') is False,
                   'notebook pen-release grace to expire', timeout=3)
        return decode_pointer_report(js(POINTER_FINGER_CHECKS))
    except BaseException as error:
        failure = error
        owned = getattr(error, 'pointer_fixture_owned', True)
        raise
    finally:
        try:
            if owned:
                js(POINTER_CLEANUP)
        except BaseException as cleanup_error:
            if failure is None:
                raise
            failure.add_note('Pointer fixture cleanup also failed: ' + repr(cleanup_error))


def check_toolbar_layout(view, js, wait, output):
    """Keep real controls large and reachable in narrow embedded WebViews."""
    reports = []
    for width, height in [(320, 640), (375, 812), (382, 595), (390, 844)]:
        view.resize(width, height)
        wait(lambda: js('innerWidth') == width)
        dimensions = json.loads(js("""JSON.stringify((()=>{
            const dock=document.querySelector('.mobile-dock'),header=document.querySelector('header');
            dock.scrollLeft=0;
            return {width:innerWidth,overflow:document.body.scrollWidth>innerWidth,
                header:header.getBoundingClientRect().toJSON(),
                buttons:[...document.querySelectorAll('.mobile-tools button')].map(b=>({
                    label:b.getAttribute('aria-label'),rect:b.getBoundingClientRect().toJSON()}))};
        })())"""))
        assert not dimensions['overflow'], dimensions
        assert 0 <= dimensions['header']['left'] and dimensions['header']['right'] <= width, dimensions
        assert len(dimensions['buttons']) == 7, dimensions  # brush, add preset, eraser, lasso, Images, undo, redo
        assert all(row['rect']['width'] >= 44 and row['rect']['height'] >= 44
                   for row in dimensions['buttons']), dimensions
        reachable = json.loads(js("""JSON.stringify([...document.querySelectorAll('.mobile-tools button')].map(b=>{
            b.scrollIntoView({block:'nearest',inline:'nearest',behavior:'instant'});
            const dock=document.querySelector('.mobile-dock'),r=b.getBoundingClientRect(),d=dock.getBoundingClientRect();
            return {width:innerWidth,label:b.getAttribute('aria-label'),rect:r.toJSON(),dock:d.toJSON(),
                scrollLeft:dock.scrollLeft,scrollWidth:dock.scrollWidth,clientWidth:dock.clientWidth,
                fullyVisible:r.left>=d.left&&r.right<=d.right,
                hit:document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)?.closest('button')===b};
        }))"""))
        assert all(row['fullyVisible'] and row['hit'] for row in reachable), dict(width=width, initial=dimensions, reachable=reachable)
        assert not js('document.body.scrollWidth>innerWidth')
        dimensions['reachable'] = reachable
        reports.append(dimensions)
        view.grab().save(str(output / f'toolbar-{width}.png'))
    return reports


def check_canvas_header(view, js, wait, output):
    """The filename, real brush controls and notebook panels survive every size."""
    reports = []
    assert js('window.notebookNativeTools(null)') == 'null'
    for width, height, rail, layout in [
            (320, 640, 0, 'auto'), (390, 844, 0, 'native'), (540, 720, 0, 'auto'),
            (669, 951, 0, 'native'), (951, 669, 80, 'inline'),
            (466, 678, 146, 'stacked'), (1024, 768, 0, 'native')]:
        view.resize(width, height)
        wait(lambda: js('innerWidth') == width)
        js(f'window.notebookViewportInsets([{rail},0,0])')
        assert js(f'window.notebookTitleLayout({json.dumps(layout)})')
        js(f'document.querySelector(\'header [aria-label="Notebook actions"]\').hidden = {json.dumps(layout != "auto")}')
        report = json.loads(js("""JSON.stringify((()=>{
            const rect=id=>$(id).getBoundingClientRect().toJSON();
            return {width:innerWidth,title:rect('notebookIdentity'),brush:rect('brushToggle'),
                viewport:rect('viewport'),header:document.querySelector('header').getBoundingClientRect().toJSON(),
                native:document.body.classList.contains('native-drawing-tools'),
                overflow:document.body.scrollWidth>innerWidth};
        })())"""))
        assert not report['native'] and not report['overflow'], report
        assert report['viewport']['top'] >= report['header']['bottom'], report
        if layout == 'native':
            assert report['title']['width'] == 0 and report['title']['height'] == 0, report
        elif layout == 'inline':
            assert report['title']['width'] >= 96 and report['title']['height'] >= 44, report
            assert abs(report['title']['top'] - report['brush']['top']) <= 4, report
            assert report['title']['right'] <= report['brush']['left'], report
            assert report['header']['width'] < width - rail - 16, report
        else:
            assert report['title']['width'] >= 96 and report['title']['height'] >= 44, report
            assert report['title']['bottom'] <= report['brush']['top'], report
        if layout == 'stacked':
            assert js("""(()=>{
                const dock=document.querySelector('.mobile-dock'), bounds=dock.getBoundingClientRect();
                // The Duo's narrow screen keeps one pinned preset so its seven
                // tools fit one row without scrolling.
                const buttons=[...dock.querySelectorAll('button')].filter(b=>b.getClientRects().length);
                return buttons.length===7 && buttons.every(b=>{
                    const r=b.getBoundingClientRect();
                    return r.width>=44 && r.height>=44 && r.left>=bounds.left && r.right<=bounds.right &&
                        r.top===buttons[0].getBoundingClientRect().top;
                });
            })()"""), report
        reachable = js("""[...document.querySelectorAll('.mobile-tools button')].filter(b=>b.getClientRects().length).every(b=>{
            b.scrollIntoView({block:'nearest',inline:'nearest',behavior:'instant'});
            const r=b.getBoundingClientRect();
            return r.width>=44 && r.height>=44 &&
                document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)?.closest('button')===b;
        })""")
        assert reachable, report
        js("document.querySelector('.mobile-dock').scrollLeft=0")
        QTest.qWait(100)  # Include an actually painted frame in the saved evidence.
        print(f'Capturing notebook header at {width}×{height}', flush=True)
        view.grab().save(str(output / f'canvas-header-{width}.png'))
        for selector, panel in [('#pagesToggle', 'pages'), ('#layersToggle', 'layers'),
                                ('.view-options', 'view')]:
            if layout == 'auto':
                js("document.querySelector('header [aria-label=\"Notebook actions\"]').click()")
                js(f"document.querySelector({json.dumps(selector)}).click()")
            else:
                js(f"window.notebookNativeAction({json.dumps(panel)})")
            assert js(f"!$('mobileSheet').hidden && $('mobileSheet').dataset.panel === {json.dumps(panel)}"), (layout, panel)
            js("document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}))")
        js("$('brushToggle').click()")
        assert js("!$('mobileSheet').hidden && $('mobileSheet').dataset.panel==='brush'")
        js("document.querySelector('[data-tool=\"18\"]').click()")
        assert js("!!$('brushToggle').querySelector('.current-ink') && $('brushToggle').title.includes('Highlighter')")
        before = js("JSON.stringify($('paper').getBoundingClientRect().toJSON())")
        js("window.notebookNativeAction('hide-tools');$('restoreTools').click()")
        assert before == js("JSON.stringify($('paper').getBoundingClientRect().toJSON())")
        reports.append(report)
    return reports


def check_layer_and_template_controls(view, js, wait, output):
    view.resize(768, 840)
    js("window.notebookNativeAction('layers');$('layerName').value='Details';$('addLayer').click()")
    wait(lambda: js("state.layers.length === 2"))
    assert js("!$('mobileSheet').hidden && $('mobileSheet').dataset.panel === 'layers'")

    def point(selector, fraction):
        value = json.loads(js(f"""JSON.stringify((()=>{{
            const r=document.querySelector({json.dumps(selector)}).getBoundingClientRect();
            return [r.left+r.width/2, r.top+r.height*{fraction}];
        }})())"""))
        return qt.QPoint(*map(int, value))

    target = view.focusProxy()
    start = point('.layer-row:last-child .layer-grip', .5)
    stop = point('.layer-row:first-child .layer-grip', .25)
    QTest.mousePress(target, qt.Qt.MouseButton.LeftButton, pos=start)
    wait(lambda: js("!!document.querySelector('.layer-dragging')"))
    QTest.mouseMove(target, stop, delay=30)
    QTest.mouseRelease(target, qt.Qt.MouseButton.LeftButton, pos=stop)
    wait(lambda: js("state.layers[0][1] === 'Details'"))
    assert js("document.querySelector('.layer-row .layer-choice').textContent === 'Details'")

    js("document.querySelector('.layer-remove').click();$('deleteLayerDialog').querySelector('[value=cancel]').click()")
    assert js("!$('deleteLayerDialog').open && state.layers.length === 2")
    js("document.querySelector('.layer-remove').click();$('deleteLayerDialog').querySelector('[value=delete]').click()")
    wait(lambda: js("state.layers.length === 1"))
    assert js("!$('mobileSheet').hidden && document.querySelector('.layer-remove').disabled")

    js("$('changeTemplate').click()")
    assert js("""(()=>{
        const list=$('templateChoices').getBoundingClientRect(), preview=$('templatePreview').getBoundingClientRect();
        return list.width>0 && preview.left>list.right && !$('pageTemplate').getClientRects().length;
    })()""")
    js("""(()=>{
        const option=document.querySelector('#templateChoices input[value="Logistics Restaurant review"]');
        option.scrollIntoView({block:'nearest'});
        option.click();
    })()""")
    assert js("$('pageTemplate').value === 'Logistics Restaurant review' && !$('templatePreview').firstChild.hidden")
    wait(lambda: js("$('templatePreview').firstChild.naturalWidth > 0"))
    widths = json.loads(js("""JSON.stringify((()=>{
        const list=$('templateChoices');
        return [list.clientWidth,list.scrollWidth,
          ...[...list.querySelectorAll('label')].map(row=>[row.clientWidth,row.scrollWidth])];
    })())"""))
    assert widths[1] <= widths[0] and all(scroll <= client for client, scroll in widths[2:]), widths
    QTest.qWait(120)
    view.grab().save(str(output / 'template-picker-wide.png'))
    view.resize(390, 844)
    wait(lambda: js('innerWidth === 390'))
    assert js("$('pageTemplate').getClientRects().length && !$('templateChoices').getClientRects().length")
    assert js("$('pageTemplate').value === 'Logistics Restaurant review'")
    QTest.qWait(120)
    view.grab().save(str(output / 'template-picker-narrow.png'))
    js("window.notebookViewportInsets([0,80,0])")
    assert js("$('templatePicker').getBoundingClientRect().right <= innerWidth - 80")
    js("$('cancelTemplate').click();document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}));$('undo').click()")
    wait(lambda: js("state.layers.length === 2 && state.layers[0][1] === 'Details'"))


def check_paper_appearance(view, js, wait, preferences, book, output):
    js('window.notebookViewportInsets([0,0,0])')
    for color, y in [(0, 110), (2, 160), (6, 210)]:
        js(f"send({{op:'stroke', tool:17, color:{color}, width:3, points:[[620,{y},.5],[790,{y},.5]]}})")
    wait(lambda: js('window.notebookIdle() && state.strokes.length === 3'))
    original = book.page(0).to_bytes()
    js("""(()=>{
        const source=document.createElement('canvas');
        source.width=12;source.height=16;
        const g=source.getContext('2d');
        g.fillStyle='#204060';g.fillRect(0,0,6,16);
        g.fillStyle='white';g.fillRect(6,0,6,16);
        $('pdfBackground').src=state.background=source.toDataURL();
        $('pdfBackground').hidden=false;
    })()""")
    wait(lambda: js("!!$('pdfBackground').naturalWidth"))
    js("window.notebookNativeAction('view')")
    assert js("$('paperAppearance').value") == 'system'

    def choose(appearance):
        js(f"$('paperAppearance').value={json.dumps(appearance)};"
           "$('paperAppearance').dispatchEvent(new Event('change'))")
        wait(lambda: js('window.notebookIdle()'))
        QTest.qWait(110)

    pixels = """JSON.stringify((()=>{
        const transform=ctx.getTransform();
        return [[710,110],[710,160],[710,210],[200,260],[1100,260]].map(([x,y])=>
            [...ctx.getImageData(Math.floor(x*transform.a),Math.floor(y*transform.d),1,1).data].slice(0,3));
    })())"""
    def painted(expected):
        # A software-rendered runner can repaint after the change settles: read
        # until the colours arrive, and report the last read if they never do.
        seen = []
        try:
            wait(lambda: seen.append(json.loads(js(pixels))) or seen[-1] == expected)
        except AssertionError:
            pass
        return seen[-1]

    # Brush previews show black ink as the paper draws it while the chosen
    # colour, and what a stroke saves, stays black.
    js("$('tool').value='17';$('tool').onchange();$('color').value='0';"
       "$('color').dispatchEvent(new Event('change'))")
    previews = """JSON.stringify({color:$('color').value,
        swatch:getComputedStyle(document.querySelector('.swatches .swatch[data-color="0"] circle')).fill,
        current:getComputedStyle($('brushToggle').querySelector('.current-ink circle')).fill,
        sample:document.querySelector('.stroke-sample path').style.stroke})"""
    def shown(ink):
        expected = dict(color='0', swatch=ink, current=ink, sample=ink)
        seen = []
        try:
            wait(lambda: seen.append(json.loads(js(previews))) or seen[-1] == expected)
        except AssertionError:
            pass
        assert seen[-1] == expected, seen[-1]

    choose('dark')
    assert js('darkNotebookPaper()')
    dark = [[255,255,255],[0,0,0],[125,155,255],[223,191,159],[0,0,0]]
    dark_pixels = painted(dark)
    assert dark_pixels == dark, dark_pixels
    shown('rgb(255, 255, 255)')
    assert Preferences(preferences.path.parent).values['notebook_paper_appearance'] == 'dark'
    view.grab().save(str(output / 'dark-paper.png'))
    choose('light')
    assert not js('darkNotebookPaper()')
    light = [[0,0,0],[255,255,255],[48,74,224],[32,64,96],[255,255,255]]
    light_pixels = painted(light)
    assert light_pixels == light, light_pixels
    shown('rgb(0, 0, 0)')
    choose('system')
    assert js("darkNotebookPaper() === matchMedia('(prefers-color-scheme: dark)').matches")
    assert book.page(0).to_bytes() == original


def main(output, *, palm_only=False, laptop_only=False, native_only=False, toolbar_only=False, header_only=False):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    _app = qt.QApplication.instance() or qt.QApplication([])  # Retain Qt ownership for the probe.
    with scratch() as root:
        repository = Repository(root / 'notebooks')
        book = Notebook.new('Field notes')
        key = repository.create(book)
        editor = Editor(book, lambda book: repository.save(key, book))
        preferences = Preferences(root / 'preferences')
        bridge = Bridge()
        failures, received = [], []
        header_state = dict(canvas_header=True, display_name='Field notes.rmdoc', storage_status='On-device',
                            storage_icons=[[[[2, 15], [22, 15]]]],
                            native_close=True, native_actions=False, notes_library=True, photo_sources=['photos', 'camera'],
                            brush_presets=[dict(id='blue', brush=[17,6,2]), dict(id='yellow', brush=[18,13,1])]) if header_only else {}

        class Page(QWebEnginePage):
            def javaScriptConsoleMessage(self, level, message, line, source):
                action = bridge.command(message)
                if action:
                    received.append(action)
                    if action['op'] in ('add-brush-preset', 'remove-brush-preset', 'update-brush-preset'):
                        presets = change_preset(preferences, action)
                        self.runJavaScript(f'window.notebookBrushPresetUpdate({json.dumps(presets)}, "")')
                        return
                    if action['op'] == 'paper-preview':
                        preferences.save(notebook_paper_preview='true' if action['muted'] else 'false')
                        self.runJavaScript(f"window.notebookPaperPreviewUpdate({json.dumps(action['muted'])}, '')")
                        return
                    if action['op'] == 'paper-appearance':
                        value = action['appearance']
                        preferences.save(notebook_paper_appearance=value)
                        self.runJavaScript(f"window.notebookPaperAppearanceUpdate({json.dumps(value)}, '')")
                        return
                    if action['op'] == 'page-previews':
                        self.runJavaScript('window.notebookPagePreviews(' + json.dumps(page_previews(book, action['start'])) + ')')
                    elif action['op'] == 'working-brush':
                        editor.working_brush = action['brush']
                    elif action['op'] != 'document-location':
                        editor.apply(action)
                    self.runJavaScript(update_script(dict(editor.state(), **header_state)))
                elif level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
                    failures.append(message)

        if header_only:
            print('Opening the notebook header browser', flush=True)
        view = QWebEngineView()
        page = Page(view)
        native = QWebEngineScript()
        native.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        native.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        native.setSourceCode('window.LogisticsBooxInk={configure(value){window.booxPreviewConfiguration=JSON.parse(value)}};')
        page.scripts().insert(native)
        view.setPage(page)
        view.resize(390, 844)
        view.show()

        def wait(predicate):
            wait_until(predicate, 'browser state; console errors: ' + repr(failures))

        def js(script):
            result = javascript(view, script)
            if failures:
                raise AssertionError(failures)
            return result

        loaded = []
        view.loadFinished.connect(loaded.append)
        initial_state = editor.state()
        initial_state['native_actions'] = native_only
        initial_state['native_close'] = native_only
        if header_only:
            initial_state.update(header_state)
        if native_only:
            initial_state['tablet'] = False
            initial_state['brush_preset_limit'] = 2
        view.setHtml(mobile_editor_html(initial_state, bridge.url, console_bridge=True))
        wait(lambda: bool(loaded))
        assert loaded[-1]
        if header_only:
            print('Notebook header browser loaded', flush=True)
            try:
                assert js("document.querySelector('.notebook-storage svg').getBoundingClientRect().width === 13")
                # Phone photo sources live in the Images popup, not the cut-out tools.
                assert js("[...document.querySelectorAll('#imagesMenu [data-choice]')]"
                          ".map(b => b.dataset.choice).join()") == 'photos,camera'
                assert not js("!!document.querySelector('.capture-tools [data-choice]')")
                reports = check_canvas_header(view, js, wait, output)
                check_layer_and_template_controls(view, js, wait, output)
                check_paper_appearance(view, js, wait, preferences, book, output)
                (output / 'canvas-header-result.json').write_text(json.dumps(
                    dict(success=True, layouts=reports), indent=2))
            finally:
                view.close()
                view.deleteLater()
                qt.QCoreApplication.sendPostedEvents(None, qt.QEvent.Type.DeferredDelete)
            return
        toolbar_reports = []
        if toolbar_only:
            try:
                toolbar_reports = check_toolbar_layout(view, js, wait, output)
                (output / 'toolbar-result.json').write_text(json.dumps(
                    dict(success=True, layouts=toolbar_reports), indent=2))
            finally:
                view.close()
                view.deleteLater()
                qt.QCoreApplication.sendPostedEvents(None, qt.QEvent.Type.DeferredDelete)
            return
        if not (native_only or laptop_only or palm_only):
            toolbar_reports = check_toolbar_layout(view, js, wait, output)
            js("document.querySelector('.view-options').click()")
            assert js("$('mobileSheet').dataset.panel==='view' && $('paperPreview').value==='muted'")
            assert js("""(() => {
                const preview = document.createElement('div');
                preview.className = 'page-previews';
                preview.id = 'colorPreviewProbe';
                preview.append(document.createElement('img'));
                document.body.append(preview);
                window.colorPreviewFilter = () => [
                    getComputedStyle($('paperWrap')).filter, getComputedStyle(preview.firstChild).filter
                ];
                return $('paperWrap').contains($('pdfBackground')) &&
                    window.colorPreviewFilter().every(filter => filter.includes('brightness(1.03)'))
            })()""")
            js("$('paperPreview').value='vivid';$('paperPreview').onchange()")
            wait(lambda: js("!busy && $('paperPreview').value==='vivid' && colorPreviewFilter().every(filter=>filter==='none')"))
            assert Preferences(root / 'preferences').values['notebook_paper_preview'] == 'false'
            js("$('paperPreview').value='muted';$('paperPreview').onchange()")
            wait(lambda: js("!busy && colorPreviewFilter().every(filter=>filter!=='none')"))
            assert Preferences(root / 'preferences').values['notebook_paper_preview'] == 'true'
            js("document.querySelector('.sheet-heading button').click();$('colorPreviewProbe').remove();delete window.colorPreviewFilter")
            # Tapping the lasso picks it; tapping it again offers Select and
            # Cut out in a popup. Images is a command that only adds pictures.
            assert js("$('select').nextElementSibling === $('imagesMenuButton') && !$('capture').closest('.mobile-tools')")
            js("$('select').click()")
            assert js("mode==='select' && !lassoMenu.open && $('select').ariaPressed==='true'")
            js("$('select').click()")
            assert js("mode==='select' && lassoMenu.open && $('select').ariaExpanded==='true'")
            js("lassoMenu.querySelector('[data-choice=capture]').click()")
            assert js("""mode==='capture' && !lassoMenu.open && $('select').ariaPressed==='true' &&
                !document.querySelector('.capture-tools').hidden""")
            js("$('brushToggle').click()")
            assert js("mode==='ink' && $('select').ariaPressed==='false' && document.querySelector('.capture-tools').hidden")
            js("$('select').click()")
            assert js("mode==='capture'"), 'The lasso returns to the kind last used'
            js("$('select').click()")
            js("lassoMenu.querySelector('[data-choice=select]').click()")
            assert js("mode==='select' && !lassoMenu.open")
            js("$('imagesMenuButton').click()")
            assert js("imagesMenu.open && mode==='select' && $('imagesMenuButton').ariaPressed===null")
            js("document.dispatchEvent(new PointerEvent('pointerdown', {bubbles:true}))")
            assert js("!imagesMenu.open && $('imagesMenuButton').ariaExpanded==='false'")
            js("$('brushToggle').click()")
            assert js("mode==='ink'")
            js("$('brushToggle').click();$('erase').click();$('erase').click()")
            assert js("eraserDialog.open && document.querySelectorAll('.eraser-sizes button svg').length===3")
            assert js("""eraserDialog.style.getPropertyValue('--drawer-notch') &&
                getComputedStyle(eraserDialog, '::before').content !== 'none' &&
                getComputedStyle(eraserDialog).overflow === 'visible'""")
            js("document.querySelector('.eraser-sizes [data-radius=\"32\"]').click()")
            assert js("eraserRadius===32 && document.querySelector('.eraser-sizes [aria-pressed=true]').dataset.radius==='32'")
            js("document.querySelector('.eraser-sizes [data-radius=\"16\"]').click();eraserDialog.close();$('brushToggle').click()")
            assert js("eraserRadius===16 && mode==='ink'")
        if native_only:
            assert js("document.querySelector('[aria-label=\"Notebook actions\"]').hidden")
            # The native strip must invoke the real mobile handlers, including
            # popup toggle/dismissal; counter-only dispatcher tests cannot prove it.
            state = json.loads(js("window.notebookNativeTools(null)"))
            assert list(state) == ['pen', 'preset-0', 'preset-1', 'add-preset', 'erase', 'select', 'images', 'undo', 'redo']
            assert state['add-preset']['visible'] and not state['preset-0']['visible']
            assert js("document.body.classList.contains('native-drawing-tools')")
            native_anchor = json.dumps(dict(name='pen', anchor=[220, -48, 44, 48]))
            js('window.notebookNativeTools(' + native_anchor + ')')
            assert js("!$('mobileSheet').hidden && $('mobileSheet').dataset.panel === 'brush'")
            js('window.notebookNativeTools(' + native_anchor + ')')
            assert js("$('mobileSheet').hidden"), 'Rapid native brush tap must close its popup'
            js('window.notebookNativeTools(' + native_anchor + ')')
            js('window.notebookNativeTools(' + json.dumps(dict(name='select', anchor=[310, -48, 44, 48])) + ')')
            assert js("$('mobileSheet').hidden && mode==='select'"), 'Native Select must dismiss brush popup'
            eraser_anchor = json.dumps(dict(name='erase', anchor=[265, -48, 44, 48]))
            js('window.notebookNativeTools(' + eraser_anchor + ')')
            assert js("mode==='erase' && !$('eraserDialog').open")
            js('window.notebookNativeTools(' + eraser_anchor + ')')
            assert js("$('eraserDialog').open")
            js('window.notebookNativeTools(' + eraser_anchor + ')')
            assert js("!$('eraserDialog').open"), 'Rapid native eraser tap must close its popup'
            js("window.notebookNativeTools(null);active=42")
            before_lease = js("JSON.stringify($('paperWrap').getBoundingClientRect().toJSON())")
            QTest.qWait(1800)
            assert js("document.body.classList.contains('native-drawing-tools')"), 'Lease cannot move canvas during pen contact'
            assert js("JSON.stringify($('paperWrap').getBoundingClientRect().toJSON())") == before_lease
            js("active=null")
            wait(lambda: js("!document.body.classList.contains('native-drawing-tools')"))
            assert js("window.notebookPortraitBand(true)"), 'Actual native host flags must enable compact portrait CSS'
            compact = json.loads(js("JSON.stringify(document.querySelector('header').getBoundingClientRect().toJSON())"))
            assert compact['width'] <= 352 and compact['height'] >= 48 and compact['top'] == 4, compact
            canvas_top = js("$('paper').getBoundingClientRect().top")
            js("window.notebookNativeAction('hide-tools')")
            assert js("$('paper').getBoundingClientRect().top") == canvas_top
            assert js("$('viewport').getBoundingClientRect().top") >= 48
            assert js("$('restoreTools').getBoundingClientRect().width") >= 44
            js("$('restoreTools').click();window.notebookPortraitBand(false)")
            assert not js("document.body.classList.contains('notebook-portrait-band')")
            view.resize(880, 620)
            wait(lambda: js("innerWidth === 880"))
            assert js("!document.querySelector('.quick-choices')")
            js("$('brushToggle').click();$('brushToggle').click()")
            assert js("!$('mobileSheet').hidden")
            js("document.querySelector('.swatch[data-color=\"6\"]').click();$('brushToggle').click()")
            assert js("$('color').value") == '6'
            canvas_top = js("$('paper').getBoundingClientRect().top")
            for _ in range(3):
                js("window.notebookNativeAction('hide-tools')")
                assert js("$('paper').getBoundingClientRect().top") == canvas_top
                js("$('restoreTools').click()")
                assert js("$('paper').getBoundingClientRect().top") == canvas_top
            view.resize(390, 844)
            wait(lambda: js("innerWidth === 390"))

            js("window.notebookNativeAction('pages')")
            wait(lambda: js("document.querySelectorAll('.page-previews button').length === 1"))
            assert js("!$('mobileSheet').hidden && $('mobileSheet').dataset.panel === 'pages'")
            js("window.notebookNativeTools(false);document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}))")
            assert js("window.notebookRefreshBrushPresets([{id:'blue',brush:[17,6,2]},{id:'yellow',brush:[18,13,1]}])")
            state = json.loads(js("window.notebookNativeTools(null)"))
            assert not state['add-preset']['visible'] and state['preset-0']['preset'] == [17, 6, 2]
            js("window.notebookNativeTools({name:'preset-0',preset:'blue',hold:true,anchor:[220,-48,44,48]})")
            assert js("$('brushPresetMenu').open && $('mobileSheet').hidden")
            js("document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}))")
            js("window.notebookNativeAction('pages')")
            js("window.notebookNativeAction('layers')")
            assert js("$('mobileSheet').dataset.panel === 'layers' && $('layerRows').getClientRects().length > 0")
            js("window.notebookNativeAction('view')")
            assert js("$('mobileSheet').dataset.panel === 'view'")
            js("window.notebookNativeAction('add-page')")
            wait(lambda: len(editor.notebook.pages) == 2)
            wait(lambda: js('!busy'))
            js("active=42;window.notebookNativeAction('add-page');active=null")
            QTest.qWait(100)
            assert len(editor.notebook.pages) == 2
            js("window.notebookNativeAction('hide-tools')")
            assert js("document.body.classList.contains('tools-hidden')")
            js("window.notebookNativeAction('pages')")
            wait(lambda: js("document.querySelectorAll('.page-previews button').length === 2"))
            assert js("!$('mobileSheet').hidden && $('mobileSheet').dataset.panel === 'pages'")
            QTest.qWait(150)
            view.grab().save(str(output / 'native-pages.png'))
            (output / 'native-result.json').write_text(json.dumps(dict(success=True,
                thumbnails=True, layers=True, view=True, queued_add_page=True, pen_contact_guard=True,
                native_drawing_tools=True, original_popup_double_tap=True, native_select_dismisses_popup=True,
                active_contact_geometry_stable=True, compact_portrait_hidden_clearance=True)))
            view.close()
            view.deleteLater()
            qt.QCoreApplication.sendPostedEvents(None, qt.QEvent.Type.DeferredDelete)
            return
        if laptop_only:
            from mobile_build.native_tests.tests.logisticsmobile.notebook_laptop_checks import LAPTOP_CHECKS
            assert js("$('zoomControls').hidden"), 'Zoom feedback must start hidden'
            reports = []
            for width, height in [(466, 678), (951, 669), (820, 1180)]:
                view.resize(width, height)
                js('window.notebookFold([.48,.52])')
                QTest.qWait(150)
                viewport_before = json.loads(js("JSON.stringify($('viewport').getBoundingClientRect().toJSON())"))
                js('zoomBy(1.2)')
                assert not js("$('zoomControls').hidden"), 'Actual zoom did not reveal feedback'
                assert json.loads(js("JSON.stringify($('viewport').getBoundingClientRect().toJSON())")) == viewport_before
                reports.append(json.loads(js(LAPTOP_CHECKS)))
                wait(lambda: js("$('zoomControls').hidden"))
                assert json.loads(js("JSON.stringify($('viewport').getBoundingClientRect().toJSON())")) == viewport_before
                reports[-1]['zoom_auto_hidden_without_viewport_shift'] = True
                QTest.qWait(150)
                view.grab().save(str(output / f'laptop-{width}x{height}.png'))
                js('window.notebookFold(null)')
                QTest.qWait(100)
                assert js("$('laptopTools').hidden && $('viewport').getBoundingClientRect().top>=document.querySelector('header').getBoundingClientRect().bottom && $('viewport').getBoundingClientRect().bottom===innerHeight"), js(
                    "JSON.stringify({hidden:$('laptopTools').hidden,classes:document.body.className,viewport:$('viewport').clientHeight,height:innerHeight,body:document.body.getBoundingClientRect().toJSON()})")
                js("$('brushToggle').click()")
                js("window.absentFoldProof=null;window.notebookFold(null);requestAnimationFrame(()=>{window.absentFoldProof=JSON.stringify({open:!$('mobileSheet').hidden,focused:document.activeElement.matches('.brush-card[aria-pressed=true]')})})")
                wait(lambda: bool(js('window.absentFoldProof')))
                assert json.loads(js('window.absentFoldProof')) == dict(open=True, focused=True)
                assert js("!$('mobileSheet').hidden && $('mobileSheet').contains($('tool'))")
                js("document.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true}))")
            (output / 'laptop-result.json').write_text(json.dumps(dict(success=True, layouts=reports), indent=2))
            view.close()
            view.deleteLater()
            qt.QCoreApplication.sendPostedEvents(None, qt.QEvent.Type.DeferredDelete)
            return
        assert js("getComputedStyle(canvas).userSelect") == 'none'
        assert js("(()=>{let event=new Event('contextmenu',{bubbles:true,cancelable:true});canvas.dispatchEvent(event);return event.defaultPrevented})()")
        assert js("(()=>{active=99;let event=new PointerEvent('pointerdown',{pointerId:100,pointerType:'touch',bubbles:true,cancelable:true});canvas.dispatchEvent(event);let blocked=event.defaultPrevented&&active===99;active=null;return blocked})()")
        js("document.activeElement?.blur();let range=document.createRange();range.selectNode($('paperWrap'));let selection=getSelection();selection.removeAllRanges();selection.addRange(range)")
        wait(lambda: js('getSelection().isCollapsed'))
        assert js("let field=document.createElement('input');field.type='text';field.value='Rename me';document.body.append(field);field.focus();field.select();let editable=getComputedStyle(field).userSelect==='text'&&field.selectionEnd===9;field.remove();editable")
        js("""window.probeTitlePointer = (type, x = 10) => $('title').dispatchEvent(
            new PointerEvent(type, {bubbles:true, pointerType:'touch', pointerId:1, isPrimary:true, clientX:x, clientY:10}))""")
        menu = """document.querySelector('header button[aria-label="Notebook actions"]').click()"""
        js(menu)
        for cancel in ("probeTitlePointer('pointerup')", "probeTitlePointer('pointermove', 35)",
                       "window.dispatchEvent(new Event('blur'))", menu):
            js("probeTitlePointer('pointerdown');" + cancel)
            QTest.qWait(600)
            assert not any(action['op'] == 'document-location' for action in received)
        js(menu)
        js("probeTitlePointer('pointerdown')")
        wait(lambda: any(action['op'] == 'document-location' for action in received))
        js("probeTitlePointer('pointerup')")
        js(menu)
        if palm_only:
            pointer = check_pointer_input(js)
            (output / 'palm-result.json').write_text(json.dumps(dict(success=True,
                page_selection_blocked=True, extra_contact_consumed=True, text_fields_editable=True,
                pointer=pointer)))
            view.close()
            view.deleteLater()
            qt.QCoreApplication.sendPostedEvents(None, qt.QEvent.Type.DeferredDelete)
            return
        assert json.loads(js("JSON.stringify([...document.querySelectorAll('.brush-card')].map(b=>Number(b.dataset.tool)))")) == [15, 17, 18, 14, 13, 21, 16, 23, 12]
        # Exercise the real mobile config producer without a physical tablet.
        # Android's companion probe checks this boundary against TouchHelper.
        from features.notebooks.ink.brushes import BRUSHES, PALETTE, PEN_COLORS
        import math
        native_previews = []
        for tool in BRUSHES:
            colors = PEN_COLORS if tool in (17, 15) else (BRUSHES[tool]['colors'][0],)
            for color in colors:
                for grayscale in ((False, True) if tool in (17, 15) else (False,)):
                    expected = dict(tool=tool, color=color, enabled=tool in (15, 17))
                    if expected['enabled']:
                        rgb = [int(PALETTE[color][i:i + 2], 16) for i in (1, 3, 5)]
                        if grayscale:
                            rgb = [math.floor(sum(c * w for c, w in zip(rgb, (.2126, .7152, .0722))) + .5)] * 3
                        expected['argb'] = 0xff000000 + (rgb[0] << 16) + (rgb[1] << 8) + rgb[2]
                    js("$('tool').value=" + repr(str(tool)) + ";$('tool').onchange();$('color').value=" + repr(str(color)) + ";$('grayscale').checked=" + str(grayscale).lower() + ";document.dispatchEvent(new Event('change'))")
                    # The native preview producer publishes on a later frame.
                    wait(lambda: js('(()=>{const actual=window.booxPreviewConfiguration;return !!actual&&Object.entries('
                        + json.dumps(expected) + ').every(([key,value])=>actual[key]===value)})()'))
                    config = json.loads(js('JSON.stringify(window.booxPreviewConfiguration)'))
                    assert {key: config[key] for key in expected} == expected, config
                    native_previews.append(dict(tool=tool, color=color, grayscale=grayscale, enabled=config['enabled']))
        js("$('tool').value='17';$('tool').onchange();$('color').value='0';$('grayscale').checked=false;document.dispatchEvent(new Event('change'))")
        pointer_report = check_pointer_input(js)
        assert pointer_report['palm_motion_ignored']
        input_report = json.loads(js(INPUT_CHECKS))
        assert js('document.querySelectorAll(".brush-card").length') == len(editor.state()['tools'])
        assert js('document.querySelectorAll(".swatch").length') == len(editor.state()['brushes'][17]['colors'])
        reports = []
        for width, height in [(320, 640), (360, 800), (390, 844), (393, 852), (419, 844), (420, 844), (844, 390), (820, 1180), (1180, 820), (320, 390)]:
            view.resize(width, height)
            QTest.qWait(100)
            wait(lambda: js("document.getElementById('viewport').getBoundingClientRect().top>=document.querySelector('header').getBoundingClientRect().bottom && document.getElementById('viewport').getBoundingClientRect().bottom===innerHeight && document.getElementById('viewport').scrollWidth<=document.getElementById('viewport').clientWidth"))
            dimensions = json.loads(js('''JSON.stringify({width:innerWidth,height:innerHeight,
                overflow:document.body.scrollWidth>innerWidth,
                page:document.getElementById('viewport').clientHeight,
                bounds:document.getElementById('viewport').getBoundingClientRect().toJSON(),paper:document.getElementById('paper').getBoundingClientRect().toJSON(),scrollWidth:document.getElementById('viewport').scrollWidth,
                controlArea:[...document.querySelectorAll('header')].reduce((area,b)=>{let r=b.getBoundingClientRect();return area+r.width*r.height},0)/(innerWidth*innerHeight),
                targets:[...document.querySelectorAll('.mobile-tools button')].every(b=>b.getBoundingClientRect().width>=44&&b.getBoundingClientRect().height>=44)})'''))
            assert not dimensions['overflow'], dimensions
            assert dimensions['bounds']['top'] >= js("document.querySelector('header').getBoundingClientRect().bottom"), dimensions
            assert dimensions['bounds']['bottom'] == height, dimensions
            assert dimensions['page'] >= height - dimensions['bounds']['top'] - 1, dimensions
            assert dimensions['targets'] and dimensions['controlArea'] < .17, dimensions
            reports.append(dimensions)
            chrome = json.loads(js(CHROME_CHECKS))
            assert chrome['top_toolbar'] and chrome['compact_shortcuts']
            # iOS supplies its close button in the native reader instead. The
            # brush picks above are still saving; their full-state replies
            # would replace this simulated state, so let them land first.
            wait(lambda: js('window.notebookIdle()'))
            js("state.native_close=true;document.querySelector('header button').hidden=true")
            ios_chrome = json.loads(js(CHROME_CHECKS))
            assert ios_chrome['top_toolbar']
            view.grab().save(str(output / f'ios-canvas-{width}x{height}.png'))
            js("state.native_close=false;document.querySelector('header button').hidden=false")
            js("var probeContrastStyle=document.createElement('style');probeContrastStyle.id='probeContrast';probeContrastStyle.textContent=" + json.dumps(EINK_CSS) + ";document.head.append(probeContrastStyle)")
            contrast = json.loads(js(CHROME_CHECKS))
            assert contrast['painted_swatches'] == chrome['painted_swatches']
            js("document.querySelector('header button[aria-label=\"Notebook actions\"]').click()")
            QTest.qWait(80)  # Let Chromium present the opened menu before capturing it.
            view.grab().save(str(output / f'dropdown-eink-{width}x{height}.png'))
            js("document.activeElement.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))")
            assert js("getComputedStyle(document.getElementById('draft')).backgroundColor") == 'rgba(0, 0, 0, 0)', 'E-ink styling must not cover saved ink with an opaque drawing overlay'
            assert js("getComputedStyle($('inkLayers')).backgroundColor") == 'rgba(0, 0, 0, 0)', 'E-ink styling must preserve the transparent ink blend group'
            js("document.getElementById('probeContrast').remove()")
            js("document.getElementById('brushToggle').click()")
            js("window.absentFoldProof=null;window.notebookFold(null);requestAnimationFrame(()=>{window.absentFoldProof=JSON.stringify({open:!$('mobileSheet').hidden,focused:document.activeElement.matches('.brush-card[aria-pressed=true]')})})")
            wait(lambda: bool(js('window.absentFoldProof')))
            assert json.loads(js('window.absentFoldProof')) == dict(open=True, focused=True), 'An absent fold update dismissed the brush picker'
            assert js("document.activeElement.matches('.brush-card[aria-pressed=true]')")
            assert js("[...$('mobileSheet').querySelectorAll('button')].filter(b=>b.getClientRects().length).every(b=>b.getAttribute('aria-label')!=='Close panel')")
            assert js("[...document.querySelectorAll('#mobileSheet .sheet-panel:not([hidden]) h3')].map(h=>h.textContent).join('/')") == 'Brush/Ink color/Stroke width'
            brush_rows = json.loads(js("""JSON.stringify((()=>{
                const rows = Object.groupBy(document.querySelectorAll('.brush-card'), button => button.offsetTop);
                return Object.values(rows).map(row => ({count:row.length,
                    left:row[0].getBoundingClientRect().left, right:row.at(-1).getBoundingClientRect().right}));
            })())"""))
            assert [row['count'] for row in brush_rows] == ([5, 4] if width < 640 else [9]), brush_rows
            assert all(abs(row['left'] - brush_rows[0]['left']) < 1
                       and abs(row['right'] - brush_rows[0]['right']) < 1 for row in brush_rows), brush_rows
            assert js("(()=>{const scroll=$('mobileSheet').lastChild;return scroll.scrollHeight<=scroll.clientHeight})()"), (width, height)
            assert js("document.querySelector('#mobileSheet').getBoundingClientRect().right<=innerWidth")
            assert js("$('mobileBackdrop').hidden && !$('viewport').inert && !document.querySelector('header').inert")
            assert js("$('mobileSheet').getBoundingClientRect().bottom<=innerHeight && $('mobileSheet').getBoundingClientRect().top>=document.querySelector('header').getBoundingClientRect().bottom")
            view.grab().save(str(output / f'brushes-{width}x{height}.png'))
            js("document.querySelector('[data-tool=\"12\"]').click();document.querySelector('[data-color=\"6\"]').click();document.querySelector('[data-width=\"3\"]').click()")
            assert js("document.getElementById('tool').value+' / '+document.getElementById('color').value+' / '+document.getElementById('width').value") == '12 / 6 / 3'
            js("document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}))")
            assert js("document.getElementById('mobileSheet').hidden")
            assert js("document.activeElement.id") == 'brushToggle'
            view.grab().save(str(output / f'canvas-{width}x{height}.png'))
            js("document.querySelector('header button[aria-label=\"Notebook actions\"]').click()")
            assert js("!$('mobileSheet').style.top && !$('mobileSheet').style.left"), 'Tool anchor must not leak into other panels'
            view.grab().save(str(output / f'notebook-{width}x{height}.png'))
            js("document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}))")
            canvas_top = js("$('paper').getBoundingClientRect().top")
            js("document.querySelector('header button[aria-label=\"Notebook actions\"]').click();document.getElementById('hideTools').click()")
            assert js("document.body.classList.contains('tools-hidden')")
            assert js("[...document.querySelectorAll('button')].filter(b=>b.getClientRects().length && getComputedStyle(b).visibility!=='hidden').length") == 1
            assert js("$('paper').getBoundingClientRect().top") == canvas_top
            view.grab().save(str(output / f'focus-{width}x{height}.png'))
            js("document.getElementById('restoreTools').click()")
            assert not js("document.body.classList.contains('tools-hidden')")
            assert js("document.getElementById('tool').value+' / '+document.getElementById('color').value+' / '+document.getElementById('width').value") == '12 / 6 / 3'
        # Real hit-tested clicks close either popout, including its own icon.
        view.resize(390, 844)
        QTest.qWait(100)
        def click_element(element, *, hold=False):
            center = json.loads(js("JSON.stringify((()=>{const r=(" + element + ").getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]})())"))
            position = qt.QPoint(*map(int, center))
            target = view.focusProxy()
            if hold:
                QTest.mousePress(target, qt.Qt.MouseButton.LeftButton, pos=position)
                QTest.qWait(575)
                QTest.mouseRelease(target, qt.Qt.MouseButton.LeftButton, pos=position)
            else:
                QTest.mouseClick(target, qt.Qt.MouseButton.LeftButton, pos=position)
            QTest.qWait(30)

        for opener, closed in [("$('brushToggle')", "$('mobileSheet').hidden"),
                               ("$('erase')", "!eraserDialog.open")]:
            if 'erase' in opener:
                click_element(opener)
                assert js("mode==='erase' && !eraserDialog.open")
            click_element(opener)
            assert not js(closed)
            if 'erase' in opener:
                assert js("!$('closeEraser').getClientRects().length")
            click_element(opener)
            assert js(closed), 'Tapping the opener must close its panel'
            click_element(opener)
            click_element("$('undo')")
            assert js(closed), 'Outside toolbar click must close the panel'
            for native in (False, True):
                click_element(opener)
                result = js('''(()=>{
                    const capture=canvas.setPointerCapture, originalSend=send, actions=[];
                    canvas.setPointerCapture=()=>{};send=action=>actions.push(action);
                    try {
                        const event=new PointerEvent('pointerdown',{bubbles:true,cancelable:true,
                            pointerId:901,pointerType:'pen',clientX:innerWidth/2,clientY:innerHeight-4,pressure:.5});
                        if (''' + str(native).lower() + ''') canvas.onpointerdown(event);
                        else canvas.dispatchEvent(event);
                        const started=active===901;
                        finish(event);
                        return JSON.stringify({started,op:actions[0]?.op,closed:''' + closed + '''})
                    } finally {canvas.setPointerCapture=capture;send=originalSend}
                })()''')
                result = json.loads(result)
                assert result == dict(started=True, op='stroke' if 'brushToggle' in opener else 'erase', closed=True), result
        js("$('tool').onchange()")
        js("document.getElementById('zoom').value='1.5';document.getElementById('zoom').onchange();document.getElementById('viewport').scrollLeft=90;document.getElementById('viewport').scrollTop=130")
        snapshot = js("JSON.stringify({zoom:document.getElementById('zoom').value,x:document.getElementById('viewport').scrollLeft,y:document.getElementById('viewport').scrollTop})")
        js("document.querySelector('header button[aria-label=\"Notebook actions\"]').click();document.getElementById('hideTools').click();document.getElementById('restoreTools').click()")
        assert js("JSON.stringify({zoom:document.getElementById('zoom').value,x:document.getElementById('viewport').scrollLeft,y:document.getElementById('viewport').scrollTop})") == snapshot
        js("document.getElementById('zoom').value='fit';document.getElementById('zoom').onchange();document.getElementById('viewport').scrollLeft=0;document.getElementById('viewport').scrollTop=0")
        # The full-scene canvas can extend left of the phone in Move view;
        # place native mouse input inside its visible clipped paper instead.
        rect = json.loads(js("JSON.stringify(document.getElementById('paperWrap').getBoundingClientRect())"))
        target = view.focusProxy() or view
        point = qt.QPoint(int(rect['x'] + 60), int(rect['y'] + 60))
        assert js(f'document.elementFromPoint({point.x()},{point.y()})===canvas'), \
            ('Native mouse fixture does not hit visible ink', rect)
        QTest.mousePress(target, qt.Qt.MouseButton.LeftButton, pos=point)
        QTest.mouseMove(target, point + qt.QPoint(30, 40), delay=30)
        QTest.mouseRelease(target, qt.Qt.MouseButton.LeftButton, pos=point + qt.QPoint(30, 40))
        wait(lambda: len(book.page(0).strokes) == 1)
        stroke = book.page(0).strokes[0]
        assert stroke.tool == 12 and stroke.color == 6
        wait(lambda: js('busy') is False)
        js("document.getElementById('undo').click()")
        wait(lambda: not book.page(0).strokes)
        wait(lambda: js('busy') is False)
        js("document.getElementById('redo').click()")
        wait(lambda: len(book.page(0).strokes) == 1)
        wait(lambda: js('busy') is False)
        js("document.querySelector('header button[aria-label=\"Notebook actions\"]').click();document.getElementById('pagesToggle').click();document.querySelector('#mobileSheet button[onclick*=add-page]').click()")
        wait(lambda: len(book.pages) == 2)
        wait(lambda: js('busy') is False)
        assert js("document.getElementById('mobileSheet').hidden")
        # Every secondary control survives reparenting; layer/page actions go
        # through the actual command bridge and durable checkpoint.
        js("document.querySelector('header button[aria-label=\"Notebook actions\"]').click();document.getElementById('layersToggle').click();document.getElementById('layerName').value='Details';document.getElementById('addLayer').click()")
        wait(lambda: len(book.page(1).layers) == 2)
        wait(lambda: js('busy') is False)
        js("document.querySelector('header button[aria-label=\"Notebook actions\"]').click();document.getElementById('pagesToggle').click()")
        wait(lambda: js("document.querySelectorAll('.page-previews button').length") == 2)
        wait(lambda: js("[...document.querySelectorAll('.page-previews img')].every(img => Math.max(img.naturalWidth,img.naturalHeight) === 288)"))
        wait(lambda: js('busy') is False)
        js("document.getElementById('prev').click()")
        wait(lambda: editor.index == 0 and js('busy') is False)
        assert js("document.querySelector('.page-previews [aria-current=true]').dataset.page") == '0'
        assert js("document.querySelector('.page-jump input').value") == '1'
        js("document.querySelector('.page-previews [data-page=\"0\"]').click()")
        wait(lambda: editor.index == 0 and js('busy') is False)
        previous_second = book.pages[1].id
        js("document.querySelector('header button[aria-label=\"Notebook actions\"]').click();document.querySelector('.menu-add-page').click()")
        wait(lambda: len(book.pages) == 3 and js('busy') is False)
        assert editor.index == 1 and book.pages[2].id == previous_second
        assert not js("!!document.getElementById('renameNotebook')")
        restored = repository.open(key)
        assert restored.name == book.name and len(restored.page(0).strokes) == 1
        assert len(restored.page(2).layers) == 2
        # Titles remain plain text even with HTML/template-looking input.
        book.metadata['visibleName'] = '<img src=x onerror=alert(1)> __ICONS__'
        js(update_script(editor.state()))
        assert js("document.getElementById('title').textContent") == book.name
        assert not js("!!document.querySelector('#title img')")
        js("document.querySelector('header button[aria-label=\"Notebook actions\"]').click();document.getElementById('hideTools').click()")
        js(update_script(editor.state(), 'Synthetic save failure'))
        assert js("!document.getElementById('mobileNotice').hidden")
        js("document.querySelector('#mobileNotice button').click()")
        assert js("document.getElementById('mobileNotice').hidden")
        js("document.getElementById('restoreTools').click()")
        # Pin through the drawing toolbar, select with one tap, and open and
        # dismiss the drawer only on repeated taps of the same slot.
        js("$('brushToggle').click();document.querySelector('.brush-card[data-tool=\"17\"]').click();document.querySelector('.swatch[data-color=\"6\"]').click();document.querySelector('[data-width=\"3\"]').click();$('addBrushPreset').click()")
        wait(lambda: js("!!document.querySelector('[data-brush=\"17,6,3\"]')&&!busy"))
        js("$('brushToggle').click();$('brushToggle').click();document.querySelector('.swatch[data-color=\"7\"]').click();document.querySelector('[data-width=\"1\"]').click();$('addBrushPreset').click()")
        wait(lambda: js("!!document.querySelector('[data-brush=\"17,7,1\"]')&&!busy"))
        assert [entry['brush'] for entry in read_presets(Preferences(root / 'preferences').values[PREFERENCE])] == [[17, 6, 3], [17, 7, 1]]
        assert js("""[...document.querySelectorAll('.mobile-tools button')].slice(0,4)
            .map(b=>b.id || b.dataset.brush).join('/')==='brushToggle/17,6,3/17,7,1/addBrushPreset'
            && $('addBrushPreset').hidden
            && document.querySelector('.mobile-tools [data-preset]').getBoundingClientRect().top
                 === $('brushToggle').getBoundingClientRect().top""")
        blue_slot = 'document.querySelector(\'[data-brush="17,6,3"]\')'
        click_element(blue_slot)
        assert js(f"""$('mobileSheet').hidden && {blue_slot}.getAttribute('aria-pressed')==='true'
            && $('brushToggle').getAttribute('aria-pressed')==='false'
            && $('tool').value==='17' && $('color').value==='6' && $('width').value==='3'""")
        click_element(blue_slot)
        assert js(f"!$('mobileSheet').hidden && {blue_slot}.getAttribute('aria-expanded')==='true'")
        slot_ids = js("JSON.stringify([...document.querySelectorAll('[data-preset]')].map(b=>b.dataset.preset))")
        working_label = js("$('brushToggle').title")
        js("""document.querySelector('.swatch[data-color="10"]').click();
            document.querySelector('[data-width="2"]').click();
            document.querySelector('.brush-card[data-tool="16"]').click()""")
        wait(lambda: js('!busy'))
        blue_slot = 'document.querySelector(\'[data-brush="16,10,2"]\')'
        assert js(f"!$('mobileSheet').hidden && {blue_slot}.getAttribute('aria-expanded')==='true'")
        assert js("JSON.stringify([...document.querySelectorAll('[data-preset]')].map(b=>b.dataset.preset))") == slot_ids
        assert js("$('brushToggle').title") == working_label
        click_element("document.querySelector('[data-brush=\"17,7,1\"]')")
        assert js("$('color').value==='7' && $('width').value==='1' && $('mobileSheet').hidden")
        click_element(blue_slot)
        assert js("$('tool').value==='16' && $('color').value==='10' && $('width').value==='2'")
        click_element(blue_slot)
        assert [entry['brush'] for entry in read_presets(Preferences(root / 'preferences').values[PREFERENCE])] == [[16, 10, 2], [17, 7, 1]]
        QTest.qWait(150)
        view.grab().save(str(output / 'presets-drawer-390x844.png'))
        click_element(blue_slot)
        assert js("$('mobileSheet').hidden")
        QTest.qWait(50)
        view.grab().save(str(output / 'presets-390x844.png'))
        click_element(blue_slot)
        js("$('viewport').dispatchEvent(new PointerEvent('pointerdown',{bubbles:true}))")
        assert js("$('mobileSheet').hidden")
        click_element('document.querySelector(\'[data-brush="17,7,1"]\')')
        click_element(blue_slot, hold=True)
        assert js("$('brushPresetMenu').open && $('mobileSheet').hidden")
        assert js(f"{blue_slot}.getAttribute('aria-pressed')==='false' && $('color').value==='7'")
        QTest.qWait(50)
        view.grab().save(str(output / 'preset-delete-390x844.png'))
        click_element("document.querySelector('#brushPresetMenu button')")
        wait(lambda: js("!document.querySelector('[data-brush=\"16,10,2\"]')&&!busy"))
        assert js("!$('addBrushPreset').hidden && !$('brushPresetMenu').open")
        assert [entry['brush'] for entry in read_presets(Preferences(root / 'preferences').values[PREFERENCE])] == [[17, 7, 1]]
        js("$('addBrushPreset').click();$('addBrushPreset').click()")
        wait(lambda: js("!busy && document.querySelectorAll('[data-brush=\"17,7,1\"]').length===2"))
        presets = read_presets(Preferences(root / 'preferences').values[PREFERENCE])
        assert len(presets) == 2 and presets[0]['id'] != presets[1]['id']
        assert presets[0]['brush'] == presets[1]['brush'] == [17, 7, 1]
        assert js("document.querySelectorAll('.preset-buttons [data-preset]')[1].getAttribute('aria-pressed')==='true'")
        js("$('zoom').value='page';$('zoom').onchange();$('viewport').scrollTop=0")
        assert js("Math.abs($('paperWrap').getBoundingClientRect().top-$('viewport').getBoundingClientRect().top)<1")
        js("window.notebookViewportInsets([0,0,0]);showSwipePage()")
        assert js("window.notebookViewportInsets([0,84,34])")
        assert js("""(()=>{const button=$('swipeAddPage'), r=button.getBoundingClientRect();
            return !button.hidden && r.right<=innerWidth-84
              && document.elementFromPoint(r.x+r.width/2,r.y+r.height/2).closest('button')===button
              && $('viewport').getBoundingClientRect().right===innerWidth})()""")
        js("hideSwipePage();window.notebookNativeAction('pages')")
        wait(lambda: js("document.querySelectorAll('.page-previews button').length > 0"))
        assert js("""(()=>{const bounds=$('mobileSheet').getBoundingClientRect();
            return bounds.right<=innerWidth-84 && [...document.querySelectorAll('#mobileSheet button')]
              .filter(b=>b.getClientRects().length).every(b=>b.getBoundingClientRect().right<=innerWidth-84)})()""")
        view.grab().save(str(output / 'overview-safe-rail.png'))
        js("document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}))")
        view.resize(951, 669)
        wait(lambda: js("innerWidth===951"))
        js("resetViewportZoom()")
        for left, right in ((0, 84), (84, 0), (0, 0)):
            assert js(f"window.notebookViewportInsets([{left},{right},0])")
            wait(lambda: js(f"""(() => {{
                const viewport = $('viewport'), page = $('paperWrap').getBoundingClientRect();
                const usableLeft = viewport.getBoundingClientRect().left + {left};
                const usableRight = usableLeft + viewport.clientWidth - {left} - {right};
                return Math.abs(page.left - usableLeft) < 2 && Math.abs(page.right - usableRight) < 2;
            }})()"""))
        (output / 'mobile-ui.json').write_text(json.dumps(dict(status='passed', sizes=reports, toolbar=toolbar_reports,
            brush=12, color=6, real_mouse_input=True, undo=True, redo=True,
            focus_mode=True, view_preserved=True, stable_canvas_origin=True, error_visible=True,
            absent_fold_preserves_picker=True,
            pointer=pointer_report,
            input=input_report, native_previews=native_previews, pages=3, thumbnails=True, insert_after_current=True,
            layers=True, browser_owns_rename=True, recovery=True, errors=failures), indent=2))
        view.close()
        view.deleteLater()
        qt.QCoreApplication.sendPostedEvents(None, qt.QEvent.Type.DeferredDelete)
    print('Mobile layout, pressure/history, swipes, dropdown, thumbnails, page insertion, undo/redo and recovery passed.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--palm-only', action='store_true', help='Only check canvas selection and extra-contact handling.')
    parser.add_argument('--laptop-only', action='store_true', help='Check split tools, drawing coordinates and unfold restoration.')
    parser.add_argument('--native-only', action='store_true', help='Check native toolbar routing to canvas panels and commands.')
    parser.add_argument('--toolbar-only', action='store_true', help='Check actual narrow toolbar targets and scroll reachability only.')
    parser.add_argument('--header-only', action='store_true', help='Check canvas filename, drawing controls and library panels.')
    args = parser.parse_args()
    main(args.output, palm_only=args.palm_only, laptop_only=args.laptop_only, native_only=args.native_only,
         toolbar_only=args.toolbar_only, header_only=args.header_only)
