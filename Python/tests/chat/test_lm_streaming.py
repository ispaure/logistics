"""Shared stream decoding retains mobile policy without importing Qt."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from io import BytesIO
import json
import unittest
from unittest.mock import Mock, patch

from features.lm.generation.streaming import StreamDecoder, ToolAccessDenied
from features.lm.generation.mobile.transport import ChatClient


def event(value):
    return ('data: ' + json.dumps(value) + '\n\n').encode()


class SharedStreamTests(unittest.TestCase):
    def test_reasoning_fields_stream_separately_from_answer_across_utf8_boundaries(self):
        wire = event(dict(choices=[dict(delta=dict(reasoning='Planning é. '))]))
        wire += event(dict(choices=[dict(delta=dict(reasoning_content='Checking.'))]))
        wire += event(dict(choices=[dict(delta=dict(content='Final answer'), finish_reason='stop')]))
        decoder = StreamDecoder()
        answer = ''.join(decoder.feed(wire[i:i + 3]) for i in range(0, len(wire), 3))
        self.assertEqual(answer, 'Final answer')
        self.assertEqual(decoder.reasoning_text, 'Planning é. Checking.')

    def test_reasoning_is_bounded_and_rejects_unsupported_structures(self):
        for delta in (dict(reasoning={'text': 'wrong shape'}), dict(reasoning='x' * 20, content='y' * 20)):
            with self.subTest(delta=delta), patch('features.lm.generation.streaming.MAX_TEXT', 30), self.assertRaises(ValueError):
                StreamDecoder().feed(event(dict(choices=[dict(delta=delta)])))

    def test_tool_fragments_accumulate_alongside_message_deltas(self):
        decoder = StreamDecoder(allow_tools=True)
        first = dict(index=2, id='call-1', type='function',
                     function=dict(name='look', arguments='{"id":'))
        second = dict(index=2, function=dict(name='up', arguments='1}'))
        wire = event(dict(choices=[dict(delta=dict(content='Look ', reasoning='Planning. ', tool_calls=[first]))]))
        wire += event(dict(choices=[dict(delta=dict(content='up', reasoning='Ready.', tool_calls=[second]),
                                         finish_reason='tool_calls')]))
        wire += event(dict(choices=[], usage=dict(total_tokens=12)))
        self.assertEqual(decoder.feed(wire), 'Look up')
        self.assertEqual(decoder.text, 'Look up')
        self.assertEqual(decoder.reasoning_text, 'Planning. Ready.')
        self.assertEqual(decoder.tool_calls, {
            2: dict(id='call-1', type='function', function=dict(name='lookup', arguments='{"id":1}')),
        })
        self.assertTrue(decoder.finished)
        self.assertEqual(decoder.finish_reason, 'tool_calls')
        self.assertFalse(decoder.done)

        done = b'data: [DONE]\n\n'
        with self.assertRaisesRegex(ValueError, 'after the end of the response'):
            decoder.feed(done + done + event(dict(choices=[], usage=dict(total_tokens=99))))
        self.assertTrue(decoder.done)
        self.assertEqual(decoder.usage, dict(total_tokens=12))

    def test_tool_denial_keeps_earlier_text_and_usage_from_the_rejected_record(self):
        decoder = StreamDecoder()
        wire = event(dict(choices=[dict(delta=dict(content='Kept', reasoning='Also kept'))]))
        wire += event(dict(usage=dict(total_tokens=8), choices=[
            dict(delta=dict(content='Rejected', reasoning='Rejected'), finish_reason='tool_calls'),
        ]))
        with self.assertRaises(ToolAccessDenied):
            decoder.feed(wire)
        self.assertEqual(decoder.text, 'Kept')
        self.assertEqual(decoder.reasoning_text, 'Also kept')
        self.assertEqual(decoder.usage, dict(total_tokens=8))
        self.assertEqual(decoder.tool_calls, {})
        self.assertFalse(decoder.finished)
        self.assertIsNone(decoder.finish_reason)

    def test_tool_fragment_limit_is_checked_before_message_and_finish_updates(self):
        decoder = StreamDecoder(allow_tools=True)
        first = dict(index=0, function=dict(name='lookup', arguments='x' * 65536))
        decoder.feed(event(dict(choices=[dict(delta=dict(tool_calls=[first]))])))
        next_call = dict(index=1, function=dict(name='other'))
        overflow = dict(index=0, function=dict(arguments='y'))
        delta = dict(content='Rejected', reasoning='Rejected', tool_calls=[next_call, overflow])
        with self.assertRaisesRegex(ValueError, 'Tool call exceeds size limit'):
            decoder.feed(event(dict(choices=[dict(delta=delta, finish_reason='tool_calls')])))
        self.assertEqual(decoder.tool_calls[1]['function']['name'], 'other')
        self.assertEqual(decoder.text, '')
        self.assertEqual(decoder.reasoning_text, '')
        self.assertFalse(decoder.finished)

    def test_desktop_chunks_and_mobile_lines_produce_the_same_reply(self):
        wire = event(dict(choices=[dict(delta=dict(content='Hello é'))]))
        wire += event(dict(choices=[dict(delta={}, finish_reason='stop')]))
        wire += b'data: [DONE]\n\n'
        decoder = StreamDecoder()
        fragments = [decoder.feed(wire[i:i + 3]) for i in range(0, len(wire), 3)]
        client = ChatClient('http://127.0.0.1/v1')
        connection, response = Mock(), BytesIO(wire)
        client.request = Mock(return_value=(connection, response))
        mobile = []
        self.assertEqual(client._stream({}, mobile.append), decoder.finish_reason)
        self.assertEqual(''.join(mobile), ''.join(fragments))
        self.assertEqual(''.join(mobile), 'Hello é')
        self.assertTrue(response.closed)
        connection.close.assert_called_once()

    def test_mobile_single_choice_and_legacy_tool_rejection(self):
        for choices in ([dict(delta={}), dict(delta={})],
                        [dict(delta=dict(function_call=dict(name='tool')))]):
            client = ChatClient('http://127.0.0.1/v1')
            response = BytesIO(event(dict(choices=choices)))
            client.request = Mock(return_value=(Mock(), response))
            with self.subTest(choices=choices), self.assertRaises(ValueError):
                client._stream({}, lambda text: None)
            self.assertTrue(response.closed)

    def test_mobile_reply_limit_keeps_only_already_published_fragments(self):
        wire = event(dict(choices=[dict(delta=dict(content='x' * 40000))])) * 7
        client = ChatClient('http://127.0.0.1/v1')
        response = BytesIO(wire)
        client.request = Mock(return_value=(Mock(), response))
        fragments = []
        with self.assertRaisesRegex(ValueError, '256 KiB'):
            client._stream({}, fragments.append)
        self.assertEqual(len(''.join(fragments)), 240000)
        self.assertTrue(response.closed)
