"""Dataview blocks in the shared worker: data arrays, metadata reruns and rendered notes.

The worker is the same script on desktop and mobile. These tests drive it through
the mobile host loop (`execute_views`) and the desktop reading view.
"""

import asyncio
import json
from pathlib import Path

from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.testing.stages import TestStage
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from features.notes_library.core.library import NotesLibrary
from features.notes_library.subfeatures.obsidian_compat.plugins.dataview.mobile.views import execute_views
from features.notes_library.subfeatures.obsidian_compat.plugins.dataview.file_access import ViewFiles
from features.notes_library.subfeatures.obsidian_compat.plugins.dataview.blocks import view_plan
from features.notes_library.subfeatures.obsidian_compat.plugins.dataview.js_runtime import worker_policy

TEST_STAGE = TestStage.REGRESSION

HOME = 'Collections/Tech/Tech.md'
TECH = 'Collections/Tech/'
SAMPLE = '''# 🤖 [[AI]]
```dataview
LIST
FROM ""
WHERE startswith(file.folder, this.file.folder + "/AI")
AND file.folder != this.file.folder
AND file.name = regexreplace(file.folder, "^.*/", "")
SORT file.folder ASC
```

# 🎮 [[Consoles]]
```dataviewjs
const target = "Consoles";
const baseFolder = dv.current().file.folder + "/" + target;

let pages = dv.pages()
  .where(p =>
    p?.file?.folder &&
    p.file.folder.startsWith(baseFolder) &&
    p.file.name === p.file.folder.split("/").pop() &&
    p.file.name !== target
  )
  .array();

pages.sort((a, b) =>
  a.file.folder.localeCompare(b.file.folder, undefined, { numeric: true, sensitivity: "base" })
);

dv.list(pages.map(p => dv.fileLink(p.file.path)));
```

# 💻 [[Operating Systems (PC)]]
```dataviewjs
const target = "Operating Systems (PC)";
const baseFolder = dv.current().file.folder + "/" + target;
const baseDepth = baseFolder.split("/").length;

let pages = dv.pages()
  .where(p =>
    p?.file?.folder &&
    p.file.folder.startsWith(baseFolder) &&
    p.file.folder.split("/").length === baseDepth + 1 &&
    p.file.name === p.file.folder.split("/").pop() &&
    p.file.name !== target
  )
  .array();

pages.sort((a, b) =>
  a.file.folder.localeCompare(b.file.folder, undefined, {
    numeric: true,
    sensitivity: "base"
  })
);

dv.list(pages.map(p => dv.fileLink(p.file.path)));
```
'''
SAMPLE += '\n# 🧰 [[Software]]\n' + SAMPLE[SAMPLE.index('```dataviewjs\nconst target = "Operating'):].replace(
    'const target = "Operating Systems (PC)";', 'const target = "Software";')

FIXTURE = [TECH + name for name in (
    'AI.md', 'Consoles.md', 'Software.md',
    'AI/ChatGPT/ChatGPT.md', 'AI/ChatGPT/Prompts.md', 'AI/Claude/Claude.md', 'AI/Claude/Agents/Agents.md',
    'AI/Stable Diffusion/Stable Diffusion.md', 'AI/Notes.md',
    'Consoles/Consoles.md', 'Consoles/Game Boy 10/Game Boy 10.md', 'Consoles/Game Boy 2/Game Boy 2.md',
    'Consoles/PlayStation 5/PlayStation 5.md', 'Consoles/PlayStation 5/Games/Games.md',
    'Consoles/PlayStation 5/Manual.md',
    'Operating Systems (PC)/Operating Systems (PC).md', 'Operating Systems (PC)/Windows 11/Windows 11.md',
    'Operating Systems (PC)/Linux/Linux.md', 'Operating Systems (PC)/Linux/Kernel.md',
    'Operating Systems (PC)/Linux/Distros/Distros.md', 'Operating Systems (PC)/macOS 10/macOS 10.md',
    'Operating Systems (PC)/macOS 9/macOS 9.md',
    'Software/Software.md', 'Software/Blender/Blender.md', 'Software/Blender/Addons/Addons.md',
    'Software/App 10/App 10.md', 'Software/App 9/App 9.md', 'Software/Readme.md',
)] + ['Elsewhere/AI/Other/Other.md', 'Elsewhere/Consoles/Wii/Wii.md', 'Software/Outside/Outside.md']

