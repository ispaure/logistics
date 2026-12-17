"""Source offsets for Markdown destinations admitted by the reader's parser."""

import re
from functools import lru_cache

from commonUtils.formats.markdown.tokens import ALIAS, EMBED, markdown_parser


def _destination(state, start, limit, wiki):
    if wiki:
        match = (EMBED if state.src[start] == '!' else ALIAS).match(state.src, start, limit)
        if match:
            return match.span(3 if match.lastindex and match[1] is None else 1)
        return None
    bracket = start + (state.src[start] == '!')
    end = state.md.helpers.parseLinkLabel(state, bracket)
    if end >= 0 and state.src[end + 1:end + 2] == '(':
        return _parse_destination(state.md, state.src, end + 2, limit)
    return None


def _parse_destination(parser, source, start, limit):
    while start < limit and source[start].isspace():
        start += 1
    if start < limit:
        value = parser.helpers.parseLinkDestination(source, start, limit)
        if value.ok:
            angle = int(source[start] == '<')
            return start + angle, value.pos - angle
    return None


@lru_cache(maxsize=1)
def _parser():
    parser = markdown_parser(wiki_images=True)
    parser.options['inline_definitions'] = True

    def tracked(rule, wiki):
        def parse(state, silent):
            start, count = state.pos, len(state.tokens)
            if not rule(state, silent):
                return False
            if not silent:
                end = state.pos
                span = _destination(state, start, end, wiki)
                state.pos = end
                if span:
                    for token in state.tokens[count:]:
                        if token.type in ('link_open', 'image'):
                            token.meta['destination'] = (*span, wiki)
                            break
            return True
        return parse

    for name, rule in zip(parser.inline.ruler.get_active_rules(), parser.inline.ruler.getRules('')):
        if name in ('link', 'image', 'wiki_alias', 'wiki_embed'):
            parser.inline.ruler.at(name, tracked(rule, name.startswith('wiki_')))
    return parser


def markdown_destinations(source):
    """Yield exact path spans. Code spans, comments and fenced examples stay literal."""
    parser = _parser()
    lines = [0, *(m.end() for m in re.finditer(r'\r\n|\r|\n', source)), len(source)]
    cursor = 0
    for token in parser.parse(source):
        if token.map is None:
            continue
        begin, limit = (lines[n] for n in token.map)
        if token.type == 'definition':
            label = re.match(r'[^\r\n]*?\]:', source[begin:limit])
            if label:
                span = _parse_destination(parser, source, begin + label.end(), limit)
                if span and parser.normalizeLink(source[slice(*span)]) == token.meta['url']:
                    yield *span, False
        if token.type != 'inline':
            continue
        spans = [child.meta['destination'] for child in token.children if 'destination' in child.meta]
        # Inline token content omits list and quote markers. Each unchanged line
        # can still be located precisely within the parser's original block.
        position = max(begin, cursor)
        offset = 0
        for piece in token.content.split('\n'):
            at = source.find(piece, position, limit)
            if at >= 0:
                for left, right, wiki in spans:
                    if offset <= left < right <= offset + len(piece):
                        yield at + left - offset, at + right - offset, wiki
                position = at + len(piece)
            offset += len(piece) + 1
            newline = re.search(r'\r\n|\r|\n', source[position:limit]) if offset < len(token.content) else None
            if newline:
                position += newline.end()
        cursor = position
