"""Dataview values: links, dates, durations, ordering, truthiness and display text.

`to_wire` encodes a value for the worker, which renders DQL and dataviewjs
output through the same list/table/link code.
"""

import math
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta


class DQLError(ValueError):
    """A query that cannot be parsed or evaluated; shown as a block error."""


@dataclass(frozen=True)
class Link:
    """A library-relative note path, optionally shown with other text."""
    path: str
    display: str | None = None
    embed: bool = False
    subpath: str | None = None

    def __eq__(self, other):
        return isinstance(other, Link) and _link_key(self) == _link_key(other)

    def __hash__(self):
        return hash(_link_key(self))

    @property
    def name(self):
        name = self.path.rsplit('/', 1)[-1]
        return re.sub(r'\.(?:md|markdown)$', '', name, flags=re.IGNORECASE)

    def text(self):
        return self.display if self.display is not None else self.name


def _link_key(link):
    path = link.path
    if path.lower().endswith(('.md', '.markdown')):
        path = path.rsplit('.', 1)[0]
    return path.casefold(), link.subpath


@dataclass(frozen=True)
class Lambda:
    parameters: tuple
    body: object
    scope: object


TYPE_ORDER = {'null': 0, 'boolean': 1, 'number': 2, 'string': 3, 'date': 4, 'duration': 5,
              'link': 6, 'array': 7, 'object': 8, 'function': 9}


def type_name(value):
    if value is None:
        return 'null'
    if isinstance(value, bool):
        return 'boolean'
    if isinstance(value, (int, float)):
        return 'number'
    if isinstance(value, str):
        return 'string'
    if isinstance(value, (date, datetime)):
        return 'date'
    if isinstance(value, timedelta):
        return 'duration'
    if isinstance(value, Link):
        return 'link'
    if isinstance(value, (list, tuple)):
        return 'array'
    if isinstance(value, Lambda) or callable(value):
        return 'function'
    return 'object'


def instant(value):
    if not isinstance(value, datetime):
        value = datetime.combine(value, datetime.min.time())
    if value.tzinfo is not None:
        value = value.astimezone().replace(tzinfo=None)
    return value


def truthy(value):
    if value is None or value is False:
        return False
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value != 0 and not math.isnan(value)
    if isinstance(value, (str, list, tuple, dict)):
        return len(value) > 0
    if isinstance(value, timedelta):
        return value != timedelta(0)
    return True


def sort_key(value):
    """A total order across types, matching the type order Dataview sorts by."""
    kind = type_name(value)
    rank = TYPE_ORDER[kind]
    if kind == 'null':
        return (rank,)
    if kind in ('boolean', 'number'):
        return (rank, -math.inf if isinstance(value, float) and math.isnan(value) else value)
    if kind == 'string':
        return (rank, value.casefold(), value)
    if kind == 'date':
        return (rank, instant(value))
    if kind == 'duration':
        return (rank, value.total_seconds())
    if kind == 'link':
        return (rank, _link_key(value)[0], value.subpath or '')
    if kind == 'array':
        return (rank, tuple(sort_key(item) for item in value))
    if kind == 'object':
        return (rank, tuple((key, sort_key(item)) for key, item in sorted(value.items())) if isinstance(value, dict)
                else display(value))
    return (rank, '')


def compare(left, right):
    a, b = sort_key(left), sort_key(right)
    return (a > b) - (a < b)


def equal(left, right):
    if isinstance(left, (date, datetime)) and isinstance(right, (date, datetime)):
        return instant(left) == instant(right)
    if type_name(left) != type_name(right):
        return False
    if isinstance(left, (list, tuple)):
        return len(left) == len(right) and all(equal(a, b) for a, b in zip(left, right))
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(equal(left[key], right[key]) for key in left)
    return left == right


def frozen(value):
    """A hashable stand-in, so equal values group together."""
    if isinstance(value, (list, tuple)):
        return ('array', tuple(frozen(item) for item in value))
    if isinstance(value, dict):
        return ('object', tuple(sorted((key, frozen(item)) for key, item in value.items())))
    if isinstance(value, (date, datetime)):
        return ('date', instant(value))
    if isinstance(value, float) and value.is_integer():
        return int(value)
    try:
        hash(value)
    except TypeError:
        return ('text', display(value))
    return value


MONTHS = ('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September',
          'October', 'November', 'December')


def format_date(value):
    text = f'{MONTHS[value.month - 1]} {value.day:02d}, {value.year}'
    if isinstance(value, datetime):
        hour = value.hour % 12 or 12
        text = f'{hour}:{value.minute:02d} {"AM" if value.hour < 12 else "PM"} - ' + text
    return text


