"""Exercise the installed Notes table, revision checks and touch-size controls."""

import asyncio

from commonUtils.testing.stages import TestStage
from .fixtures import capture_window

TEST_STAGE = TestStage.REGRESSION


async def check_bases(probe, owner, root, evidence):
    folder = root / "Supplies"
    folder.mkdir(exist_ok=True)
    for name, units in [("Bolts", 4), ("Clips", 16)]:
        (folder / (name + ".md")).write_text(f"---\nunits: {units}\n---\nPacking list\n")
    base = root / "Supplies.base"
    base.write_text(
        'filters: file.inFolder("Supplies")\nviews:\n  - type: table\n    name: Stock\n'
        "    order: [file.name, units, file.path, file.folder, file.size]\n"
        "    columnSize: {file.name: 160, units: 160, file.path: 570, file.folder: 570, file.size: 160}\n"
        "    sort: [{property: units, direction: DESC}]\n"
    )
    assert await owner.open_note("Supplies.base")
    editor = owner.embedded
    assert editor.kind == "base" and editor.owns_document_swipes
    web = editor.view
    try:
        await probe.wait_js(web, "document.querySelector('tbody button')?.textContent === 'Clips'")
    except AssertionError as error:
        await capture_window(probe, evidence / "notes-bases-load-error.png")
        state = await web.evaluate_javascript("""JSON.stringify({
            ready:document.readyState, bridge:!!window.Base, status:document.getElementById('status')?.textContent,
            first:document.querySelector('tbody button')?.textContent, title:document.title
        })""")
        raise AssertionError(
            f"Base startup model rows={editor.model['total']}, error={editor.model['error']!r}, "
            f"ready={editor.ready}, notice={owner.notice.text!r}, DOM={state}"
        ) from error
    assert not owner.sidebar.opening_swipes_enabled()
    assert await web.evaluate_javascript("""(() => {
        const cell = document.querySelector('tbody button'), area = cell.getBoundingClientRect();
        const target = document.elementFromPoint(area.left + 12, area.top + area.height / 2);
        if (target !== cell || (matchMedia('(pointer:coarse)').matches && area.height < 44)) return false;
        const pane = document.getElementById('results'), toolbar = document.querySelector('header');
        const anchor = toolbar.getBoundingClientRect().left;
        pane.scrollLeft = 110;
        const scrolled = pane.scrollLeft > 0 && toolbar.getBoundingClientRect().left === anchor;
        pane.scrollLeft = 0;
        return scrolled;
    })()""")
    await capture_window(probe, evidence / "notes-bases-table.png")
    await web.evaluate_javascript("document.querySelectorAll('thead button')[1].click()")
    await probe.wait_js(web, "document.querySelector('tbody button')?.textContent === 'Bolts'")
    await web.evaluate_javascript(
        "const first = document.querySelector('tbody button'); first.focus();"
        "first.dispatchEvent(new KeyboardEvent('keydown', {key:'ArrowRight',bubbles:true}));"
        "document.activeElement.click()"
    )
    await probe.wait_js(web, "document.querySelector('dialog').open")
    await web.evaluate_javascript(
        "const input=document.querySelector('dialog textarea');input.value='7';"
        "input.dispatchEvent(new Event('input',{bubbles:true}));document.getElementById('apply').click()"
    )
    await probe.wait_js(web, "!document.querySelector('dialog').open")
    assert "units: 7" in (folder / "Bolts.md").read_text()
    await web.evaluate_javascript("document.querySelector('tbody button.open').click()")
    async with asyncio.timeout(20):
        while owner.path != "Supplies/Bolts.md" or not editor.closed:
            await asyncio.sleep(.05)
