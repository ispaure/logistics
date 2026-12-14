"""Plan a note's data view blocks: the top-level dataview and dataviewjs fences and their line spans."""

import re
from dataclasses import dataclass
from markdown_it import MarkdownIt
from commonUtils.formats.markdown import split_frontmatter


MAX_OUTPUT = 1024 * 1024


def source_lines(text):
    """CommonMark counts CR/LF lines, not Unicode separators inside text."""
    lines = re.findall(r'[^\r\n]*(?:\r\n|\r|\n|$)', text)
    return lines[:-1] if lines and not lines[-1] else lines


@dataclass
class ViewPlan:
    """A note's source, each executable fence's line span and its block.

    Every entry in `blocks` is a ``{"language", "source"}`` block: ``dataviewjs``
    JavaScript or a ``dataview`` query.
    """
    source: str
    spans: list
    blocks: list

    def render(self, results=None):
        lines = source_lines(self.source)
        for index in reversed(range(len(self.spans))):
            start, end = self.spans[index]
            value = results[index] if results is not None else 'Loading data view…'
            lines[start:end] = ['\n' + value + '\n\n']
        return ''.join(lines)


LANGUAGES = ('dataview', 'dataviewjs')


def view_plan(text):
    """Only complete, top-level Dataview fences execute; examples stay literal."""
    spans, blocks = [], []
    parts = split_frontmatter(text)
    offset = len(source_lines(parts.prefix))
    lines = source_lines(text)
    for token in MarkdownIt('commonmark').parse(parts.body):
        language = token.info.strip().lower()
        if token.type != 'fence' or token.level or language not in LANGUAGES:
            continue
        start, end = token.map
        start, end = start + offset, end + offset
        # CommonMark also emits a fence token for an unclosed code block.
        closing = lines[end - 1].strip() if end > start + 1 else ''
        if len(closing) < len(token.markup) or closing.strip(token.markup[0]):
            continue
        spans.append((start, end))
        blocks.append(dict(language=language, source=token.content))
    if len(blocks) > 64 or sum(len(block['source'].encode('utf-8')) for block in blocks) > MAX_OUTPUT:
        raise ValueError('Data views exceed the 64-block / 1 MiB script limit.')
    return ViewPlan(text, spans, blocks)