DURATION_UNITS = (('year', 365 * 86400), ('month', 30 * 86400), ('week', 7 * 86400), ('day', 86400),
                  ('hour', 3600), ('minute', 60), ('second', 1))


def format_duration(value):
    seconds = value.total_seconds()
    if seconds == 0:
        return '0 seconds'
    sign, seconds = ('-' if seconds < 0 else ''), abs(seconds)
    parts = []
    for name, size in DURATION_UNITS:
        if name in ('month', 'year', 'week'):
            continue
        count, seconds = divmod(seconds, size)
        if count:
            parts.append(f'{int(count)} {name}{"" if count == 1 else "s"}')
    if seconds and not parts:
        parts.append(f'{seconds:g} seconds')
    return sign + ', '.join(parts)


def format_number(value):
    if isinstance(value, float):
        if math.isnan(value):
            return 'NaN'
        if math.isinf(value):
            return 'Infinity' if value > 0 else '-Infinity'
        if value.is_integer() and abs(value) < 1e16:
            return str(int(value))
        return repr(value)
    return str(value)


def display(value):
    """The text of a value, as string conversion and concatenation see it."""
    if value is None:
        return 'null'
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, (int, float)):
        return format_number(value)
    if isinstance(value, str):
        return value
    if isinstance(value, (date, datetime)):
        return format_date(value)
    if isinstance(value, timedelta):
        return format_duration(value)
    if isinstance(value, Link):
        target = value.path + ('#' + value.subpath if value.subpath else '')
        return ('!' if value.embed else '') + '[[' + target + ('|' + value.display if value.display else '') + ']]'
    if isinstance(value, (list, tuple)):
        return ', '.join(display(item) for item in value)
    if isinstance(value, dict):
        return ', '.join(f'{key}: {display(item)}' for key, item in value.items())
    if isinstance(value, Lambda):
        return '<function>'
    return str(value)


def to_wire(value, *, depth=0):
    """JSON for the worker. Only links stay structured, so it renders them as links."""
    if depth > 32:
        raise DQLError('Data view values nest too deeply.')
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, (int, float)):
        return value if not isinstance(value, float) or math.isfinite(value) else format_number(value)
    if isinstance(value, Link):
        return {'$link': value.path, 'display': value.text()}
    if isinstance(value, (list, tuple)):
        return [to_wire(item, depth=depth + 1) for item in value]
    if hasattr(value, 'wire_value'):
        return to_wire(value.wire_value(), depth=depth + 1)
    return display(value)


DATE_TEXT = re.compile(r'(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?')


def parse_date(text):
    text = text.strip()
    match = DATE_TEXT.fullmatch(text)
    if not match:
        match = re.fullmatch(r'(\d{4})-(\d{2})', text)
        if match:
            try:
                return date(int(match[1]), int(match[2]), 1)
            except ValueError:
                return None
        return None
    try:
        if match[4] is None:
            return date(int(match[1]), int(match[2]), int(match[3]))
        return datetime.fromisoformat(text.replace('Z', '+00:00').replace(' ', 'T'))
    except ValueError:
        return None


DURATION_WORDS = {
    's': 1, 'sec': 1, 'secs': 1, 'second': 1, 'seconds': 1,
    'm': 60, 'min': 60, 'mins': 60, 'minute': 60, 'minutes': 60,
    'h': 3600, 'hr': 3600, 'hrs': 3600, 'hour': 3600, 'hours': 3600,
    'd': 86400, 'day': 86400, 'days': 86400,
    'w': 7 * 86400, 'wk': 7 * 86400, 'wks': 7 * 86400, 'week': 7 * 86400, 'weeks': 7 * 86400,
    'mo': 30 * 86400, 'month': 30 * 86400, 'months': 30 * 86400,
    'y': 365 * 86400, 'yr': 365 * 86400, 'yrs': 365 * 86400, 'year': 365 * 86400, 'years': 365 * 86400,
}


def parse_duration(text):
    pieces = re.findall(r'([+-]?\d+(?:\.\d+)?)\s*([a-zA-Z]+)', text)
    remainder = re.sub(r'([+-]?\d+(?:\.\d+)?)\s*([a-zA-Z]+)|[\s,]|and', '', text)
    if not pieces or remainder:
        return None
    seconds = 0.0
    for amount, unit in pieces:
        size = DURATION_WORDS.get(unit.lower())
        if size is None:
            return None
        seconds += float(amount) * size
    return timedelta(seconds=seconds)
