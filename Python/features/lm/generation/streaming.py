"""Portable SSE framing for OpenAI-compatible responses."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
from ..conversations.records import MAX_TEXT
from commonUtils.runtime.streams.sse import SSEDataDecoder, SSERecordLimit


def response_reasoning(delta):
    text = delta.get('reasoning_content') or delta.get('reasoning') or ''
    if not isinstance(text, str):
        raise ValueError('Unsupported reasoning response format.')
    return text


class ToolAccessDenied(ValueError):
    """A response requested tools outside this request's capabilities."""


class StreamDecoder:
    """SSE framing accepts arbitrary UTF-8/network boundaries and CRLF lines."""

    def __init__(self, *, allow_tools=False, max_choices=None):
        self.allow_tools = allow_tools
        self.max_choices = max_choices
        self.tool_calls = {}
        self.events = SSEDataDecoder(max_record=2 * 1024 * 1024)
        self.done = False
        self.finished = False
        self.finish_reason = None
        self.usage = None
        self.text = ""
        self.reasoning_text = ''

    def feed(self, chunk):
        try:
            return self._feed_events(chunk)
        except SSERecordLimit:
            raise ValueError("Server stream record exceeds the size limit.") from None

    def _feed_events(self, chunk):
        fragments = []
        for value in self.events.feed(chunk):
            if value == "[DONE]":
                self.done = True
                continue
            if self.done:
                raise ValueError("Server sent data after the end of the response.")
            parsed_choice = self._parse_event(value)
            if parsed_choice is None:
                continue
            delta, finish_reason = parsed_choice
            self._accumulate_tool_fragments(delta, finish_reason)
            fragments.append(self._accumulate_message_delta(delta))
            if finish_reason is not None:
                self.finished = True
                self.finish_reason = finish_reason
        return "".join(fragments)

    def _parse_event(self, value):
        event = json.loads(value)
        if not isinstance(event, dict) or "error" in event:
            raise ValueError("Server returned an invalid response or generation error.")
        usage = event.get("usage")
        if isinstance(usage, dict):
            self.usage = usage

        choices = event.get("choices", [])
        if not isinstance(choices, list):
            raise ValueError("Invalid response choices.")
        if self.max_choices is not None and len(choices) > self.max_choices:
            raise ValueError("Only one text response is supported.")
        if not choices:
            return None

        choice = choices[0]
        if not isinstance(choice, dict):
            raise ValueError("Invalid response choice.")
        delta = choice.get("delta", {})
        if not isinstance(delta, dict):
            raise ValueError("Invalid response delta.")
        return delta, choice.get("finish_reason")

    def _accumulate_tool_fragments(self, delta, finish_reason):
        tool_fragments = delta.get("tool_calls", [])
        if not (
            tool_fragments
            or delta.get("function_call")
            or finish_reason in ("tool_calls", "function_call")
        ):
            return
        if not self.allow_tools:
            raise ToolAccessDenied("This chat client does not execute model tools.")

        for fragment in tool_fragments:
            index = fragment["index"]
            if type(index) is not int or not 0 <= index < 8:
                raise ValueError("Invalid tool index.")
            call = self.tool_calls.setdefault(
                index,
                dict(id="", type="function", function=dict(name="", arguments="")),
            )
            for key in ("id", "type"):
                if key in fragment:
                    call[key] = fragment[key]
            for key in ("name", "arguments"):
                value = fragment.get("function", {}).get(key, "")
                if not isinstance(value, str):
                    raise ValueError("Invalid tool fragment.")
                call["function"][key] += value
                if len(call["function"][key]) > 65536:
                    raise ValueError("Tool call exceeds size limit.")

    def _accumulate_message_delta(self, delta):
        text = delta.get("content") or ""
        if not isinstance(text, str):
            raise ValueError("Only text responses are supported.")
        reasoning = response_reasoning(delta)
        if len(self.text) + len(text) + len(self.reasoning_text) + len(reasoning) > MAX_TEXT:
            raise ValueError("Response exceeds the text size limit.")
        self.reasoning_text += reasoning
        self.text += text
        return text
