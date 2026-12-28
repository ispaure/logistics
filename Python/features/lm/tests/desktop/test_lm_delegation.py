"""Exercise the shipped CLI in child processes with generated app data and a loopback peer."""

from dataclasses import asdict
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import signal
from socketserver import TCPServer
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch
from uuid import uuid4

from commonUtils.testing.stages import TestStage
from features.ide.projects.registrations import Project
from features.lm.conversations.records import conversation, message
from features.lm.conversations.storage import Store
from services.personal_preferences import preferences_path

TEST_STAGE = TestStage.REGRESSION
ROOT = Path(__file__).resolve().parents[5]
TOKEN = 'fixture-session-token'
# A loaded Windows guest can take longer to start a fresh interpreter.
CLI_TIMEOUT = 45 if os.name == 'nt' else 12


def call(name, **arguments):
    return dict(type='function', id=uuid4().hex,
                function=dict(name=name, arguments=json.dumps(arguments)))


class Peer(ThreadingHTTPServer):
    def server_bind(self):
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address


class Reply(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.requests.append((self.path, self.headers.get('Authorization'), payload))
        self.server.seen.set()
        if self.server.mode == 'wait':
            self.server.release.wait(8)
        if self.server.mode in ('auth', 'redirect'):
            self.send_response(401 if self.server.mode == 'auth' else 307)
            if self.server.mode == 'redirect':
                self.send_header('Location', '/unexpected')
            self.end_headers()
            self.wfile.write(TOKEN.encode())
            return
        if self.server.mode == 'stream':
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.end_headers()
            for chunk in ('A' * 1200, 'B' * 1200):
                record = dict(choices=[dict(delta=dict(content=chunk))])
                self.wfile.write(('data: ' + json.dumps(record) + '\n\n').encode())
            self.wfile.write(b'data: {"choices":[],"usage":{"total_tokens":45}}\n\ndata: [DONE]\n\n')
            return
        messages = payload['messages']
        results = [json.loads(m['content']) for m in messages if m['role'] == 'tool']
        calls = []
        if self.server.mode == 'edit' and len(results) < 4:
            for index, (path, old, new) in enumerate((
                    ('note.md', 'Draft line', 'Reviewed line'), ('main.py', 'value = 1', 'value = 2'))):
                if not results:
                    calls.append(call('read_file', path=path, start_line=1, end_line=4))
                else:
                    calls.append(call('propose_edit', path=path, version=results[index]['version'],
                                      old_text=old, new_text=new))
        elif self.server.mode == 'tools' and not results:
            calls = self.server.calls
        text = TOKEN if self.server.mode == 'echo' else 'Fixture reply'
        body = dict(choices=[dict(message=dict(content=None if calls else text, tool_calls=calls),
                                  finish_reason='tool_calls' if calls else 'stop')],
                    usage=dict(prompt_tokens=24, completion_tokens=4, total_tokens=28))
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        try:
            self.wfile.write(json.dumps(body).encode())
        except (BrokenPipeError, ConnectionResetError):
            pass


class DelegationTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.env = {**os.environ, 'HOME': str(self.base), 'USERPROFILE': str(self.base),
                    'APPDATA': str(self.base / 'appdata'), 'XDG_CONFIG_HOME': str(self.base / 'config')}
        with patch.dict(os.environ, self.env), patch.object(Path, 'home', return_value=self.base):
            self.store = Store(preferences_path().parent / 'LM')
        self.assertTrue(self.store.root.is_relative_to(self.base))
        self.root = self.base / 'project'
        self.root.mkdir()
        self.note = self.root / 'note.md'
        self.note.write_text('Draft line\n' + 'unchanged\n' * 8)
        self.code = self.root / 'main.py'
        self.code.write_bytes(b'\xef\xbb\xbfvalue = 1\r\n')
        self.server = Peer(('127.0.0.1', 0), Reply)
        self.server.requests = []
        self.server.mode = 'answer'
        self.server.seen = threading.Event()
        self.server.release = threading.Event()
        worker = threading.Thread(target=self.server.serve_forever, kwargs=dict(poll_interval=.02))
        worker.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.server.release.set)
        self.url = f'http://localhost:{self.server.server_port}/v1'
        self.profile = dict(id='fixture', name='Synthetic', base_url=self.url)
        self.store.save_profiles([self.profile], self.store.profiles())
        settings = dict(context_tokens=8192, max_tokens=256, temperature=.25, top_p=.9, system_prompt='Saved instructions')
        self.chat = conversation(settings, 'fixture', 'saved-model')
        self.chat.update(mode='code', allow_edits=True, draft='PRIVATE DRAFT', project_id='project')
        self.chat['messages'] = [message('user', 'PRIVATE HISTORY')]
        self.store.save(self.chat)
        self.policy = {}
        self.grant = dict(profile_id='fixture', base_url=self.url, root=str(self.root))
        # Manager snapshots use the caller's interpreter without a checkout-local venv.
        self.command = [sys.executable, '-I', '-c',
                        'import sys; sys.path.insert(0, sys.argv.pop(1)); '
                        'from features.lm.delegation.command import main; raise SystemExit(main())',
                        str(ROOT / 'Python')]

    def approve(self, **fields):
        self.policy['grants'] = {'test': dict(self.grant, **fields)}
        self.save_policy()

    def save_policy(self):
        (self.store.root / 'delegation.json').write_text(json.dumps(self.policy))

    def authorize(self, action, result):
        self.policy.setdefault(action, {})[result['run_id']] = result['preview_digest']
        self.save_policy()

    def invoke(self, *args, prompt='Short question', token=False, status='complete'):
        options = dict(env=self.env, capture_output=True, text=True, input=prompt, timeout=CLI_TIMEOUT)
        if token:
            r, w = os.pipe()
            try:
                os.write(w, TOKEN.encode())
            finally:
                os.close(w)
            self.addCleanup(os.close, r)
            options['pass_fds'] = (r,)
            args += ('--token-fd', str(r))
        child = subprocess.run([*self.command, *args], **options)
        self.assertNotIn(TOKEN, child.stdout + child.stderr)
        self.assertTrue(child.stdout, child.stderr)
        result = json.loads(child.stdout)
        self.assertEqual(status, result['status'], (result, child.stderr))
        self.assertEqual(child.returncode == 0, status in ('complete', 'preview', 'applied', 'undone'))
        return result, child.stderr

    def tools(self, *calls):
        self.server.mode = 'tools'
        self.server.calls = list(calls)

    @unittest.skipUnless(os.name == 'posix', 'inherited descriptor fixture')
    def test_prompt_only_authentication_and_saved_selection(self):
        other = conversation(self.chat['settings'], 'fixture', 'different-model')
        self.store.save(other)
        self.store.remember_selection(self.chat['id'])
        result, stderr = self.invoke(token=True)
        path, auth, payload = self.server.requests[0]
        self.assertEqual((path, auth), ('/v1/chat/completions', 'Bearer ' + TOKEN))
        self.assertEqual((payload['max_tokens'], payload['temperature'], payload['top_p']), (256, .25, .9))
        self.assertEqual(payload['model'], 'saved-model')
        self.assertEqual([m['content'] for m in payload['messages']], ['Saved instructions', 'Short question'])
        self.assertNotIn('tools', payload)
        notice = json.loads(stderr)
        self.assertEqual(notice['destination'], self.url)
        self.assertFalse(any(notice[k] for k in ('root', 'read', 'edit', 'text', 'images', 'remote')))
        self.assertEqual(result['usage']['total_tokens'], 28)
        self.assertEqual(result['changed_paths'], [])
        self.assertIsNone(result['diff_ref'])
        self.assertNotIn(TOKEN, (self.store.root / 'cli-runs' / result['run_id'] / 'transcript.json').read_text())

    def test_scope_notice_before_stdin_or_network(self):
        child = subprocess.Popen(self.command, env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True)
        try:
            self.assertEqual(json.loads(child.stderr.readline())['destination'], self.url)
            self.assertFalse(self.server.requests)
            out, _ = child.communicate('go', timeout=10)
            self.assertEqual(json.loads(out)['status'], 'complete')
        finally:
            child.kill()
            child.communicate()

    def test_streaming_short_result_and_full_local_evidence(self):
        self.server.mode = 'stream'
        result, _ = self.invoke()
        self.assertEqual(result['result'], 'A' * 1200 + 'B' * 399 + '…')
        self.assertEqual(result['usage'], {'total_tokens': 45})
        transcript = self.store.root / 'cli-runs' / result['run_id'] / 'transcript.json'
        self.assertEqual(json.loads(transcript.read_text())['response'], 'A' * 1200 + 'B' * 1200)

    @unittest.skipUnless(os.name == 'posix', 'POSIX process signal')
    def test_cancel_while_waiting_for_prompt(self):
        child = subprocess.Popen(self.command, env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True)
        try:
            self.assertEqual(json.loads(child.stderr.readline())['destination'], self.url)
            child.send_signal(signal.SIGTERM)
            child.wait(timeout=3)
            self.assertEqual(json.loads(child.stdout.read())['status'], 'cancelled')
            self.assertFalse(self.server.requests)
        finally:
            child.kill()
            child.communicate()

    def test_denies_remote_changed_destination_flags_and_unsolicited_tools(self):
        self.invoke('--read', str(self.root), status='denied')
        invalid, stderr = self.invoke('--token', 'invalid-option-value', status='denied')
        self.assertNotIn('invalid-option-value', stderr + json.dumps(invalid))
        self.approve(read=True, base_url=self.url + '/other')
        self.invoke('--grant', 'test', status='denied')
        self.assertFalse(self.server.requests)
        self.tools(call('read_file', path='note.md', start_line=1, end_line=2))
        self.invoke(status='denied')
        self.assertEqual(len(self.server.requests), 1)
        self.store.save_profiles([dict(self.profile, base_url='https://remote.invalid/v1')], [self.profile])
        self.invoke(status='denied')
        self.approve(remote=True)
        self.invoke('--grant', 'test', status='denied')
        self.assertEqual(len(self.server.requests), 1)

    @unittest.skipUnless(os.name == 'posix', 'descriptor-relative project I/O')
    def test_registered_project_read_and_exclusions(self):
        project = Project('Fixture', str(self.root), id='p', excluded_patterns=['*.secret'])
        workspace = self.store.root.parent / 'IDE' / 'workspace.json'
        workspace.parent.mkdir()
        workspace.write_text(json.dumps(dict(version=1, projects=[asdict(project)], open_ids=[], active_id=None)))
        (self.root / 'data.secret').write_text('excluded')
        self.approve(read=True, project_id='p')
        self.tools(call('list_files', query=''), call('search_files', query='Draft'),
                   call('read_file', path='note.md', start_line=1, end_line=1))
        self.invoke('--grant', 'test')
        payload = self.server.requests[-1][2]
        self.assertEqual({t['function']['name'] for t in payload['tools']}, {'list_files', 'search_files', 'read_file'})
        listing, search, read = [json.loads(m['content']) for m in payload['messages'] if m['role'] == 'tool']
        self.assertEqual(set(listing['matches']), {'main.py', 'note.md'})
        self.assertEqual(search['matches'][0]['path'], 'note.md')
        self.assertEqual(read['text'], '1: Draft line')
        for name in ('../outside', str(self.code), 'data.secret', '.git/index'):
            with self.subTest(name=name):
                self.tools(call('read_file', path=name, start_line=1, end_line=1))
                self.invoke('--grant', 'test', status='denied')
        self.tools(call('propose_edit', path='main.py'))
        self.invoke('--grant', 'test', status='denied')

    @unittest.skipUnless(os.name == 'posix', 'descriptor-relative project I/O')
    def test_named_attachments_without_project_reads(self):
        from PIL import Image
        Image.new('RGB', (3, 2), 'red').save(self.root / 'sample.png')
        for key, name in [('text', 'note.md'), ('images', 'sample.png')]:
            self.approve(**{key: [name]})
            self.invoke('--grant', 'test')
            payload = self.server.requests[-1][2]
            self.assertNotIn('tools', payload)
            content = payload['messages'][-1]['content']
            if key == 'text':
                self.assertIn('Draft line', content)
            else:
                self.assertEqual(content[0]['text'], 'Short question')
                self.assertTrue(content[1]['image_url']['url'].startswith('data:image/png;base64,iVBOR'))
        self.note.write_bytes(b'x' * 65536)
        self.approve(text=['note.md'])
        self.invoke('--grant', 'test', status='denied')

    def test_remote_approval_is_exact_offline(self):
        from features.lm.delegation.files import Denied
        from features.lm.delegation.scope import resolve_scope
        profile = dict(self.profile, base_url='https://remote.invalid/v1')
        approved = dict(profile_id=profile['id'], base_url=profile['base_url'], remote=True)
        policy = dict(grants=dict(review=approved))
        scope, tools = resolve_scope(self.store, profile, 'review', policy)
        self.assertTrue(scope['remote'])
        self.assertIsNone(tools)
        for field, value in [('base_url', profile['base_url'] + '/elsewhere'), ('id', 'other')]:
            with self.assertRaises(Denied):
                resolve_scope(self.store, dict(profile, **{field: value}), 'review', policy)
        self.assertFalse(self.server.requests)

    @unittest.skipUnless(os.name == 'posix', 'descriptor-relative project I/O')
    def test_links_missing_files_and_disallowed_model_actions(self):
        outer = self.base / 'outside'
        outer.mkdir()
        secret = outer / 'private'
        secret.write_text('Outside marker')
        (self.root / 'link').symlink_to(secret)
        (self.root / 'linked-dir').symlink_to(outer)
        os.link(secret, self.root / 'hardlink')
        for name in ('link', 'linked-dir/private', 'hardlink', '../outside/private'):
            self.approve(text=[name])
            self.invoke('--grant', 'test', status='denied')
        self.approve(edit=['missing.txt'])
        self.invoke('--grant', 'test', status='denied')
        alias = self.base / 'alias'
        alias.symlink_to(self.root)
        self.approve(root=str(alias), read=True)
        self.invoke('--grant', 'test', status='denied')
        self.assertFalse(self.server.requests)
        self.approve(edit=['main.py'])
        for name, args in [('read_file', dict(path='note.md', start_line=1, end_line=1)),
                           ('list_files', dict(query='')), ('run_command', dict(command='noop')),
                           ('create_file', dict(path='new.txt')), ('delete_file', dict(path='main.py'))]:
            self.tools(call(name, **args))
            self.invoke('--grant', 'test', status='denied')
        self.assertEqual(self.code.read_bytes(), b'\xef\xbb\xbfvalue = 1\r\n')
        self.assertFalse((self.root / 'new.txt').exists())
        self.assertNotIn('Outside marker', json.dumps(self.server.requests))

    def preview(self):
        self.approve(edit=['note.md', 'main.py'])
        self.server.mode = 'edit'
        return self.invoke('--grant', 'test', status='preview')[0]

    @unittest.skipUnless(os.name == 'posix', 'descriptor-relative project I/O')
    def test_two_file_diff_apply_and_separate_undo_preserve_index_and_unrelated_work(self):
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True)
        subprocess.run(['git', '-C', str(self.root), 'add', 'main.py', 'note.md'], check=True)
        index = (self.root / '.git/index').read_bytes()
        self.code.chmod(0o754)
        result = self.preview()
        self.assertEqual(result['changed_paths'], [])
        self.assertEqual(set(result['proposed_paths']), {'main.py', 'note.md'})
        self.assertIn('-value = 1\n+value = 2', Path(result['diff_ref']).read_text())
        self.assertIn('Draft line', self.note.read_text())
        key = result['run_id']
        self.invoke('apply', key, status='denied')
        self.authorize('apply', result)
        applied, _ = self.invoke('apply', key, status='applied')
        self.assertEqual(set(applied['changed_paths']), {'main.py', 'note.md'})
        self.assertEqual(self.code.read_bytes(), b'\xef\xbb\xbfvalue = 2\r\n')
        self.assertEqual(self.code.stat().st_mode & 0o777, 0o754)
        self.note.write_text(self.note.read_text() + 'A later user edit.\n')
        self.invoke('undo', key, status='denied')
        self.authorize('undo', result)
        self.invoke('undo', key, status='undone')
        self.assertTrue(self.note.read_text().startswith('Draft line\n'))
        self.assertTrue(self.note.read_text().endswith('A later user edit.\n'))
        self.assertEqual(self.code.read_bytes(), b'\xef\xbb\xbfvalue = 1\r\n')
        self.assertEqual(index, (self.root / '.git/index').read_bytes())
        self.assertFalse(self.invoke('undo', key, status='undone')[0]['changed_paths'])
        self.invoke('apply', key, status='conflict')

    @unittest.skipUnless(os.name == 'posix', 'descriptor-relative project I/O')
    def test_preflight_conflicting_preview_and_undo_preserve_all_files(self):
        result = self.preview()
        self.authorize('apply', result)
        original = self.code.read_bytes()
        self.code.write_text('different')
        self.invoke('apply', result['run_id'], status='conflict')
        self.assertIn('Draft line', self.note.read_text())
        self.code.write_bytes(original)
        self.invoke('apply', result['run_id'], status='applied')
        self.authorize('undo', result)
        self.code.write_text('intervening edit')
        self.invoke('undo', result['run_id'], status='conflict')
        self.assertIn('Reviewed line', self.note.read_text())
        self.assertEqual(self.code.read_text(), 'intervening edit')

    @unittest.skipUnless(os.name == 'posix', 'descriptor-relative project I/O')
    def test_undo_after_revoking_model_access(self):
        preview = self.preview()
        self.authorize('apply', preview)
        self.invoke('apply', preview['run_id'], status='applied')
        del self.policy['grants']
        self.store.save_profiles([], [self.profile])
        self.authorize('undo', preview)
        self.invoke('undo', preview['run_id'], status='undone')
        self.assertTrue(self.note.read_text().startswith('Draft line'))

    @unittest.skipUnless(os.name == 'posix', 'descriptor-relative project I/O')
    def test_unresolved_model_revision_is_a_conflict(self):
        self.approve(edit=['main.py'])
        self.tools(call('propose_edit', path='main.py', version='outdated', old_text='1', new_text='2'))
        result, _ = self.invoke('--grant', 'test', status='conflict')
        self.assertIsNone(result['diff_ref'])
        self.assertIn(b'value = 1', self.code.read_bytes())

    @unittest.skipUnless(os.name == 'posix', 'descriptor-relative project I/O')
    def test_partial_publication_records_exact_paths_and_retries(self):
        from features.lm.delegation import command
        from features.lm.delegation.files import ScopedFiles
        preview = self.preview()
        self.authorize('apply', preview)
        original = ScopedFiles.replace

        def stop_second(files, path, expected, content):
            if path == 'main.py':
                raise OSError('simulated interrupted publication')
            original(files, path, expected, content)

        output = io.StringIO()
        with patch.object(command, 'Store', return_value=self.store), redirect_stdout(output), \
                patch.object(ScopedFiles, 'replace', stop_second):
            self.assertEqual(command.main(['apply', preview['run_id']]), 1)
        partial = json.loads(output.getvalue())
        self.assertEqual((partial['status'], partial['changed_paths']), ('partial_write', ['note.md']))
        self.assertIn('Reviewed line', self.note.read_text())
        self.assertIn(b'value = 1', self.code.read_bytes())
        completed, _ = self.invoke('apply', preview['run_id'], status='applied')
        self.assertEqual(completed['changed_paths'], ['main.py'])

    @unittest.skipUnless(os.name == 'posix', 'descriptor-relative project I/O')
    def test_tampered_diff_replaced_target_and_revoked_grant(self):
        preview = self.preview()
        self.authorize('apply', preview)
        diff = Path(preview['diff_ref'])
        patch_bytes = diff.read_bytes()
        diff.write_text('unrelated preview')
        self.invoke('apply', preview['run_id'], status='conflict')
        diff.write_bytes(patch_bytes)
        outside = self.base / 'user-edit'
        self.code.rename(outside)
        self.code.symlink_to(outside)
        self.invoke('apply', preview['run_id'], status='conflict')
        self.assertIn(b'value = 1', outside.read_bytes())
        self.assertTrue(self.code.is_symlink())
        self.approve(edit=['note.md'])
        self.invoke('apply', preview['run_id'], status='denied')
        self.assertIn('Draft line', self.note.read_text())

    @unittest.skipUnless(os.name == 'posix', 'inherited descriptor fixture')
    def test_model_error_redirect_and_credential_echo(self):
        for mode in ('auth', 'redirect', 'echo'):
            self.server.mode = mode
            result, _ = self.invoke(token=True, status='denied' if mode == 'echo' else 'model_error')
            for record in (self.store.root / 'cli-runs' / result['run_id']).glob('*'):
                self.assertNotIn(TOKEN.encode(), record.read_bytes())
        self.assertEqual(len(self.server.requests), 3)

    @unittest.skipUnless(os.name == 'posix', 'POSIX process signal')
    def test_cancel_in_flight(self):
        self.server.mode = 'wait'
        child = subprocess.Popen(self.command, env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True)
        try:
            child.stdin.write('please wait')
            child.stdin.close()
            child.stdin = None
            self.assertTrue(self.server.seen.wait(5))
            child.send_signal(signal.SIGINT)
            out, _ = child.communicate(timeout=3)
            self.assertEqual(json.loads(out)['status'], 'cancelled')
            self.assertEqual(child.returncode, 130)
        finally:
            self.server.release.set()
            child.kill()
            child.communicate()