EXPECTED_SAMPLE = '''# 🤖 [[AI]]

- [ChatGPT](<AI/ChatGPT/ChatGPT.md>)
- [Claude](<AI/Claude/Claude.md>)
- [Agents](<AI/Claude/Agents/Agents.md>)
- [Stable Diffusion](<AI/Stable%20Diffusion/Stable%20Diffusion.md>)

# 🎮 [[Consoles]]

- [Game Boy 2](<Consoles/Game%20Boy%202/Game%20Boy%202.md>)
- [Game Boy 10](<Consoles/Game%20Boy%2010/Game%20Boy%2010.md>)
- [PlayStation 5](<Consoles/PlayStation%205/PlayStation%205.md>)
- [Games](<Consoles/PlayStation%205/Games/Games.md>)

# 💻 [[Operating Systems (PC)]]

- [Linux](<Operating%20Systems%20(PC)/Linux/Linux.md>)
- [macOS 9](<Operating%20Systems%20(PC)/macOS%209/macOS%209.md>)
- [macOS 10](<Operating%20Systems%20(PC)/macOS%2010/macOS%2010.md>)
- [Windows 11](<Operating%20Systems%20(PC)/Windows%2011/Windows%2011.md>)

# 🧰 [[Software]]

- [App 9](<Software/App%209/App%209.md>)
- [App 10](<Software/App%2010/App%2010.md>)
- [Blender](<Software/Blender/Blender.md>)
'''

DATA_ARRAY = r'''
const all = dv.pages('"Shelf"');
const out = {};
out.length = all.length;
out.where = all.where(p => p.file.name.startsWith("B")).file.name.array();
out.filter = all.filter(p => p.file.size > 0).length;
out.map = all.map(p => p.file.name.length).array();
out.flatMap = all.flatMap(p => [p.file.name, p.file.ext]).limit(4).array();
out.sortDesc = all.sort(p => p.file.name, "desc").file.name.array();
out.sortCompare = all.sort(p => p.file.name, "asc", (a, b) => a.length - b.length || a.localeCompare(b)).file.name.array();
const inPlace = dv.array([3, 1, 2]); inPlace.sortInPlace(); out.sortInPlace = inPlace.array();
out.groupBy = all.groupBy(p => p.file.folder).map(g => g.key + "=" + g.rows.length).array();
out.distinct = dv.array([1, 2, 2, 3, 1]).distinct().array();
out.distinctKey = all.distinct(p => p.file.folder).length;
out.limit = all.limit(2).length;
out.slice = all.slice(1, 3).file.name.array();
out.first = all.first().file.name;
out.last = all.last().file.name;
out.index = all[1].file.name;
out.iterate = [...all].length;
out.values = all.values.length;
out.forEach = (() => { let n = 0; all.forEach(() => n++); return n; })();
out.some = all.some(p => p.file.name === "Apple");
out.every = all.every(p => p.file.folder.startsWith("Shelf"));
out.none = all.none(p => p.file.name === "Missing");
out.includes = dv.array(["a", "b"]).includes("b");
out.join = dv.array(["a", "b"]).join(" + ");
out.concat = dv.array([1]).concat([2, 3]).concat(dv.array([4])).array();
out.mutate = dv.array([{n: 1}]).mutate(row => row.n += 1).array()[0].n;
out.indexOf = dv.array([5, 6, 7]).indexOf(6);
out.find = all.find(p => p.file.name === "Cherry").file.path;
out.swizzle = all.file.folder.distinct().array();
out.to = all.to("file").name.limit(1).array();
out.isArray = [dv.isArray(all), dv.isArray([]), dv.isArray("x")];
out.page = dv.page("Cherry").file.path;
out.current = dv.current().file.name;
out.link = dv.fileLink("Shelf/Apple.md", false, "Shown").display;
out.compare = [dv.compare(1, 2), dv.equal("a", "a"), dv.compare(null, 0)];
out.json = JSON.parse(JSON.stringify(dv.array([1, 2])));
dv.paragraph(JSON.stringify(out));
'''


