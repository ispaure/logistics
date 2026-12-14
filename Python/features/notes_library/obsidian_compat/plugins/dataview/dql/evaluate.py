"""Run a parsed DQL query over a render's pages and shape its list or table result.

Evaluation is bounded (steps, rows, nesting) and checks cancellation, because it
runs inside a host read request.
"""

from datetime import date, datetime, timedelta

from commonUtils.runtime.operations import check_cancelled

from ..pages import FileFields, Page, field_lookup
from ..values import (DQLError, Lambda, Link, compare, display, equal, frozen, instant, sort_key,
                      to_wire, truthy)
from .functions import call_function
from .parser import (Binary, Call, Field, FolderSource, Index, LambdaLiteral, LinkLiteral, LinkSource,
                     ListLiteral, Literal, Member, ObjectLiteral, Row, SourceAnd, SourceNot, SourceOr,
                     TagSource, This, Unary, parse_query)

MAX_STEPS = 4_000_000
MAX_ROWS = 10_000


class EvaluationLimit(DQLError):
    """The query exceeded a bound; it ends the query rather than one row."""


class FileOverlay:
    """`file.*` of a flattened row, where FLATTEN replaced some `file.` fields."""

    def __init__(self, base, overrides):
        self.base, self.overrides = base, overrides

    def get(self, name):
        if name in self.overrides:
            return self.overrides[name]
        return self.base.get(name) if self.base is not None else None

    def wire_value(self):
        return self.base.wire_value() if self.base is not None else None


class DerivedRow:
    """A FLATTEN or GROUP BY row: its own fields over an optional page."""

    def __init__(self, base, values, *, group=False):
        self.base, self.values, self.group = base, values, group

    def field(self, name):
        value = field_lookup(self.values, name)
        if value is not None or name in self.values:
            return value
        if name == 'file':
            overrides = {key[5:]: item for key, item in self.values.items() if key.startswith('file.')}
            base = self.base.field('file') if self.base is not None else None
            return FileOverlay(base, overrides) if overrides else base
        return self.base.field(name) if self.base is not None else None

    @property
    def page(self):
        base = self.base
        while isinstance(base, DerivedRow):
            base = base.base
        return base

    def wire_value(self):
        page = self.page
        return page.wire_value() if page is not None else display(self.values.get('key'))


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def as_moment(value):
    return value if isinstance(value, datetime) else datetime.combine(value, datetime.min.time())


