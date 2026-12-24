"""Session-only modules never pass a name, path, size or error text to a log in plain.

A log call there may carry only fixed text, an error's type name, numbers it names explicitly,
or a value wrapped in ``Private``. Tracebacks (``exc_info``, ``.exception``, ``print_exc``) are
refused: their messages can name files. A call that is safe for another reason says why with a
trailing ``# log-privacy: <reason>`` comment, which this test requires to be non-empty.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import ast
import re
import unittest
from pathlib import Path

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION

ROOT = Path(__file__).resolve().parents[2]
REPOSITORY = ROOT.parent

# Code that lists, opens, decrypts, plays or transfers session-only content.
SESSION_ONLY = (
    'features/rclone/credentials', 'features/rclone/localcrypt', 'features/rclone/remote',
    'features/rclone/transfers', 'features/rclone/smb', 'features/rclone/desktop',
    'features/rclone/config',
    'features/video/playback', 'features/reading/comics/metadata/mobile/private_batch.py',
    'features/reading/comics/reader/desktop/window.py', 'features/reading/speech',
    'features/notes_library/playlists', 'features/archives', 'features/lm', 'features/text_editor',
    'mobile/documents', 'mobile/app/private_documents.py', 'mobile/hubs/favourites.py',
    'mobile/reading', 'mobile/privacy', 'mobile/files', 'desktop/shell/speech_outputs.py',
    'services/documents', 'services/log_privacy.py', 'ui_toolkit/qt/documents/protection',
)
LOG_METHODS = {'debug', 'info', 'warning', 'warn', 'error', 'critical', 'exception', 'log'}
TRACEBACKS = {'print_exc', 'print_exception', 'format_exc', 'format_exception', 'print_stack'}
SAFE_NAMES = {'Severity', 'logging', 'sys'}
REASON = re.compile(r'#\s*log-privacy:\s*\S')


def modules():
    for entry in SESSION_ONLY:
        path = ROOT / entry
        files = [path] if path.suffix == '.py' else sorted(path.rglob('*.py'))
        for file in files:
            if '/tests/' in file.as_posix() or file.name.startswith('test_'):
                continue
            yield file


def is_log_call(node):
    function = node.func
    if isinstance(function, ast.Name):
        return function.id in {'log', 'print', 'print_debug_msg'}
    if isinstance(function, ast.Attribute):
        if function.attr in LOG_METHODS:
            owner = function.value
            text = ast.unparse(owner)
            return ('log' in text.casefold() or text in {'logger', 'LOGGER'}) and text not in {'self', 'math'}
        if function.attr == 'write':
            return ast.unparse(function.value) in {'sys.stderr', 'sys.stdout', 'sys.__stderr__'}
    return False


def safe(node):
    """Whether ``node`` can only render fixed text, a type name, a number it names, or ``Private``."""
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.JoinedStr):
        return all(safe(part.value) if isinstance(part, ast.FormattedValue) else True for part in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
        return safe(node.left) and safe(node.right)
    if isinstance(node, (ast.Tuple, ast.List)):
        return all(safe(item) for item in node.elts)
    if isinstance(node, ast.IfExp):
        return safe(node.body) and safe(node.orelse)
    if isinstance(node, ast.Attribute):
        return node.attr in {'__name__', '__qualname__', 'returncode', 'name' if isinstance(node.value, ast.Call)
                             and ast.unparse(node.value.func) == 'type' else '__name__'} or ast.unparse(node.value) in SAFE_NAMES
    if isinstance(node, ast.Call):
        name = ast.unparse(node.func)
        if name in {'Private', 'type', 'len'} or name.endswith('.Private'):
            return name != 'len'  # Counts identify content; ``len`` is refused.
        if name in {'int', 'float'} and node.args and isinstance(node.args[0], ast.Attribute):
            return node.args[0].attr in {'returncode', 'elapsed', 'seconds'}
        return False
    if isinstance(node, ast.Name):
        return node.id in SAFE_NAMES or node.id.isupper()
    return False


def findings():
    found = []
    for file in modules():
        source = file.read_text(encoding='utf-8')
        lines = source.splitlines()
        tree = ast.parse(source, filename=str(file))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            span = '\n'.join(lines[node.lineno - 1:(node.end_lineno or node.lineno)])
            if REASON.search(span):
                continue
            where = f'{file.relative_to(REPOSITORY)}:{node.lineno}'
            function = node.func
            if isinstance(function, ast.Attribute) and function.attr in TRACEBACKS and ast.unparse(function.value) == 'traceback':
                found.append(f'{where}: prints a traceback')
                continue
            if not is_log_call(node):
                continue
            if isinstance(function, ast.Attribute) and function.attr == 'exception':
                found.append(f'{where}: .exception() logs a traceback')
            for keyword in node.keywords:
                if keyword.arg in {'exc_info', 'stack_info'} and not (isinstance(keyword.value, ast.Constant) and not keyword.value.value):
                    found.append(f'{where}: {keyword.arg} logs a traceback')
            arguments = list(node.args)
            if isinstance(function, ast.Name) and function.id == 'log':
                arguments = arguments[1:]  # The severity.
            if isinstance(function, ast.Attribute) and function.attr == 'log':
                arguments = arguments[1:]  # The level.
            arguments += [keyword.value for keyword in node.keywords if keyword.arg not in {'file', 'end', 'sep', 'flush', 'exc_info', 'stack_info', 'stacklevel', 'popup'}]
            for argument in arguments:
                if not safe(argument):
                    found.append(f'{where}: logs {ast.unparse(argument)[:80]!r}')
    return found


# Everything that can open, list or index content, session-only or not: an exception's text there
# can quote a file name, so a log or a Saved data note keeps only its type unless a reason is given.
WIDE = ('features/rclone', 'features/reading', 'features/video', 'features/lm', 'features/text_editor',
        'features/notes_library', 'mobile', 'services', 'desktop')
NOTES = {'note', '_not_saved'}


def is_note_call(node):
    function = node.func
    if isinstance(function, ast.Name):
        return function.id in NOTES
    return isinstance(function, ast.Attribute) and function.attr in NOTES and 'location_data' in ast.unparse(function.value)


def error_text_findings():
    """Log and note calls that render a caught exception other than through ``type(error)``."""
    found = []
    for entry in WIDE:
        for file in sorted((ROOT / entry).rglob('*.py')):
            if '/tests/' in file.as_posix() or file.name.startswith('test_') or 'features/emulation' in file.as_posix():
                continue
            source = file.read_text(encoding='utf-8')
            lines = source.splitlines()
            tree = ast.parse(source, filename=str(file))
            caught = {node.name for node in ast.walk(tree) if isinstance(node, ast.ExceptHandler) and node.name}
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or not (is_log_call(node) or is_note_call(node)):
                    continue
                if REASON.search('\n'.join(lines[node.lineno - 1:(node.end_lineno or node.lineno)])):
                    continue
                for argument in [*node.args, *(keyword.value for keyword in node.keywords)]:
                    text = ast.unparse(argument)
                    names = {item.id for item in ast.walk(argument) if isinstance(item, ast.Name)} & caught
                    if any(text.count(name) != text.count(f'type({name})') for name in names):
                        found.append(f'{file.relative_to(REPOSITORY)}:{node.lineno}: renders {text[:80]!r}')
                        break
    return found


class SessionLogPrivacyStaticTests(unittest.TestCase):
    def test_logs_and_notes_keep_only_the_type_of_a_caught_error(self):
        self.assertEqual(error_text_findings(), [], 'Log type(error).__name__, or justify the call with '
                                                    '"# log-privacy: <reason>".')

    def test_the_error_text_check_flags_messages_but_not_types(self):
        tree = ast.parse("try:\n    pass\nexcept OSError as error:\n    note(f'failed: {error}')\n"
                         "    note(f'failed: {type(error).__name__}')\n")
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call) and is_note_call(node)]
        rendered = [ast.unparse(call.args[0]) for call in calls]
        self.assertEqual([text.count('error') != text.count('type(error)') for text in rendered], [True, False])

    def test_session_only_modules_log_no_plain_values(self):
        self.assertEqual(findings(), [], 'Log fixed text, type(error).__name__ or Private(value), or justify '
                                         'the call with "# log-privacy: <reason>".')

    def test_the_checker_flags_leaks_and_accepts_safe_calls(self):
        def check(code):
            tree = ast.parse(code)
            return [safe(argument) for node in ast.walk(tree) if isinstance(node, ast.Call) and is_log_call(node)
                    for argument in node.args[1:]]
        self.assertEqual(check("log(Severity.ERROR, 'Title', f'Open {path}')"), [True, False])
        self.assertEqual(check("log(Severity.ERROR, 'Title', 'Failed: ' + type(error).__name__)"), [True, True])
        self.assertEqual(check("log(Severity.ERROR, 'Title', f'{Private(name)}')"), [True, True])
        self.assertEqual(check("log(Severity.ERROR, 'Title', f'{len(rows)} files')"), [True, False])
        self.assertTrue(is_log_call(ast.parse("logging.getLogger(__name__).error('x')").body[0].value))
        self.assertTrue(is_log_call(ast.parse("sys.stderr.write(text)").body[0].value))
        self.assertFalse(is_log_call(ast.parse("self.error('x')").body[0].value))

    def test_native_players_log_no_timing_for_restricted_videos(self):
        video = ROOT / 'features/video/mobile'
        ios = (video / 'ios/VideoPlayer.m').read_text(encoding='utf-8')
        self.assertIn('#define LGPlaybackTrace(...) do { if (!self.restricted) NSLog(__VA_ARGS__); } while (0)', ios)
        # Only the opt-in audio diagnostics (an environment or Info.plist flag) log directly.
        direct = [line.strip()[:60] for line in ios.splitlines() if 'NSLog(@"[VideoPlayback]' in line
                  and '#define' not in line and 'audio clock=' not in line]
        self.assertEqual(direct, [])
        android = (video / 'android/io/github/ispaure/logistics/video/VideoPlayer.java').read_text(encoding='utf-8')
        self.assertEqual(android.count('android.util.Log.d("VideoPlayback"'), 1)
        self.assertIn('if (!restricted) android.util.Log.d("VideoPlayback", message);', android)

    def test_bridge_goroutines_recover_without_printing_the_panic(self):
        # Android sends a crashing process's output, the panic's value and stacks, to the system log.
        bridge = REPOSITORY / 'mobile_build/rclone_bridge'
        self.assertIn('debug.SetTraceback("none")', (bridge / 'panics.go').read_text(encoding='utf-8'))
        unguarded = []
        for file in sorted(bridge.glob('*.go')):
            if file.name.endswith('_test.go'):
                continue
            source = file.read_text(encoding='utf-8')
            for match in re.finditer(r'\bgo func\(\) \{', source):
                # Its first statements defer a recover, before any work.
                if 'recover' not in '\n'.join(source[match.end():].split('\n')[:4]):
                    unguarded.append(f'{file.name}:{source.count(chr(10), 0, match.start()) + 1}')
            for name in set(re.findall(r'\bgo ([A-Za-z_]\w*)\(', source)) - {'func'}:
                definition = re.search(r'func ' + name + r'\([^)]*\) \{\n\tdefer recoverQuietly\(\)', ''.join(
                    other.read_text(encoding='utf-8') for other in bridge.glob('*.go')))
                if definition is None:
                    unguarded.append(f'{file.name}: go {name}')
        self.assertEqual(unguarded, [])

    def test_every_listed_module_exists(self):
        for entry in SESSION_ONLY:
            self.assertTrue((ROOT / entry).exists(), entry)


if __name__ == '__main__':
    unittest.main()
