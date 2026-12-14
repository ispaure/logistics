"""Exercise the Notes Canvas in the installed application's WebView."""

import json
from unittest.mock import AsyncMock, patch

from commonUtils.testing.stages import TestStage
from .fixtures import capture_window
from .neural_view_checks import pinch

TEST_STAGE = TestStage.REGRESSION


async def check_json_canvas(probe, owner, root, evidence):
    def node(identity, kind, x, y, width, height, **fields):
        return dict(id=identity, type=kind, x=x, y=y, width=width, height=height, **fields)

    path = root / 'Routes.canvas'
    path.write_text(json.dumps({'nodes': [
        node('group', 'group', -40, -60, 590, 285, label='Fieldwork', color='4'),
        node('draft', 'text', 0, 0, 200, 110, text='Visit the site', extension={'keep': 9}),
        node('note', 'file', 310, 60, 200, 110, file='Projects/Tech.md'),
    ], 'edges': [dict(id='next', fromNode='draft', toNode='note', label='Next')]}))
    assert await owner.open_note('Routes.canvas')
    editor = owner.embedded
    assert editor.kind == 'canvas' and not owner.sidebar.opening_swipes_enabled()
    await probe.wait_js(editor.web, 'window.board?.model?.nodes?.size===3')
    await probe.wait_js(editor.web, "Array.from(board.pictures.values()).some(v=>v.text?.includes('Technology'))")
    assert editor.ready and owner.notice.text != 'Canvas could not load.', owner.notice.text
    await editor.web.evaluate_javascript("cardSettings(board.model.nodes.get('draft')); true")
    await probe.wait_js(editor.web, "dialog.open && !$('fields').querySelector('textarea') && !!$('fields').querySelector('.colors')")
    await editor.web.evaluate_javascript("cardSettings(board.model.nodes.get('group')); true")
    await probe.wait_js(editor.web, "dialog.open && !!$('fields').querySelector('input:not([type])') && document.activeElement.tagName === 'BUTTON'")
    await editor.web.evaluate_javascript("dialog.close(); true")
    await capture_window(probe, evidence / 'notes-json-canvas.png')
    gesture = await pinch(editor.web, probe._is_apple(), 'window.board.camera.z')
    await editor.web.evaluate_javascript("""
        board.pick('draft'); board.fit(board.selected);
        document.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true}));
        document.getElementById('undo').click();
        document.getElementById('redo').click();
        """)
    assert await editor.save()
    row = json.loads(path.read_text())['nodes'][1]
    assert row['id'] == 'draft' and row['x'] == 2 and row['extension'] == {'keep': 9}
    await editor.web.evaluate_javascript("board.move(9,0)")
    path.write_text('{"outside":true}')
    assert not await editor.save()
    await editor.flush()
    assert editor.dirty and json.loads(path.read_bytes()) == {'outside': True}
    with patch('mobile.app.composition.notes.prompt_choose', new=AsyncMock(return_value='discard')):
        assert await owner.open_note('Home.md')
    assert editor.closed and editor.source is None and editor.resource.closed

    from features.notes_library.core.documents import new_document_data
    (root / 'Brush.bettercanvas').write_bytes(new_document_data('bettercanvas'))
    assert await owner.open_note('Brush.bettercanvas')
    brush = owner.embedded
    await probe.wait_js(brush.web, "board.model?.writable && !!$('inkPen').querySelector('svg path')")
    await brush.web.evaluate_javascript("$('inkPen').click(); true")
    await probe.wait_js(brush.web, "ink.active && $('inkPanel').hidden")
    await brush.web.evaluate_javascript("$('inkPen').click(); true")
    await probe.wait_js(brush.web, "ink.active && !$('inkPanel').hidden")
    await capture_window(probe, evidence / 'notes-bettercanvas-brush.png')
    await brush.web.evaluate_javascript("setDrawing(false); addCard('heading'); true")
    await probe.wait_js(brush.web, "!dialog.open && board.model.nodes.get([...board.selected][0])?.type === 'heading'")
    await brush.web.evaluate_javascript("board.edit(); true")
    await probe.wait_js(brush.web, "inPlace.open && inPlace.input.value === 'Heading'")
    await brush.web.evaluate_javascript("closeInPlace(); true")

    large = root / 'Large.canvas'
    count = 2048
    cards = [node(str(i), 'text', (i % 64) * 240 - 7500, (i // 64) * 140 - 2100,
                  180, 95, text=f'Station {i}') for i in range(count)]
    lines = [dict(id=f'e{i}', fromNode=str(i - 1), toNode=str(i), label=f'Route {i}')
             for i in range(1, count)]
    large.write_text(json.dumps(dict(nodes=cards, edges=lines)))
    try:
        assert await owner.open_note('Large.canvas')
        board = owner.embedded
        await probe.wait_js(board.web, 'window.board?.model?.nodes.size===2048 && board.model.edges.size===2047')
        await board.web.evaluate_javascript("board.pick('2047'); board.fit(board.selected); board.move(2,0)")
        assert await board.save()
        assert json.loads(large.read_bytes())['nodes'][-1]['x'] == cards[-1]['x'] + 2
        assert await owner.open_note('Home.md')
        return dict(cards=count, edges=len(lines), pinch=gesture, conflict_draft_retained=True)
    finally:
        large.unlink(missing_ok=True)