class Evaluation:
    def __init__(self, pages, *, cancelled=lambda: False, now=None):
        self.pages, self.cancelled = pages, cancelled
        self.now = now or datetime.now()
        self.steps = 0
        self._source_cache = {}

    def tick(self):
        self.steps += 1
        if self.steps % 2048 == 0:
            check_cancelled(self.cancelled)
        if self.steps > MAX_STEPS:
            raise EvaluationLimit('Data view query exceeds its evaluation limit.')

    # Expressions ---------------------------------------------------------------------
    def evaluate(self, node, row, scope=None):
        self.tick()
        kind = type(node)
        if kind is Literal:
            return node.value
        if kind is Field:
            if scope and node.name in scope:
                return scope[node.name]
            return row.field(node.name) if row is not None else None
        if kind is This:
            return self.pages.current
        if kind is Row:
            return row
        if kind is Member:
            return self.member(self.evaluate(node.target, row, scope), node.name)
        if kind is Index:
            return self.index(self.evaluate(node.target, row, scope), self.evaluate(node.index, row, scope))
        if kind is Binary:
            if node.operator == 'and':
                return truthy(self.evaluate(node.left, row, scope)) and truthy(self.evaluate(node.right, row, scope))
            if node.operator == 'or':
                return truthy(self.evaluate(node.left, row, scope)) or truthy(self.evaluate(node.right, row, scope))
            return self.binary(node.operator, self.evaluate(node.left, row, scope),
                               self.evaluate(node.right, row, scope))
        if kind is Unary:
            value = self.evaluate(node.operand, row, scope)
            if node.operator == '!':
                return not truthy(value)
            if number(value):
                return -value
            if isinstance(value, timedelta):
                return -value
            return None
        if kind is Call:
            if scope and node.name in scope and isinstance(scope[node.name], Lambda):
                return self.call(scope[node.name], [self.evaluate(item, row, scope) for item in node.arguments])
            arguments = [self.evaluate(item, row, scope) for item in node.arguments]
            return call_function(self, node.name, arguments)
        if kind is ListLiteral:
            return [self.evaluate(item, row, scope) for item in node.items]
        if kind is ObjectLiteral:
            return {key: self.evaluate(value, row, scope) for key, value in node.pairs}
        if kind is LinkLiteral:
            return self.pages.link(node.target, node.display) if node.target else self.pages.current.file.get('link')
        if kind is LambdaLiteral:
            return Lambda(node.parameters, node.body, (row, dict(scope or {})))
        raise DQLError('Unsupported data view expression.')

    def call(self, function, arguments):
        if not isinstance(function, Lambda):
            raise DQLError('Expected a function such as (x) => x.')
        row, scope = function.scope
        scope = dict(scope)
        scope.update(zip(function.parameters, list(arguments) + [None] * len(function.parameters)))
        return self.evaluate(function.body, row, scope)

    def member(self, value, name):
        if value is None:
            return None
        if isinstance(value, (Page, DerivedRow)):
            return value.field(name)
        if isinstance(value, (FileFields, FileOverlay)):
            return value.get(name)
        if isinstance(value, dict):
            return field_lookup(value, name)
        if isinstance(value, Link):
            page = self.pages.page(value)
            return page.field(name) if page is not None else None
        if isinstance(value, (list, tuple)):
            result = []
            for item in value:
                self.tick()
                item = self.member(item, name)
                if isinstance(item, (list, tuple)):
                    result.extend(item)
                elif item is not None:
                    result.append(item)
            return result
        if isinstance(value, (date, datetime)):
            moment = as_moment(value)
            parts = dict(year=moment.year, month=moment.month, day=moment.day, hour=moment.hour,
                         minute=moment.minute, second=moment.second, millisecond=moment.microsecond // 1000,
                         weekday=moment.isoweekday(), week=moment.isocalendar()[1],
                         weekyear=moment.isocalendar()[0], quarter=(moment.month - 1) // 3 + 1,
                         ts=int(instant(value).timestamp() * 1000) if moment.year > 1 else None)
            return parts.get(name)
        if isinstance(value, timedelta):
            seconds = value.total_seconds()
            parts = dict(days=seconds / 86400, hours=seconds / 3600, minutes=seconds / 60, seconds=seconds,
                         weeks=seconds / 604800)
            return parts.get(name)
        if isinstance(value, str) and name == 'length':
            return len(value)
        return None

    def index(self, value, key):
        if value is None or key is None:
            return None
        if isinstance(value, (list, tuple, str)) and number(key):
            position = int(key)
            return value[position] if -len(value) <= position < len(value) else None
        if isinstance(key, str):
            return self.member(value, key)
        return None

    def binary(self, operator, left, right):
        if operator == '=':
            return equal(left, right)
        if operator == '!=':
            return not equal(left, right)
        if operator in ('<', '>', '<=', '>='):
            result = compare(left, right)
            return {'<': result < 0, '>': result > 0, '<=': result <= 0, '>=': result >= 0}[operator]
        if operator == '+':
            if isinstance(left, str) or isinstance(right, str):
                return display(left) + display(right)
            if number(left) and number(right):
                return left + right
            if isinstance(left, list) and isinstance(right, list):
                return left + right
            if isinstance(left, dict) and isinstance(right, dict):
                return {**left, **right}
            if isinstance(left, timedelta) and isinstance(right, timedelta):
                return left + right
            if isinstance(left, timedelta) and isinstance(right, (date, datetime)):
                left, right = right, left
            if isinstance(left, (date, datetime)) and isinstance(right, timedelta):
                return self.shift(left, right)
            return None
        if operator == '-':
            if number(left) and number(right):
                return left - right
            if isinstance(left, (date, datetime)) and isinstance(right, (date, datetime)):
                return instant(left) - instant(right)
            if isinstance(left, (date, datetime)) and isinstance(right, timedelta):
                return self.shift(left, -right)
            if isinstance(left, timedelta) and isinstance(right, timedelta):
                return left - right
            return None
        if operator == '*':
            if number(left) and number(right):
                return left * right
            if isinstance(left, timedelta) and number(right):
                return left * right
            if number(left) and isinstance(right, timedelta):
                return right * left
            if isinstance(left, str) and number(right) and 0 <= right <= 10000:
                return left * int(right)
            return None
        if operator == '/':
            if number(left) and number(right):
                return None if right == 0 else left / right
            if isinstance(left, timedelta) and number(right) and right:
                return left / right
            return None
        if operator == '%':
            if number(left) and number(right) and right:
                return left % right
            return None
        raise DQLError(f'Unsupported operator {operator}.')

    @staticmethod
    def shift(value, duration):
        if isinstance(value, datetime) or duration % timedelta(days=1):
            return as_moment(value) + duration
        return value + duration

    # Sources -------------------------------------------------------------------------
    def source_paths(self, source):
        cached = self._source_cache.get(id(source))
        if cached is not None:
            return cached
        pages = self.pages
        everything = set(pages.by_path)
        if isinstance(source, FolderSource):
            folder = source.path
            if not folder:
                paths = everything
            else:
                # A folder selects its tree; otherwise the path names one note.
                paths = {path for path in everything if path.startswith(folder + '/')}
                if not paths:
                    paths = {path for path in (folder, folder + '.md', folder + '.markdown') if path in everything}
        elif isinstance(source, TagSource):
            wanted = source.tag.casefold()
            paths = set()
            for page in pages.pages:
                self.tick()
                if any(tag.casefold() == wanted for tag in page.file.get('tags') or ()):
                    paths.add(page.path)
        elif isinstance(source, LinkSource):
            page = pages.page(source.target) if source.target else pages.current
            if page is None:
                paths = set()
            else:
                links = page.file.get('outlinks' if source.outgoing else 'inlinks') or ()
                paths = {link.path for link in links} & everything
        elif isinstance(source, SourceAnd):
            paths = self.source_paths(source.left) & self.source_paths(source.right)
        elif isinstance(source, SourceOr):
            paths = self.source_paths(source.left) | self.source_paths(source.right)
        elif isinstance(source, SourceNot):
            paths = everything - self.source_paths(source.source)
        else:
            raise DQLError('Unsupported data view source.')
        self._source_cache[id(source)] = paths
        return paths

    # Commands ------------------------------------------------------------------------
    def filtered(self, rows, expression):
        kept, failures = [], []
        for row in rows:
            try:
                if truthy(self.evaluate(expression, row)):
                    kept.append(row)
            except EvaluationLimit:
                raise
            except DQLError as error:
                failures.append(error)
        if failures and len(failures) == len(rows):
            raise failures[0]
        return kept

    def sorted_rows(self, rows, keys):
        rows = list(rows)
        for expression, descending in reversed(keys):
            values = {}
            for row in rows:
                try:
                    values[id(row)] = sort_key(self.evaluate(expression, row))
                except EvaluationLimit:
                    raise
                except DQLError:
                    values[id(row)] = sort_key(None)
            rows.sort(key=lambda row: values[id(row)], reverse=descending)
        return rows

    def grouped_rows(self, rows, expression, name):
        groups = {}
        for row in rows:
            key = self.evaluate(expression, row)
            entry = groups.setdefault(frozen(key), (key, []))
            entry[1].append(row)
        result = []
        for key, members in sorted(groups.values(), key=lambda entry: sort_key(entry[0])):
            values = {'key': key, 'rows': members}
            if name:
                values[name] = key
            result.append(DerivedRow(None, values, group=True))
        return result

    def flattened_rows(self, rows, expression, name):
        result = []
        for row in rows:
            value = self.evaluate(expression, row)
            for item in (value if isinstance(value, (list, tuple)) else [value]):
                result.append(DerivedRow(row, {name: item}))
                if len(result) > MAX_ROWS:
                    raise EvaluationLimit('Data view results exceed 10,000 rows.')
        return result

    def run(self, query):
        if query.kind == 'task':
            raise DQLError('TASK queries are not supported yet; use LIST or TABLE.')
        rows = list(self.pages.pages)
        grouped = False
        group_name = None
        for command in query.commands:
            check_cancelled(self.cancelled)
            kind = command[0]
            if kind == 'from':
                if grouped:
                    raise DQLError('FROM must come before GROUP BY.')
                paths = self.source_paths(command[1])
                rows = [row for row in rows if (row.page if isinstance(row, DerivedRow) else row).path in paths]
            elif kind == 'where':
                rows = self.filtered(rows, command[1])
            elif kind == 'sort':
                rows = self.sorted_rows(rows, command[1])
            elif kind == 'limit':
                limit = self.evaluate(command[1], None)
                if not number(limit) or limit < 0:
                    raise DQLError('LIMIT expects a positive number.')
                rows = rows[:int(limit)]
            elif kind == 'group':
                rows = self.grouped_rows(rows, command[1], command[2])
                grouped, group_name = True, command[2]
            elif kind == 'flatten':
                rows = self.flattened_rows(rows, command[1], command[2])
        if len(rows) > MAX_ROWS:
            raise EvaluationLimit('Data view results exceed 10,000 rows.')
        return self.shape(query, rows, grouped, group_name)

    # Results -------------------------------------------------------------------------
    def identity(self, row):
        if isinstance(row, DerivedRow) and row.group:
            return row.values['key']
        page = row.page if isinstance(row, DerivedRow) else row
        return page.file.get('link') if page is not None else None

    def cell(self, value):
        return '-' if value is None else to_wire(value)

    def shape(self, query, rows, grouped, group_name):
        columns = query.columns
        if query.kind == 'list':
            items = []
            for row in rows:
                item = {}
                if columns:
                    item['value'] = self.cell(self.evaluate(columns[0].expression, row))
                if not query.without_id or not columns:
                    item['id'] = self.cell(self.identity(row))
                if grouped and not columns:
                    item['children'] = [{'id': self.cell(self.identity(member))} for member in row.values['rows']]
                items.append(item)
            return {'type': 'list', 'items': items}
        headers = [] if query.without_id else [(group_name or 'Group') if grouped else 'File']
        headers += [column.name for column in columns]
        table = []
        for row in rows:
            cells = [] if query.without_id else [self.cell(self.identity(row))]
            cells += [self.cell(self.evaluate(column.expression, row)) for column in columns]
            table.append(cells)
        if not headers:
            raise DQLError('A TABLE WITHOUT ID needs at least one column.')
        return {'type': 'table', 'headers': headers, 'rows': table}


def run_query(source, pages, *, cancelled=lambda: False, now=None):
    """Parse and run one ```dataview``` block; return its wire result for the worker."""
    query = parse_query(source)
    return Evaluation(pages, cancelled=cancelled, now=now).run(query)
