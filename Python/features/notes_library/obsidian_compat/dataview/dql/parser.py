"""Parse the DQL subset into small immutable syntax trees.

Query: LIST [WITHOUT ID] [expr] | TABLE [WITHOUT ID] expr [AS name], ... | TASK,
followed by FROM, WHERE, SORT, LIMIT, GROUP BY and FLATTEN in written order.
"""

import re
from dataclasses import dataclass

from ..values import DQLError, parse_duration

MAX_QUERY = 16 * 1024
MAX_TOKENS = 8192
MAX_DEPTH = 64
CLAUSES = frozenset({'from', 'where', 'sort', 'limit', 'group', 'flatten'})
DATE_WORDS = frozenset({'today', 'now', 'tomorrow', 'yesterday', 'sow', 'eow', 'som', 'eom', 'soy', 'eoy'})

EMOJI = '\U0001F000-\U0001FAFF☀-➿'
TOKEN = re.compile(r'''
    (?P<space>\s+)
  | (?P<link>!?\[\[[^\[\]\n]*\]\])
  | (?P<string>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')
  | (?P<number>\d+(?:\.\d+)?)
  | (?P<tag>\#[^\s#,()\[\]"]+)
  | (?P<ident>(?:[^\W\d]|[''' + EMOJI + r'''])(?:[\w-]|[''' + EMOJI + r'''])*)
  | (?P<op>=>|!=|<=|>=|&&|\|\||[=<>+\-*/%!()\[\]{},.:])
''', re.VERBOSE | re.UNICODE)


# Expressions ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Literal:
    value: object


@dataclass(frozen=True)
class Field:
    name: str


@dataclass(frozen=True)
class This:
    pass


@dataclass(frozen=True)
class Row:
    pass


@dataclass(frozen=True)
class Member:
    target: object
    name: str


@dataclass(frozen=True)
class Index:
    target: object
    index: object


@dataclass(frozen=True)
class Call:
    name: str
    arguments: tuple


@dataclass(frozen=True)
class Binary:
    operator: str
    left: object
    right: object


@dataclass(frozen=True)
class Unary:
    operator: str
    operand: object


@dataclass(frozen=True)
class ListLiteral:
    items: tuple


@dataclass(frozen=True)
class ObjectLiteral:
    pairs: tuple


@dataclass(frozen=True)
class LinkLiteral:
    target: str
    display: str | None
    embed: bool


@dataclass(frozen=True)
class LambdaLiteral:
    parameters: tuple
    body: object


# Sources -------------------------------------------------------------------------------
@dataclass(frozen=True)
class FolderSource:
    path: str


@dataclass(frozen=True)
class TagSource:
    tag: str


@dataclass(frozen=True)
class LinkSource:
    target: str
    outgoing: bool = False


@dataclass(frozen=True)
class SourceAnd:
    left: object
    right: object


@dataclass(frozen=True)
class SourceOr:
    left: object
    right: object


@dataclass(frozen=True)
class SourceNot:
    source: object


# Query ---------------------------------------------------------------------------------
@dataclass(frozen=True)
class Column:
    expression: object
    name: str


@dataclass(frozen=True)
class Query:
    kind: str
    without_id: bool
    columns: tuple
    commands: tuple


@dataclass(frozen=True)
class Token:
    kind: str
    value: str
    start: int

    def word(self):
        return self.value.lower() if self.kind == 'ident' else None


def tokenize(source):
    tokens, position = [], 0
    while position < len(source):
        match = TOKEN.match(source, position)
        if not match:
            raise DQLError(f'Unexpected character {source[position]!r} at position {position + 1}.')
        kind = match.lastgroup
        if kind != 'space':
            tokens.append(Token(kind, match.group(), position))
            if len(tokens) > MAX_TOKENS:
                raise DQLError('Data view query is too long.')
        position = match.end()
    return tokens


