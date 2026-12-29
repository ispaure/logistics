"""LM context, persistence and stream framing regression contracts."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from features.lm.conversations.records import base_url, build_request, conversation, message, validate_settings
from features.lm.conversations.storage import ConflictError, Store, export_markdown
from features.lm.generation.desktop.transport import StreamDecoder


def settings(**values):
    return dict(context_tokens=8192, max_tokens=1024, temperature=None, top_p=None,
                system_prompt='Be helpful.', **values)


class ContextTests(unittest.TestCase):
    def make(self):
        data = conversation(settings(), 'local', 'test-model')
        data['messages'] = [message('user', 'Hello'), message('assistant', 'Hi'), message('user', 'Remember my first message?')]
        return data

    def test_reopened_history_and_sampling_controls(self):
        data = self.make()
        data['settings']['temperature'] = .4
        payload, metadata = build_request(data)
        self.assertEqual([m['role'] for m in payload['messages']], ['system', 'user', 'assistant', 'user'])
        self.assertEqual(payload['temperature'], .4)
        self.assertNotIn('top_p', payload)
        self.assertEqual(metadata['message_ids'], [m['id'] for m in data['messages']])
        self.assertEqual(metadata['omitted_turns'], 0)

    def test_context_trims_whole_turns_without_mutating_history(self):
        data = self.make()
        data['settings'].update(context_tokens=256, max_tokens=128)
        data['messages'][0]['content'] = 'x' * 2000
        before = deepcopy(data)
        payload, metadata = build_request(data)
        self.assertEqual(len(payload['messages']), 2)
        self.assertEqual(metadata['omitted_turns'], 1)
        self.assertEqual(data, before)

    def test_latest_prompt_is_never_silently_truncated(self):
        data = self.make()
        data['messages'][-1]['content'] = 'x' * 100000
        with self.assertRaisesRegex(ValueError, 'exceed'):
            build_request(data)

    def test_failed_turns_are_excluded_and_regeneration_uses_latest_complete_alternative(self):
        data = self.make()
        data['messages'][1]['status'] = 'cancelled'
        payload, _ = build_request(data)
        self.assertEqual([m['content'] for m in payload['messages']], ['Be helpful.', 'Remember my first message?'])
        replacement = message('assistant', 'A better answer')
        data['messages'].insert(2, replacement)
        payload, metadata = build_request(data)
        self.assertEqual(payload['messages'][2]['content'], replacement['content'])
        self.assertIn(replacement['id'], metadata['message_ids'])
        self.assertNotIn(data['messages'][1]['id'], metadata['message_ids'])

    def test_identical_text_does_not_confuse_selected_message_ids(self):
        data = self.make()
        data['messages'].insert(2, message('assistant', 'Hi'))
        _, metadata = build_request(data)
        self.assertNotIn(data['messages'][1]['id'], metadata['message_ids'])
        self.assertIn(data['messages'][2]['id'], metadata['message_ids'])

    def test_validate_numbers_and_urls(self):
        for key, value in [('temperature', float('nan')), ('top_p', 1.5), ('max_tokens', True)]:
            values = settings()
            values[key] = value
            with self.assertRaises(ValueError):
                validate_settings(values)
        for url in ('file:///tmp', 'http://secret@localhost/v1', 'http://localhost/v1?token=secret', 'http://localhost:bad'):
            with self.assertRaises(ValueError):
                base_url(url)
        self.assertEqual(base_url('http://localhost:1234/v1/'), 'http://localhost:1234/v1')


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(self.temp.name)

    def test_sidebar_summaries_reuse_unchanged_files_and_search_message_text(self):
        data = conversation(settings(), 'local', 'test-model')
        data['messages'] = [message('assistant', 'The answer mentions a lighthouse.')]
        self.store.save(data)
        first = self.store.list(summaries=True)[0]
        self.assertNotIn('messages', first[0])
        with patch.object(self.store, '_load_path', wraps=self.store._load_path) as load:
            self.assertEqual(self.store.list(summaries=True)[0], first)
            load.assert_not_called()
            self.assertEqual(self.store.list('lighthouse', summaries=True)[0], first)
            load.assert_called_once()
        data['title'] = 'Renamed outside the sidebar'
        Store(self.temp.name).save(data)
        self.assertEqual(self.store.list(summaries=True)[0][0]['title'], data['title'])

    def test_folder_move_retains_history_and_rejects_cycles_collisions_and_leases(self):
        data = conversation(settings())
        data.update(folder='Work/Nested', draft='Keep my draft')
        self.store.save(data)
        self.store.create_folder('Archive')
        lease = self.store.lease(data['id'])
        try:
            with self.assertRaises(ConflictError):
                self.store.move_folder('Work', 'Archive')
            with self.assertRaises(ValueError):
                self.store.move_folder('Work', 'Work/Nested')
            self.store.move_folder('Work', 'Archive', active=data, lease=lease)
            self.assertEqual(data['folder'], 'Archive/Work/Nested')
            saved = self.store.load(data['id'])
            self.assertEqual(saved['draft'], 'Keep my draft')
            self.assertEqual(saved['folder'], data['folder'])
            self.store.save(data)
            self.store.create_folder('Work')
            with self.assertRaises(ValueError):
                self.store.move_folder('Archive/Work', '', active=data, lease=lease)
        finally:
            lease.unlock()

    def test_pins_survive_reopen_and_sort_before_newer_unpinned_chats(self):
        pinned, recent = conversation(settings()), conversation(settings())
        pinned['pinned'] = True
        self.store.save(pinned)
        self.store.save(recent)
        self.assertEqual(self.store.list()[0][0]['id'], pinned['id'])
        self.assertTrue(self.store.load(pinned['id'])['pinned'])

    def test_drafts_and_interrupted_output_survive_restart(self):
        data = conversation(settings(), 'local', 'test')
        data['draft'] = 'Next question'
        data['messages'] = [message('user', 'hello'), message('assistant', 'Partial', 'streaming')]
        self.store.save(data)
        saved = Store(self.temp.name).load(data['id'])
        self.assertEqual(saved['draft'], 'Next question')
        self.assertEqual(saved['messages'][1]['status'], 'streaming')
        self.assertEqual(saved['messages'][1]['content'], 'Partial')

    def test_concurrent_writes_and_deleted_records_do_not_overwrite(self):
        data = conversation(settings())
        self.store.save(data)
        stale = deepcopy(data)
        data['title'] = 'New title'
        self.store.save(data)
        with self.assertRaises(ConflictError):
            self.store.save(stale)
        self.assertEqual(self.store.load(data['id'])['title'], 'New title')
        self.store.delete(data)
        with self.assertRaises(ConflictError):
            self.store.save(data)

    def test_lease_prevents_two_editors(self):
        data = conversation(settings())
        first = self.store.lease(data['id'])
        try:
            with self.assertRaises(ConflictError):
                self.store.lease(data['id'])
        finally:
            first.unlock()
        second = self.store.lease(data['id'])
        second.unlock()

    def test_malformed_and_future_files_are_preserved(self):
        self.store.folder.mkdir(parents=True)
        key = 'a' * 32
        path = self.store.path(key)
        for content in ('{invalid', json.dumps({'schema_version': 999})):
            path.write_text(content)
            records, warnings = self.store.list()
            self.assertEqual(records, [])
            self.assertTrue(warnings)
            self.assertEqual(path.read_text(), content)

    def test_malformed_structured_status_is_reported_without_crashing(self):
        data = conversation(settings())
        data['messages'] = [message('assistant', 'Bad status')]
        self.store.folder.mkdir(parents=True)
        path = self.store.path(data['id'])
        for malformed in ([], {}, None):
            data['messages'][0]['status'] = malformed
            source = json.dumps(data)
            path.write_text(source)
            records, warnings = self.store.list()
            self.assertEqual(records, [])
            self.assertTrue(warnings)
            self.assertEqual(path.read_text(), source)

    def test_atomic_failure_keeps_old_file_and_revision(self):
        data = conversation(settings())
        self.store.save(data)
        original = self.store.path(data['id']).read_bytes()
        revision = data['revision']
        data['title'] = 'Pending'
        with patch('commonUtils.persistence.atomic.os.replace', side_effect=OSError('Disk full')):
            with self.assertRaises(OSError):
                self.store.save(data)
        self.assertEqual(self.store.path(data['id']).read_bytes(), original)
        self.assertEqual(data['revision'], revision)
        self.assertEqual(len(list(self.store.folder.iterdir())), 1)

    def test_profiles_never_save_tokens_and_detect_stale_edits(self):
        original = self.store.profiles()
        changed = deepcopy(original)
        changed[0].update(name='Office', token='secret-token')
        self.store.save_profiles(changed, original)
        self.assertNotIn('secret-token', (self.store.root / 'profiles.json').read_text())
        with self.assertRaises(ConflictError):
            self.store.save_profiles(original, original)

    def test_search_and_export_keep_cancelled_response(self):
        data = conversation(settings())
        data['messages'] = [message('user', 'Paris'), message('assistant', 'Partial answer', 'cancelled')]
        self.store.save(data)
        self.assertEqual(len(self.store.list('paris')[0]), 1)
        self.assertIn('Assistant (cancelled)', export_markdown(data))
        self.assertIn('Partial answer', export_markdown(data))

    def test_nested_folders_mirror_json_placement_and_reopen(self):
        data = conversation(settings())
        data['folder'] = 'Projects/Planning/2026'
        data['messages'] = [message('user', 'Nested conversation')]
        self.store.save(data)
        path = self.store.folder / 'Projects/Planning/2026' / (data['id'] + '.json')
        self.assertTrue(path.is_file())
        reopened = Store(self.temp.name).load(data['id'])
        self.assertEqual(reopened['folder'], 'Projects/Planning/2026')
        self.assertEqual(self.store.list('nested')[0][0]['id'], data['id'])
        self.assertEqual(self.store.folders(), ['Projects', 'Projects/Planning', 'Projects/Planning/2026'])
        self.store.save(reopened)
        self.assertTrue(path.is_file())
        self.assertFalse((self.store.folder / path.name).exists())

    def test_move_preserves_history_draft_and_identity_and_invalidates_stale_copy(self):
        data = conversation(settings())
        data['draft'] = 'Keep my draft'
        data['messages'] = [message('user', 'hello'), message('assistant', 'Answer')]
        self.store.save(data)
        old_path = self.store.path(data['id'])
        stale = deepcopy(data)
        self.store.move(data, 'Work/Deep/Nested')
        self.assertFalse(old_path.exists())
        self.assertEqual(self.store.load(data['id'])['draft'], 'Keep my draft')
        self.assertEqual(self.store.load(data['id'])['messages'], stale['messages'])
        with self.assertRaises(ConflictError):
            self.store.save(stale)
        self.store.move(data, '')
        self.assertTrue(old_path.exists())
        self.assertEqual(len(self.store.list()[0]), 1)

    def test_move_failure_preserves_source_and_revision(self):
        data = conversation(settings())
        self.store.save(data)
        original = deepcopy(data)
        path = self.store.path(data['id'])
        with patch('commonUtils.persistence.publication.rename_exclusive', side_effect=OSError('Disk full')):
            with self.assertRaises(OSError):
                self.store.move(data, 'Nested/Folder')
        self.assertEqual(data, original)
        self.assertEqual(self.store.load(data['id']), original)
        self.assertTrue(path.is_file())

    def test_move_source_retirement_failure_rolls_back_destination(self):
        data = conversation(settings())
        self.store.save(data)
        source = self.store.path(data['id'])
        original = deepcopy(data)
        unlink = Path.unlink
        def fail_source(path, *args, **kwargs):
            if path == source:
                raise OSError('Cannot retire source')
            return unlink(path, *args, **kwargs)
        with patch.object(Path, 'unlink', fail_source):
            with self.assertRaisesRegex(OSError, 'retire source'):
                self.store.move(data, 'Destination')
        self.assertTrue(source.exists())
        self.assertFalse((self.store.folder / 'Destination' / source.name).exists())
        self.assertEqual(data, original)
        self.assertEqual(self.store.load(data['id']), original)

    def test_failed_move_preserves_changed_rollback_destinations(self):
        unlink = Path.unlink
        for kind in ('new-file', 'in-place', 'same-bytes', 'link'):
            with self.subTest(replacement=kind):
                data = conversation(settings())
                self.store.save(data)
                original = deepcopy(data)
                source = self.store.path(data['id'])
                source_bytes = source.read_bytes()
                destination = self.store.folder / 'Destination' / source.name
                observed = {}
                def fail_source(path, *args, **kwargs):
                    if path != source:
                        return unlink(path, *args, **kwargs)
                    written = destination.read_bytes()
                    replacement = json.loads(written)
                    replacement.update(title='Newer external edit', revision=replacement['revision'] + 1)
                    content = written if kind == 'same-bytes' else json.dumps(replacement).encode()
                    if kind != 'in-place':
                        destination.rename(destination.with_suffix('.owned'))
                    if kind == 'link':
                        target = Path(self.temp.name) / 'external.json'
                        target.write_bytes(content)
                        destination.symlink_to(target)
                    else:
                        destination.write_bytes(content)
                    observed['content'] = content
                    raise OSError('Cannot retire source')
                with patch.object(Path, 'unlink', fail_source):
                    with self.assertRaises((OSError, ConflictError)) as error:
                        self.store.move(data, 'Destination')
                self.assertEqual(source.read_bytes(), source_bytes)
                self.assertTrue(destination.exists())
                self.assertEqual(destination.read_bytes(), observed['content'])
                self.assertEqual(destination.is_symlink(), kind == 'link')
                self.assertEqual(data, original)
                self.assertIn(str(destination), str(error.exception))

    def test_late_changes_before_move_cleanup_preserve_the_changed_file(self):
        from features.lm.conversations.storage import atomic_write_bytes
        for changed in ('source', 'destination', 'missing-source'):
            with self.subTest(changed=changed):
                data = conversation(settings())
                self.store.save(data)
                original = deepcopy(data)
                source = self.store.path(data['id'])
                before = source.read_bytes()
                destination = self.store.folder / 'Destination' / source.name
                observed = {}
                def publish(path, content, **kwargs):
                    result = atomic_write_bytes(path, content, **kwargs)
                    observed['published'] = content
                    if changed == 'missing-source':
                        source.unlink()
                    else:
                        target = source if changed == 'source' else destination
                        newer = json.loads(target.read_bytes())
                        newer.update(title='Newer external edit', revision=newer['revision'] + 1)
                        observed['content'] = json.dumps(newer).encode()
                        target.write_bytes(observed['content'])
                    return result
                with patch('features.lm.conversations.storage.atomic_write_bytes', side_effect=publish):
                    with self.assertRaises(ConflictError):
                        self.store.move(data, 'Destination')
                if changed == 'missing-source':
                    self.assertFalse(source.exists())
                else:
                    self.assertEqual(source.read_bytes(), observed['content'] if changed == 'source' else before)
                self.assertEqual(destination.read_bytes(), observed['content'] if changed == 'destination'
                                 else observed['published'])
                self.assertEqual(data, original)

    def test_move_cannot_bypass_another_window_edit_lease(self):
        data = conversation(settings())
        self.store.save(data)
        lease = self.store.lease(data['id'])
        try:
            with self.assertRaises(ConflictError):
                self.store.move(data, 'Other')
            self.store.move(data, 'Other', lease=lease)
            with self.assertRaises(ConflictError):
                self.store.lease(data['id'])
        finally:
            lease.unlock()

    def test_folder_escape_and_symlinks_are_rejected(self):
        for name in ('/tmp', '../outside', 'Work/../Outside', 'Work//Nested', r'Work\Other', 'CON', 'Ends.'):
            with self.assertRaises(ValueError):
                self.store.create_folder(name)
        self.store.create_folder('Valid')
        with TemporaryDirectory() as outside:
            (self.store.folder / 'Link').symlink_to(outside, target_is_directory=True)
            with self.assertRaises(ValueError):
                self.store.create_folder('Link/Nested')
            self.assertNotIn('Link', self.store.folders())

    def test_duplicate_ids_in_different_folders_are_preserved_and_reported(self):
        data = conversation(settings())
        self.store.save(data)
        duplicate = self.store.create_folder('Copy') / (data['id'] + '.json')
        duplicate.write_bytes(self.store.path(data['id']).read_bytes())
        records, warnings = self.store.list()
        self.assertEqual(records, [])
        self.assertEqual(len(warnings), 2)
        with self.assertRaises(ConflictError):
            self.store.load(data['id'])
        self.assertTrue(duplicate.exists())

    def test_physical_folder_wins_when_existing_json_is_moved_manually(self):
        data = conversation(settings())
        self.store.save(data)
        old = self.store.path(data['id'])
        target = self.store.create_folder('Manual/Placement') / old.name
        old.rename(target)
        loaded = self.store.load(data['id'])
        self.assertEqual(loaded['folder'], 'Manual/Placement')
        with self.assertRaises(ConflictError):
            self.store.save(data)
        self.store.delete(loaded)
        self.assertFalse(target.exists())


class DecoderTests(unittest.TestCase):
    def test_fragmented_utf8_crlf_and_usage(self):
        text = 'Bonjour 🌍'
        event = json.dumps({'choices': [{'delta': {'content': text}, 'finish_reason': None}]}, ensure_ascii=False)
        wire = (': heartbeat\r\n\r\ndata: ' + event + '\r\n\r\n' +
                'data: {"choices":[],"usage":{"total_tokens":12}}\n\n' +
                'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n' +
                'data: [DONE]\n\n').encode()
        decoder = StreamDecoder()
        received = ''.join(decoder.feed(bytes([byte])) for byte in wire)
        self.assertEqual(received, text)
        self.assertTrue(decoder.done)
        self.assertTrue(decoder.finished)
        self.assertEqual(decoder.usage['total_tokens'], 12)

    def test_stream_truncation_remains_detectable(self):
        decoder = StreamDecoder()
        decoder.feed(b'data: {"choices":[{"delta":{"content":"Partial"}}]}\n\n')
        self.assertEqual(decoder.text, 'Partial')
        self.assertFalse(decoder.done or decoder.finished)

    def test_invalid_records_and_tools_are_rejected(self):
        for wire in (b'data: {bad}\n\n', b'data: {"error":"secret"}\n\n',
                     b'data: {"choices":[{"delta":{"tool_calls":[{}]}}]}\n\n'):
            with self.assertRaises(ValueError):
                StreamDecoder().feed(wire)


if __name__ == '__main__':
    unittest.main()
