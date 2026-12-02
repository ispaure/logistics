"""Exercise the Notes Canvas in the installed application's WebView."""

import json
from unittest.mock import AsyncMock, patch

from commonUtils.testing.stages import TestStage
from .fixtures import capture_window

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
    await capture_window(probe, evidence / 'notes-json-canvas.png')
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
    with patch.object(probe.main_window, 'dialog', new=AsyncMock(return_value='discard')):
        assert await owner.open_note('Home.md')
    assert editor.closed and editor.source is None and editor.resource.closed