def string_value(text):
    quote = text[0]
    body = text[1:-1]
    # Only the quote and backslash are escapes, so regular-expression escapes like \d stay intact.
    return re.sub(r'\\([\\' + quote + '])', r'\1', body)


def link_parts(text):
    embed = text.startswith('!')
    inner = text[(3 if embed else 2):-2]
    target, _, display = inner.partition('|')
    return target.strip(), (display.strip() or None), embed


class Parser:
    def __init__(self, source):
        self.source = source
        self.tokens = tokenize(source)
        self.position = 0
        self.depth = 0

    # Token helpers ---------------------------------------------------------------------
    def peek(self, offset=0):
        index = self.position + offset
        return self.tokens[index] if index < len(self.tokens) else None

    def next(self):
        token = self.peek()
        if token is None:
            raise DQLError('Data view query ended unexpectedly.')
        self.position += 1
        return token

    def at_op(self, *values):
        token = self.peek()
        return token is not None and token.kind == 'op' and token.value in values

    def at_word(self, *words):
        token = self.peek()
        return token is not None and token.word() in words

    def expect_op(self, value):
        token = self.next()
        if token.kind != 'op' or token.value != value:
            raise self.error(f'Expected "{value}"', token)
        return token

    def expect_word(self, word):
        token = self.next()
        if token.word() != word:
            raise self.error(f'Expected {word.upper()}', token)
        return token

    def error(self, message, token=None):
        token = token or self.peek()
        where = f' near "{token.value}"' if token is not None else ' at the end'
        return DQLError(f'{message}{where}.')

    def at_clause_end(self):
        token = self.peek()
        return token is None or token.word() in CLAUSES

    def source_text(self, start, end):
        first = self.tokens[start].start
        last = self.tokens[end - 1]
        return self.source[first:last.start + len(last.value)]

    # Query -------------------------------------------------------------------------------
    def query(self):
        token = self.next()
        kind = token.word()
        if kind == 'calendar':
            raise DQLError('CALENDAR queries are not supported.')
        if kind not in ('list', 'table', 'task'):
            raise self.error('A query starts with LIST, TABLE or TASK', token)
        without_id = False
        if self.at_word('without') and self.peek(1) is not None and self.peek(1).word() == 'id':
            self.position += 2
            without_id = True
        columns = []
        if kind == 'list' and not self.at_clause_end():
            columns.append(self.column(alias=False))
        elif kind == 'table' and not self.at_clause_end():
            columns.append(self.column())
            while self.at_op(','):
                self.next()
                columns.append(self.column())
        commands = []
        while self.peek() is not None:
            commands.append(self.command())
        return Query(kind, without_id, tuple(columns), tuple(commands))

    def column(self, *, alias=True):
        start = self.position
        expression = self.expression()
        name = self.source_text(start, self.position)
        if alias and self.at_word('as'):
            self.next()
            token = self.next()
            if token.kind == 'string':
                name = string_value(token.value)
            elif token.kind == 'ident':
                name = token.value
            else:
                raise self.error('Expected a column name after AS', token)
        return Column(expression, name)

    def command(self):
        token = self.next()
        word = token.word()
        if word == 'from':
            return ('from', self.source_expression())
        if word == 'where':
            return ('where', self.expression())
        if word == 'sort':
            keys = [self.sort_key()]
            while self.at_op(','):
                self.next()
                keys.append(self.sort_key())
            return ('sort', tuple(keys))
        if word == 'limit':
            return ('limit', self.expression())
        if word == 'group':
            self.expect_word('by')
            expression = self.expression()
            return ('group', expression, self.alias(None))
        if word == 'flatten':
            start = self.position
            expression = self.expression()
            name = self.alias(self.source_text(start, self.position))
            return ('flatten', expression, name)
        raise self.error('Expected FROM, WHERE, SORT, LIMIT, GROUP BY or FLATTEN', token)

    def alias(self, default):
        if not self.at_word('as'):
            return default
        self.next()
        token = self.next()
        if token.kind == 'string':
            return string_value(token.value)
        if token.kind == 'ident':
            return token.value
        raise self.error('Expected a name after AS', token)

    def sort_key(self):
        expression = self.expression()
        descending = False
        if self.at_word('asc', 'ascending'):
            self.next()
        elif self.at_word('desc', 'descending'):
            self.next()
            descending = True
        return expression, descending

    # Sources -----------------------------------------------------------------------------
    def source_expression(self):
        left = self.source_and()
        while self.at_word('or'):
            self.next()
            left = SourceOr(left, self.source_and())
        return left

    def source_and(self):
        left = self.source_not()
        while self.at_word('and'):
            self.next()
            left = SourceAnd(left, self.source_not())
        return left

    def source_not(self):
        if self.at_op('-', '!'):
            self.next()
            return SourceNot(self.source_not())
        return self.source_atom()

    def source_atom(self):
        token = self.next()
        if token.kind == 'string':
            return FolderSource(string_value(token.value).strip().strip('/'))
        if token.kind == 'tag':
            return TagSource(token.value)
        if token.kind == 'link':
            return LinkSource(link_parts(token.value)[0])
        if token.kind == 'op' and token.value == '(':
            source = self.source_expression()
            self.expect_op(')')
            return source
        if token.word() == 'outgoing' and self.at_op('('):
            self.next()
            target = self.next()
            if target.kind != 'link':
                raise self.error('outgoing() takes a [[link]]', target)
            self.expect_op(')')
            return LinkSource(link_parts(target.value)[0], outgoing=True)
        if token.word() == 'csv':
            raise DQLError('CSV sources are not supported.')
        raise self.error('Expected a "folder", #tag or [[link]] source', token)

    # Expressions -------------------------------------------------------------------------
    def expression(self):
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise DQLError('Data view expression nests too deeply.')
        try:
            return self.or_expression()
        finally:
            self.depth -= 1

    def or_expression(self):
        left = self.and_expression()
        while self.at_word('or') or self.at_op('||'):
            self.next()
            left = Binary('or', left, self.and_expression())
        return left

    def and_expression(self):
        left = self.comparison()
        while self.at_word('and') or self.at_op('&&'):
            self.next()
            left = Binary('and', left, self.comparison())
        return left

    def comparison(self):
        left = self.additive()
        while self.at_op('=', '!=', '<', '>', '<=', '>='):
            operator = self.next().value
            left = Binary(operator, left, self.additive())
        return left

    def additive(self):
        left = self.multiplicative()
        while self.at_op('+', '-'):
            operator = self.next().value
            left = Binary(operator, left, self.multiplicative())
        return left

    def multiplicative(self):
        left = self.unary()
        while self.at_op('*', '/', '%'):
            operator = self.next().value
            left = Binary(operator, left, self.unary())
        return left

    def unary(self):
        if self.at_op('!', '-'):
            operator = self.next().value
            self.depth += 1
            if self.depth > MAX_DEPTH:
                raise DQLError('Data view expression nests too deeply.')
            try:
                return Unary(operator, self.unary())
            finally:
                self.depth -= 1
        return self.postfix(self.primary())

    def postfix(self, value):
        while True:
            if self.at_op('.'):
                self.next()
                token = self.next()
                if token.kind != 'ident':
                    raise self.error('Expected a field name after "."', token)
                value = Member(value, token.value)
            elif self.at_op('['):
                self.next()
                index = self.expression()
                self.expect_op(']')
                value = Index(value, index)
            else:
                return value

    def lambda_ahead(self):
        offset, names = 1, []
        while True:
            token = self.peek(offset)
            if token is None:
                return None
            if token.kind == 'op' and token.value == ')':
                after = self.peek(offset + 1)
                return tuple(names) if after is not None and after.kind == 'op' and after.value == '=>' else None
            if token.kind != 'ident':
                return None
            names.append(token.value)
            separator = self.peek(offset + 1)
            if separator is None:
                return None
            if separator.kind == 'op' and separator.value == ',':
                offset += 2
            else:
                offset += 1

    def primary(self):
        token = self.peek()
        if token is None:
            raise DQLError('Data view expression ended unexpectedly.')
        if token.kind == 'op' and token.value == '(':
            parameters = self.lambda_ahead()
            if parameters is not None:
                # "(" names and commas ")" "=>"
                self.position += 2 * len(parameters) + 2 if parameters else 3
                return LambdaLiteral(parameters, self.expression())
            self.next()
            value = self.expression()
            self.expect_op(')')
            return value
        self.next()
        if token.kind == 'number':
            return Literal(float(token.value) if '.' in token.value else int(token.value))
        if token.kind == 'string':
            return Literal(string_value(token.value))
        if token.kind == 'link':
            return LinkLiteral(*link_parts(token.value))
        if token.kind == 'op' and token.value == '[':
            items = []
            while not self.at_op(']'):
                items.append(self.expression())
                if not self.at_op(']'):
                    self.expect_op(',')
            self.next()
            return ListLiteral(tuple(items))
        if token.kind == 'op' and token.value == '{':
            pairs = []
            while not self.at_op('}'):
                key = self.next()
                if key.kind not in ('ident', 'string'):
                    raise self.error('Expected an object key', key)
                self.expect_op(':')
                pairs.append((key.value if key.kind == 'ident' else string_value(key.value), self.expression()))
                if not self.at_op('}'):
                    self.expect_op(',')
            self.next()
            return ObjectLiteral(tuple(pairs))
        if token.kind == 'ident':
            if token.value in ('true', 'false'):
                return Literal(token.value == 'true')
            if token.value == 'null':
                return Literal(None)
            if token.value == 'this':
                return This()
            if token.value == 'row':
                return Row()
            if self.at_op('('):
                return self.call(token.value)
            return Field(token.value)
        raise self.error('Unexpected token', token)

    def call(self, name):
        self.expect_op('(')
        lowered = name.lower()
        if lowered in ('date', 'dur') and not self.at_op(')'):
            literal = self.word_argument(lowered)
            if literal is not None:
                return Call(lowered, (Literal(literal),))
        arguments = []
        while not self.at_op(')'):
            arguments.append(self.expression())
            if not self.at_op(')'):
                self.expect_op(',')
        self.next()
        return Call(lowered, tuple(arguments))

    def word_argument(self, name):
        """date(today) and dur(1 day) take unquoted words."""
        end = self.position
        while end < len(self.tokens) and not (self.tokens[end].kind == 'op' and self.tokens[end].value in '()'):
            end += 1
        if end >= len(self.tokens) or self.tokens[end].value != ')' or end == self.position:
            return None
        words = self.tokens[self.position:end]
        text = self.source_text(self.position, end)
        if name == 'date' and len(words) == 1 and words[0].word() in DATE_WORDS:
            value = words[0].word()
        elif name == 'dur' and all(token.kind in ('number', 'ident') or token.value == ',' for token in words) \
                and words[0].kind == 'number' and parse_duration(text) is not None:
            value = text
        else:
            return None
        self.position = end + 1
        return value


def parse_query(source):
    if not isinstance(source, str) or len(source) > MAX_QUERY:
        raise DQLError('Data view queries are limited to 16 KiB.')
    # Lines that start with // are comments.
    source = '\n'.join(line for line in source.splitlines() if not line.lstrip().startswith('//'))
    if not source.strip():
        raise DQLError('Empty data view query.')
    return Parser(source).query()


def parse_expression(source):
    parser = Parser(source)
    value = parser.expression()
    if parser.peek() is not None:
        raise parser.error('Unexpected text after the expression')
    return value
