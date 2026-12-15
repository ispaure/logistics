"""Dataview query blocks: DQL parsing, evaluation, functions, sources and page metadata."""

from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.testing.stages import TestStage
from features.notes_library.core.library import NotesLibrary
from features.notes_library.subfeatures.obsidian_compat.plugins.dataview.dql.evaluate import Evaluation, run_query
from features.notes_library.subfeatures.obsidian_compat.plugins.dataview.dql.parser import (Column, FolderSource, Query, SourceNot,
                                                                         parse_expression, parse_query)
from features.notes_library.subfeatures.obsidian_compat.plugins.dataview.file_access import ViewFiles
from features.notes_library.subfeatures.obsidian_compat.plugins.dataview.blocks import view_plan
from features.notes_library.subfeatures.obsidian_compat.plugins.dataview.values import DQLError, Link

TEST_STAGE = TestStage.REGRESSION

HOME = 'Collections/Tech/Tech.md'
AI_QUERY = '''LIST
FROM ""
WHERE startswith(file.folder, this.file.folder + "/AI")
AND file.folder != this.file.folder
AND file.name = regexreplace(file.folder, "^.*/", "")
SORT file.folder ASC
'''
NOTES = {
    'Collections/Tech/AI/ChatGPT/ChatGPT.md': '---\nrating: 4\ntags: [ai/chat, tool]\nreleased: 2022-11-30\n---\nSee [[Claude]].\n',
    'Collections/Tech/AI/ChatGPT/Prompts.md': '---\nrating: 2\n---\nPrompts for [[ChatGPT]].\n',
    'Collections/Tech/AI/Claude/Claude.md': '---\nrating: 5\ntags: [ai/chat]\nrelated: "[[ChatGPT]]"\n---\nLinks to [[ChatGPT]] and [[Agents]].\n',
    'Collections/Tech/AI/Claude/Agents/Agents.md': '---\nrating: 3\ntags: [ai/agents]\n---\nNo links.\n',
    'Collections/Tech/AI/Stable Diffusion/Stable Diffusion.md': '---\nrating: 4\ntags: [ai/images, tool]\n---\n#art body tag\n',
    'Collections/Tech/AI/Notes.md': 'Loose notes.\n',
    'Collections/Tech/AI.md': 'The AI hub.\n',
    'Elsewhere/AI/Other/Other.md': '---\nrating: 1\n---\nOutside the hub.\n',
    'Journal/2024-01-05.md': 'A daily note.\n',
}


def fixture_library(directory, notes=NOTES, home_text='# Tech\n'):
    root = Path(directory)
    for name, text in dict(notes, **{HOME: home_text}).items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding='utf-8')
    library = NotesLibrary(LocalFiles(root))
    return library


def link_paths(value):
    return [item['id']['$link'] for item in value['items']]


class DQLParserTests(unittest.TestCase):
    def test_sample_query_parses_into_ordered_commands(self):
        query = parse_query(AI_QUERY)
        self.assertIsInstance(query, Query)
        self.assertEqual((query.kind, query.without_id, query.columns), ('list', False, ()))
        self.assertEqual([command[0] for command in query.commands], ['from', 'where', 'sort'])
        self.assertEqual(query.commands[0][1], FolderSource(''))
        self.assertFalse(query.commands[2][1][0][1])

    def test_table_columns_aliases_without_id_and_sources(self):
        query = parse_query('TABLE WITHOUT ID file.name AS "Name", rating AS Score, length(file.tags)\n'
                            'FROM "A" AND -("A/Old" OR #draft)\n// a comment line\nSORT rating DESC, file.name')
        self.assertTrue(query.without_id)
        self.assertEqual([column.name for column in query.columns], ['Name', 'Score', 'length(file.tags)'])
        self.assertIsInstance(query.columns[0], Column)
        self.assertIsInstance(query.commands[0][1].right, SourceNot)
        self.assertEqual([descending for _, descending in query.commands[1][1]], [True, False])

    def test_identifiers_with_dashes_lambdas_and_word_arguments(self):
        evaluation = Evaluation(None, now=datetime(2026, 12, 14, 9, 30))
        self.assertEqual(evaluation.evaluate(parse_expression('map([1, 2], (x) => x * 10)'), None), [10, 20])
        self.assertEqual(evaluation.evaluate(parse_expression('date(today)'), None), date(2026, 12, 14))
        self.assertEqual(evaluation.evaluate(parse_expression('date(today) + dur(2 days)'), None), date(2026, 12, 16))
        self.assertEqual(evaluation.evaluate(parse_expression('reduce([1, 2, 3], (a, b) => a + b)'), None), 6)

    def test_syntax_errors_name_the_problem(self):
        for source, message in (('LIST WHERE (', 'ended unexpectedly'), ('SELECT x', 'starts with LIST'),
                                ('CALENDAR file.day', 'CALENDAR'), ('LIST FROM 42', 'source'),
                                ('LIST WHERE a ~ b', 'Unexpected character'), ('', 'Empty')):
            with self.subTest(source=source), self.assertRaises(DQLError) as caught:
                parse_query(source)
            self.assertIn(message, str(caught.exception))
        with self.assertRaises(DQLError):
            parse_query('LIST WHERE ' + '(' * 100 + '1' + ')' * 100)


class DQLFunctionTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.library = fixture_library(directory.name)
        self.addCleanup(self.library.close)
        files = ViewFiles(self.library, HOME)
        self.evaluation = Evaluation(files.pages(lambda: False), now=datetime(2026, 12, 14, 15, 5))

    def value(self, source):
        return self.evaluation.evaluate(parse_expression(source), None)

    def test_function_table(self):
        cases = {
            'startswith("Collections/Tech/AI", "Collections")': True,
            'endswith("ChatGPT.md", ".md")': True,
            'contains("Stable Diffusion", "Diff")': True,
            'contains(list("Hello", "Goodbye"), "Good")': True,
            'econtains(list("Hello", "Goodbye"), "Good")': False,
            'icontains("ChatGPT", "chatgpt")': True,
            'contains({a: 1}, "a")': True,
            'regexreplace("a/b/Claude", "^.*/", "")': 'Claude',
            'regexreplace("2024-01-05", "(\\d+)-(\\d+)-(\\d+)", "$3.$2.$1")': '05.01.2024',
            'regexmatch("\\d+", "123")': True,
            'regexmatch("\\d+", "123a")': False,
            'regextest("\\d", "a1")': True,
            'lower("AbC")': 'abc',
            'upper("AbC")': 'ABC',
            'replace("a-b-c", "-", "+")': 'a+b+c',
            'split("a, b,c", ", ?")': ['a', 'b', 'c'],
            'join(list(1, "x", true))': '1, x, true',
            'join(list("a", "b"), " / ")': 'a / b',
            'length("four")': 4,
            'length(list(1, 2, 3))': 3,
            'default(null, "fallback")': 'fallback',
            'default(list(1, null), 0)': [1, 0],
            'choice(1 > 2, "yes", "no")': 'no',
            'round(2.567, 2)': 2.57,
            'round(2.5)': 3,
            'min(3, 1, 2)': 1,
            'max(list(3, 7, 2))': 7,
            'sum(list(1, 2, 3.5))': 6.5,
            'average(list(2, 4))': 3,
            'number("about 12.5 hours")': 12.5,
            'string(12)': '12',
            'list(1, 2)': [1, 2],
            'filter(list(1, 2, 3, 4), (n) => n % 2 = 0)': [2, 4],
            'map(list("a", "b"), (s) => upper(s))': ['A', 'B'],
            'typeof(1)': 'number',
            'typeof("x")': 'string',
            'typeof(list())': 'array',
            'typeof(date("2024-01-01"))': 'date',
            'typeof(dur("1 hour"))': 'duration',
            'typeof([[ChatGPT]])': 'link',
            'typeof(null)': 'null',
            'date("2024-01-05")': date(2024, 1, 5),
            'date("2024-01-05") + dur("1 week")': date(2024, 1, 12),
            'date("2024-01-05T10:30")': datetime(2024, 1, 5, 10, 30),
            'date(today) - date("2026-12-10")': self.value('dur("4 days")'),
            'dateformat(date("2024-01-05"), "yyyy/MM/dd")': '2024/01/05',
            'string(dur("90 minutes"))': '1 hour, 30 minutes',
            'string(date("2024-01-05"))': 'January 05, 2024',
            '"n" + 1 + null': 'n1null',
            '7 / 2': 3.5,
            '1 / 0': None,
            '!true or 1 = 1 and 2 >= 2': True,
            '-(2 * 3) + 10 % 4': -4,
            'substring("ChatGPT", 0, 4)': 'Chat',
            'truncate("Stable Diffusion", 8)': 'Stabl...',
            'padleft("7", 3, "0")': '007',
            'sort(list(3, 1, 2))': [1, 2, 3],
            'reverse(list(1, 2))': [2, 1],
            'flat(list(1, list(2, 3)))': [1, 2, 3],
            'unique(list(1, 1, 2))': [1, 2],
            'all(list(1, 2), (n) => n > 0)': True,
            'any(list(0, null))': False,
            'nonnull(1, null, 2)': [1, 2],
            'firstvalue(list(null, 3))': 3,
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(self.value(source), expected)

    def test_links_resolve_by_name_and_read_the_linked_note(self):
        self.assertEqual(self.value('link("Claude")'), Link('Collections/Tech/AI/Claude/Claude.md'))
        self.assertEqual(self.value('link("Claude", "C").display'), None)  # a link's fields come from its note
        self.assertEqual(self.value('[[Claude]].rating'), 5)
        self.assertEqual(self.value('[[Claude]].related.rating'), 4)
        self.assertEqual(self.value('this.file.name'), 'Tech')
        self.assertEqual(self.value('date([[2024-01-05]])'), date(2024, 1, 5))
        self.assertEqual(self.value('meta(link("Claude", "C")).display'), 'C')

    def test_errors_for_unknown_functions_and_bad_arguments(self):
        for source, message in (('nosuch(1)', 'Unknown function'), ('lower(5)', 'expects text'),
                                ('regexreplace("a", "(", "")', 'invalid regular expression'),
                                ('choice(1)', 'Wrong number of arguments')):
            with self.subTest(source=source), self.assertRaises(DQLError) as caught:
                self.value(source)
            self.assertIn(message, str(caught.exception))


class DQLQueryTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.library = fixture_library(directory.name)
        self.addCleanup(self.library.close)
        self.files = ViewFiles(self.library, HOME)

    def query(self, source):
        reply = self.files.request(dict(id=1, kind='query', query=source))
        if 'error' in reply:
            raise DQLError(reply['error'])
        return reply['value']

    def test_user_sample_lists_only_named_folder_notes_sorted_by_folder(self):
        with patch.object(self.library.provider, 'open', side_effect=AssertionError('No note reads')):
            value = self.query(AI_QUERY)
        self.assertEqual(value['type'], 'list')
        self.assertEqual(link_paths(value), [
            'Collections/Tech/AI/ChatGPT/ChatGPT.md',
            'Collections/Tech/AI/Claude/Claude.md',
            'Collections/Tech/AI/Claude/Agents/Agents.md',
            'Collections/Tech/AI/Stable Diffusion/Stable Diffusion.md',
        ])
        self.assertEqual(value['items'][0]['id']['display'], 'ChatGPT')

    def test_table_where_on_properties_sort_and_limit(self):
        value = self.query('TABLE rating AS "Rating", file.etags AS Tags FROM "Collections/Tech/AI"\n'
                           'WHERE rating >= 3 SORT rating DESC, file.name ASC LIMIT 3')
        self.assertEqual(value['headers'], ['File', 'Rating', 'Tags'])
        self.assertEqual([row[0]['display'] for row in value['rows']], ['Claude', 'ChatGPT', 'Stable Diffusion'])
        self.assertEqual(value['rows'][0][1:], [5, ['#ai/chat']])
        value = self.query('TABLE WITHOUT ID file.name, missing FROM "Collections/Tech/AI/Claude" SORT file.name')
        self.assertEqual(value, {'type': 'table', 'headers': ['file.name', 'missing'],
                                 'rows': [['Agents', '-'], ['Claude', '-']]})

    def test_sources_tags_links_outgoing_and_negation(self):
        def names(source):
            return sorted(item['id']['display'] for item in self.query('LIST FROM ' + source)['items'])
        self.assertEqual(names('#ai'), ['Agents', 'ChatGPT', 'Claude', 'Stable Diffusion'])
        self.assertEqual(names('#ai/chat'), ['ChatGPT', 'Claude'])
        self.assertEqual(names('#art'), ['Stable Diffusion'])
        self.assertEqual(names('[[ChatGPT]]'), ['Claude', 'Prompts'])
        self.assertEqual(names('outgoing([[Claude]])'), ['Agents', 'ChatGPT'])
        self.assertEqual(names('"Collections/Tech/AI" AND -#ai'), ['Notes', 'Prompts'])
        self.assertEqual(names('#tool OR "Elsewhere"'), ['ChatGPT', 'Other', 'Stable Diffusion'])
        self.assertEqual(names('"Journal/2024-01-05"'), ['2024-01-05'])
        self.assertEqual(names('"Collections/Tech/AI.md"'), ['AI'])

    def test_list_expression_group_by_and_flatten(self):
        value = self.query('LIST rating FROM "Collections/Tech/AI/Claude" SORT file.name')
        self.assertEqual([(item['id']['display'], item['value']) for item in value['items']],
                         [('Agents', 3), ('Claude', 5)])
        value = self.query('LIST WITHOUT ID upper(file.name) FROM "Collections/Tech/AI/Claude" SORT file.name')
        self.assertEqual(value['items'], [{'value': 'AGENTS'}, {'value': 'CLAUDE'}])
        value = self.query('LIST FROM #ai GROUP BY file.etags[0] AS Tag')
        self.assertEqual([item['id'] for item in value['items']], ['#ai/agents', '#ai/chat', '#ai/images'])
        self.assertEqual([child['id']['display'] for child in value['items'][1]['children']], ['ChatGPT', 'Claude'])
        value = self.query('TABLE length(rows) AS Count, rows.file.name AS Notes FROM #ai GROUP BY file.etags[0] AS Tag')
        self.assertEqual(value['headers'], ['Tag', 'Count', 'Notes'])
        self.assertEqual(value['rows'][1], ['#ai/chat', 2, ['ChatGPT', 'Claude']])
        value = self.query('TABLE T FROM #tool FLATTEN file.etags AS T SORT file.name, T')
        self.assertEqual([(row[0]['display'], row[1]) for row in value['rows']],
                         [('ChatGPT', '#ai/chat'), ('ChatGPT', '#tool'),
                          ('Stable Diffusion', '#ai/images'), ('Stable Diffusion', '#art'),
                          ('Stable Diffusion', '#tool')])

    def test_metadata_loads_once_and_only_when_a_field_needs_it(self):
        with patch.object(self.library.connection_index, 'files', wraps=self.library.connection_index.files) as scan:
            self.query('LIST WHERE startswith(file.path, "Journal")')
            self.assertEqual(scan.call_count, 0)
            self.query('LIST WHERE rating > 3')
            self.query('LIST FROM #ai')
            self.assertEqual(scan.call_count, 1)

    def test_errors_reply_inline_and_budget_and_where_rows(self):
        reply = self.files.request(dict(id=7, kind='query', query='LIST WHERE nosuch(file.name)'))
        self.assertEqual(reply['id'], 7)
        self.assertIn('Unknown function', reply['error'])
        self.assertIn('TASK', self.files.request(dict(id=8, kind='query', query='TASK'))['error'])
        # A failing row is dropped; the query fails only when every row does.
        value = self.query('LIST WHERE lower(rating) = "x" OR file.name = "Claude"')
        self.assertEqual(value['items'], [])
        self.assertIn('expects text', self.files.request(dict(id=9, kind='query',
                                                              query='LIST FROM "Collections/Tech/AI/Claude" WHERE lower(rating) = "x"'))['error'])
        with patch('features.notes_library.subfeatures.obsidian_compat.plugins.dataview.dql.evaluate.MAX_STEPS', 50):
            self.assertIn('evaluation limit', self.files.request(dict(id=10, kind='query', query=AI_QUERY))['error'])
        self.assertIn('text', self.files.request(dict(id=11, kind='query', query=5))['error'])

    def test_page_metadata_for_the_worker(self):
        value = self.files.request(dict(id=1, kind='pages'))['value']
        self.assertTrue(value['content'])
        pages = {page['file']['path']: page for page in value['pages']}
        claude = pages['Collections/Tech/AI/Claude/Claude.md']
        self.assertEqual(claude['rating'], 5)
        self.assertEqual(claude['related'], {'$link': 'Collections/Tech/AI/ChatGPT/ChatGPT.md', 'display': None,
                                             'embed': False, 'subpath': None})
        self.assertEqual(claude['file']['tags'], ['#ai', '#ai/chat'])
        self.assertEqual(sorted(link['$link'] for link in claude['file']['outlinks']),
                         ['Collections/Tech/AI/ChatGPT/ChatGPT.md', 'Collections/Tech/AI/Claude/Agents/Agents.md'])
        self.assertEqual([link['$link'] for link in pages['Collections/Tech/AI/ChatGPT/ChatGPT.md']['file']['inlinks']],
                         ['Collections/Tech/AI/ChatGPT/Prompts.md', 'Collections/Tech/AI/Claude/Claude.md'])
        self.assertEqual(pages['Collections/Tech/AI/ChatGPT/ChatGPT.md']['released'], {'$date': '2022-11-30'})
        self.assertEqual(pages['Journal/2024-01-05.md']['file']['day'], {'$date': '2024-01-05'})
        self.assertEqual(value['current']['file']['path'], HOME)

    def test_plan_runs_both_block_languages_and_keeps_examples_literal(self):
        source = ('```dataview\nLIST\n```\n\n```dataviewjs\ndv.paragraph(1);\n```\n\n'
                  '````markdown\n```dataview\nLIST\n```\n````\n')
        plan = view_plan(source)
        self.assertEqual(plan.blocks, [dict(language='dataview', source='LIST\n'),
                                        dict(language='dataviewjs', source='dv.paragraph(1);\n')])
        self.assertIn('```dataview\nLIST\n```\n````', plan.render(['A', 'B']))

    def test_run_query_entry_point(self):
        pages = self.files.pages(lambda: False)
        value = run_query('LIST FROM "Journal"', pages)
        self.assertEqual(link_paths(value), ['Journal/2024-01-05.md'])


if __name__ == '__main__':
    unittest.main()
