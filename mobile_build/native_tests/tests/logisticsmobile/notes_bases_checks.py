"""Exercise the installed Notes table, revision checks and touch-size controls."""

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
        "    order: [file.name, units]\n    sort: [{property: units, direction: DESC}]\n"
    )
    assert await owner.open_note("Supplies.base")
    editor = owner.embedded
    assert editor.kind == "base" and editor.owns_document_swipes
    web = editor.view
    await probe.wait_js(web, "document.querySelector('tbody button')?.textContent === 'Clips'")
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
    assert await owner.open_note("Supplies/Bolts.md")