class QtWeb:
    """The mobile host's WebView interface over a viewless QtWebEngine page."""

    def __init__(self, test):
        from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
        self.app = qt.QApplication.instance()
        profile = QWebEngineProfile(self.app)
        self.page = QWebEnginePage(profile, self.app)
        self.page.destroyed.connect(profile.deleteLater)
        test.addCleanup(self.page.deleteLater)
        loaded = []
        self.page.loadFinished.connect(loaded.append)
        self.page.setHtml(worker_policy('<!doctype html><meta http-equiv="Content-Security-Policy" '
                                        'content="default-src \'none\';"><body></body>'))
        self.page.setVisible(True)
        test.wait_until(lambda: loaded, timeout=10)

    async def _result(self, values):
        while not values:
            self.app.processEvents()
            await asyncio.sleep(0.002)
        return values[0]

    def evaluate_javascript(self, script):
        values = []
        self.page.runJavaScript(script, values.append)
        return self._result(values)


class DataViewWorkerTests(QtTestCase):
    def setUp(self):
        self.app = qt.QApplication.instance() or qt.QApplication([])

    def library(self, directory, files):
        root = Path(directory)
        for name, text in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text, encoding='utf-8')
        library = NotesLibrary(LocalFiles(root))
        self.addCleanup(library.close)
        return library

    def render(self, library, path, source, requests=None):
        plan = view_plan(source)
        original = ViewFiles.request

        def request(files, message, **kwargs):
            if requests is not None:
                requests.append(message['kind'])
            return original(files, message, **kwargs)

        from unittest.mock import patch
        with patch.object(ViewFiles, 'request', request):
            return asyncio.run(asyncio.wait_for(
                execute_views(QtWeb(self), library, path, plan, valid=lambda: True), timeout=30))

    def test_user_sample_note_renders_every_block(self):
        with self.temporary_directory() as directory:
            files = {name: '# ' + Path(name).stem + '\n' for name in FIXTURE}
            files[HOME] = SAMPLE
            requests = []
            rendered = self.render(self.library(directory, files), HOME, SAMPLE, requests)
        normalized = '\n'.join(line for line in rendered.splitlines() if line.strip()) + '\n'
        expected = '\n'.join(line for line in EXPECTED_SAMPLE.splitlines() if line.strip()) + '\n'
        self.assertEqual(normalized, expected)
        # Names and folders were enough: no block asked for note metadata.
        self.assertNotIn('pages', requests)
        self.assertEqual(requests.count('query'), 1)

    def test_concatenated_wikilinks_keep_their_links_and_surrounding_text(self):
        source = r'''```dataviewjs
dv.list(["\u2003" + dv.fileLink("Shelf/Prompt Tools.md"),
  "<b> [[Prompt Tools#How to use|Tools]] and [[Other|More]]",
  "[[Missing]] [[javascript:alert(1)]]"]);
```
'''
        with self.temporary_directory() as directory:
            files = {'Shelf/Home.md': source, 'Shelf/Prompt Tools.md': '# How to use', 'Shelf/Other.md': '# Other'}
            rendered = self.render(self.library(directory, files), 'Shelf/Home.md', source)
        self.assertIn('- \u2003[Prompt Tools](<Prompt%20Tools.md>)', rendered)
        self.assertIn(r'\<b\> [Tools](<Prompt%20Tools.md#How%20to%20use>) and [More](<Other.md>)', rendered)
        self.assertIn(r'\[\[Missing\]\] \[\[javascript:alert\(1\)\]\]', rendered)

    def test_data_array_members(self):
        with self.temporary_directory() as directory:
            files = {'Shelf/Apple.md': 'a', 'Shelf/Banana.md': 'bb', 'Shelf/Bowl/Blueberry.md': 'ccc',
                     'Shelf/Cherry.md': 'dddd', 'Home.md': 'home'}
            rendered = self.render(self.library(directory, files), 'Home.md',
                                   '```dataviewjs\n' + DATA_ARRAY + '\n```\n')
        self.assertNotIn('Data view error', rendered)
        text = rendered.strip().replace('\\', '')
        out = json.loads(text)
        self.assertEqual(out['length'], 4)
        self.assertEqual(out['where'], ['Banana', 'Blueberry'])
        self.assertEqual(out['filter'], 4)
        self.assertEqual(out['map'], [5, 6, 9, 6])
        self.assertEqual(out['flatMap'], ['Apple', 'md', 'Banana', 'md'])
        self.assertEqual(out['sortDesc'], ['Cherry', 'Blueberry', 'Banana', 'Apple'])
        self.assertEqual(out['sortCompare'], ['Apple', 'Banana', 'Cherry', 'Blueberry'])
        self.assertEqual(out['sortInPlace'], [1, 2, 3])
        self.assertEqual(out['groupBy'], ['Shelf=3', 'Shelf/Bowl=1'])
        self.assertEqual(out['distinct'], [1, 2, 3])
        self.assertEqual(out['distinctKey'], 2)
        self.assertEqual((out['limit'], out['slice']), (2, ['Banana', 'Blueberry']))
        self.assertEqual((out['first'], out['last'], out['index']), ('Apple', 'Cherry', 'Banana'))
        self.assertEqual((out['iterate'], out['values'], out['forEach']), (4, 4, 4))
        self.assertEqual((out['some'], out['every'], out['none'], out['includes']), (True, True, True, True))
        self.assertEqual(out['join'], 'a + b')
        self.assertEqual(out['concat'], [1, 2, 3, 4])
        self.assertEqual((out['mutate'], out['indexOf']), (2, 1))
        self.assertEqual(out['find'], 'Shelf/Cherry.md')
        self.assertEqual(out['swizzle'], ['Shelf', 'Shelf/Bowl'])
        self.assertEqual(out['to'], ['Apple'])
        self.assertEqual(out['isArray'], [True, True, False])
        self.assertEqual((out['page'], out['current'], out['link']), ('Shelf/Cherry.md', 'Home', 'Shown'))
        self.assertEqual(out['compare'], [-1, True, -1])
        self.assertEqual(out['json'], [1, 2])

    def test_metadata_fields_rerun_the_block_once_with_note_metadata(self):
        script = r'''
const rated = dv.pages('"Shelf"').where(p => p.rating >= 3).sort(p => p.rating, "desc");
dv.table(["Note", "Rating", "Tags"], rated.map(p => [p.file.link, p.rating, p.file.etags]));
dv.list(dv.pages("#fruit/red").file.link);
dv.list(dv.pages("[[Cherry]]").file.name);
dv.paragraph(dv.page("Cherry").file.inlinks.length + " " + dv.current().file.outlinks.length);
dv.header(3, dv.page("Apple 2024-03-01").file.day);
'''
        with self.temporary_directory() as directory:
            files = {
                'Shelf/Apple 2024-03-01.md': '---\nrating: 3\ntags: [fruit/red]\n---\nLike [[Cherry]].\n',
                'Shelf/Banana.md': '---\nrating: 1\n---\nplain\n',
                'Shelf/Cherry.md': '---\nrating: 5\ntags: [fruit/red, stone]\n---\n',
                'Home.md': 'See [[Cherry]] and [[Banana]].\n',
            }
            requests = []
            rendered = self.render(self.library(directory, files), 'Home.md',
                                   '```dataviewjs\n' + script + '\n```\n', requests)
        self.assertNotIn('Data view error', rendered)
        self.assertEqual(requests.count('pages'), 1)
        self.assertIn('| [Cherry](<Shelf/Cherry.md>) | 5 | \\#fruit/red, \\#stone |', rendered)
        self.assertIn('| [Apple 2024\\-03\\-01](<Shelf/Apple%202024-03-01.md>) | 3 | \\#fruit/red |', rendered)
        self.assertNotIn('Banana](', rendered.split('\n\n')[0])
        self.assertIn('- [Apple 2024\\-03\\-01](<Shelf/Apple%202024-03-01.md>)\n- [Cherry](<Shelf/Cherry.md>)\n', rendered)
        self.assertIn('- Home\n- Apple 2024\\-03\\-01\n', rendered)
        self.assertIn('2 2', rendered)
        self.assertIn('### March 01, 2024', rendered)

    def test_query_results_render_tables_groups_and_inline_errors(self):
        source = ('```dataview\nTABLE rating AS "Rating", missing FROM "Shelf" SORT file.name\n```\n\n'
                  '```dataview\nLIST FROM "Shelf" GROUP BY rating > 2 AS Good\n```\n\n'
                  '```dataview\nLIST "x" + rating FROM "Shelf" WHERE rating = 1\n```\n\n'
                  '```dataview\nLIST FROM "Nowhere"\n```\n\n'
                  '```dataview\nLIST WHERE nosuch(1)\n```\n\n'
                  '```dataviewjs\nawait dv.execute("LIST FROM \\"Shelf\\" LIMIT 1");\n'
                  'const result = await dv.query("TABLE rating FROM \\"Shelf\\"");\n'
                  'dv.paragraph(result.successful + " " + result.value.headers.join("/"));\n```\n')
        with self.temporary_directory() as directory:
            files = {'Shelf/Apple.md': '---\nrating: 3\n---\n', 'Shelf/Banana.md': '---\nrating: 1\n---\n',
                     'Home.md': source}
            rendered = self.render(self.library(directory, files), 'Home.md', source)
        self.assertIn('| File | Rating | missing |\n| --- | --- | --- |\n'
                      '| [Apple](<Shelf/Apple.md>) | 3 | \\- |\n| [Banana](<Shelf/Banana.md>) | 1 | \\- |', rendered)
        self.assertIn('- false\n    - [Banana](<Shelf/Banana.md>)\n- true\n    - [Apple](<Shelf/Apple.md>)', rendered)
        self.assertIn('- [Banana](<Shelf/Banana.md>): x1', rendered)
        self.assertIn('No results to show\\.', rendered)
        self.assertIn('Data view error: Unknown function "nosuch"\\.', rendered)
        self.assertIn('- [Apple](<Shelf/Apple.md>)\n\ntrue File/rating', rendered)

    def test_desktop_reading_view_renders_query_blocks_without_saving_output(self):
        from features.notes_library.browser.desktop.window import NotesLibraryWindow
        with self.temporary_directory() as directory:
            root = Path(directory)
            for name in FIXTURE:
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text('# note\n')
            (root / HOME).write_text(SAMPLE)
            window = NotesLibraryWindow(lambda: LocalFiles(root), 'Data views')
            window.show()
            self.wait_until(lambda: not window.progress.busy)
            window.open_note(HOME, remember=False)
            self.wait_until(lambda: window.viewer.view_output is not None
                            and 'Loading data view' not in window.viewer.view_output, timeout=30)
            rendered = window.viewer.view_output
            self.assertNotIn('Data view error', rendered)
            for line in EXPECTED_SAMPLE.splitlines():
                if line.startswith('- '):
                    self.assertIn(line, rendered)
            self.assertIn('Stable Diffusion', window.viewer.browser.toPlainText())
            self.assertEqual(window.viewer.markdown_text(), SAMPLE)
            self.assertEqual((root / HOME).read_text(), SAMPLE)
            window.close()
