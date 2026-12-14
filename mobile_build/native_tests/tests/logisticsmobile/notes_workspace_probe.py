"""Installed Canvas, Bases and Neural view checks with an independent synthetic vault per feature."""

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import traceback

from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.testing.stages import TestStage
from features.notes_library.mobile.library_sessions import open_library_session
from .notes_library_probe import NotesLibraryProbe
from .notes_canvas_checks import check_json_canvas
from .notes_bases_checks import check_bases
from .neural_view_checks import check_neural_view

TEST_STAGE = TestStage.REGRESSION


class NotesWorkspaceProbe(NotesLibraryProbe):
    async def probe(self):
        cache = Path(self.paths.cache)
        evidence = cache / 'viewer-layout'
        evidence.mkdir(exist_ok=True)
        report = {}
        for name, check, budget in (('canvas', check_json_canvas, 45), ('bases', check_bases, 45),
                                    ('neural_view', check_neural_view, 110)):
            owner = None
            with TemporaryDirectory(dir=cache) as vault:
                root = Path(vault)
                (root / '.obsidian').mkdir()
                (root / 'Projects').mkdir()
                (root / 'Home.md').write_text('# Welcome')
                (root / 'Projects/Tech.md').write_text('# Technology')
                try:
                    async with asyncio.timeout(budget):
                        owner = await open_library_session(self, LocalFiles(root), '', 'files')
                        assert await owner.open_note('Home.md')
                        report[name] = await check(self, owner, root, evidence) or True
                except Exception:
                    report[name] = {'error': traceback.format_exc()}
                finally:
                    if owner is not None:
                        owner.dispose()
                    (evidence / 'notes-workspace-progress.json').write_text(json.dumps(report, indent=2))
        failures = [name for name, value in report.items() if isinstance(value, dict) and 'error' in value]
        report['success'] = not failures
        if failures:
            report['error'] = '; '.join(f"{name}: {report[name]['error'].splitlines()[-1]}" for name in failures)
        (cache / 'notes-workspace-result.json').write_text(json.dumps(report, indent=2))


def main():
    return NotesWorkspaceProbe('Notes workspace QA', 'io.github.ispaure.logisticsnotebookqa')
