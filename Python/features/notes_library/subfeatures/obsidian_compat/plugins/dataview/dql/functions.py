"""The DQL function table. Each function takes the evaluation and its evaluated arguments."""

import math
import re
from datetime import date, datetime, timedelta

from ..values import (DQLError, Link, display, equal, parse_date, parse_duration, sort_key, truthy,
                      type_name)

MAX_REGEX = 512
MAX_REGEX_TEXT = 64 * 1024


def _text(value, name):
    if value is None:
        return None
    if isinstance(value, Link):
        return value.path
    if not isinstance(value, str):
        raise DQLError(f'{name}() expects text, not {type_name(value)}.')
    return value


def _regex(pattern, name):
    pattern = _text(pattern, name)
    if pattern is None:
        return None
    if len(pattern) > MAX_REGEX:
        raise DQLError(f'{name}() patterns are limited to {MAX_REGEX} characters.')
    # JavaScript spellings that Python's engine reads differently.
    pattern = re.sub(r'\(\?<([A-Za-z_]\w*)>', r'(?P<\1>', pattern)
    try:
        return re.compile(pattern)
    except re.error as error:
        raise DQLError(f'{name}(): invalid regular expression: {error}') from error


def _bounded(value, name):
    if value is not None and len(value) > MAX_REGEX_TEXT:
        raise DQLError(f'{name}() text is limited to 64 KiB.')
    return value


def _replacement(template):
    """JavaScript replacement text ($1, $&, $$) as a match function."""
    def replace(match):
        def token(part):
            text = part[0]
            if text == '$$':
                return '$'
            if text == '$&':
                return match[0]
            if text.startswith('$<'):
                return match.group(text[2:-1]) or ''
            index = int(text[1:])
            if index <= (match.re.groups or 0):
                return match[index] or ''
            return text
        return re.sub(r'\$\$|\$&|\$<\w+>|\$\d{1,2}', token, template)
    return replace


def _list(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def _numbers(arguments):
    values = arguments[0] if len(arguments) == 1 and isinstance(arguments[0], (list, tuple)) else arguments
    return [value for value in values if value is not None]


def contains(evaluation, container, value, *, insensitive=False, exact=False):
    if container is None:
        return False
    if isinstance(container, dict):
        return value in container if isinstance(value, str) else False
    if isinstance(container, (list, tuple)):
        if exact:
            return any(equal(item, value) for item in container)
        return any(contains(evaluation, item, value, insensitive=insensitive) for item in container)
    if isinstance(container, Link):
        container = container.path
    if isinstance(container, str):
        if not isinstance(value, str):
            value = value.path if isinstance(value, Link) else display(value)
        if insensitive:
            return value.casefold() in container.casefold()
        return value in container
    return equal(container, value)


def to_number(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        match = re.search(r'-?\d+(?:\.\d+)?', value)
        if not match:
            return None
        return float(match[0]) if '.' in match[0] else int(match[0])
    return None


def make_date(evaluation, value, *_):
    if value is None:
        return None
    if isinstance(value, (date, datetime)):
        return value
    if isinstance(value, Link):
        page = evaluation.pages.page(value)
        return page.file.get('day') if page is not None else None
    if not isinstance(value, str):
        return None
    word = value.strip().lower()
    now = evaluation.now
    today = now.date()
    if word == 'now':
        return now
    if word == 'today':
        return today
    if word == 'tomorrow':
        return today + timedelta(days=1)
    if word == 'yesterday':
        return today - timedelta(days=1)
    if word == 'sow':
        return today - timedelta(days=today.weekday())
    if word == 'eow':
        return today + timedelta(days=6 - today.weekday())
    if word == 'som':
        return today.replace(day=1)
    if word == 'eom':
        following = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
        return following - timedelta(days=1)
    if word == 'soy':
        return today.replace(month=1, day=1)
    if word == 'eoy':
        return today.replace(month=12, day=31)
    if value.strip().startswith('[['):
        return make_date(evaluation, evaluation.pages.link(value))
    return parse_date(value)


def make_duration(evaluation, value):
    if value is None:
        return None
    if isinstance(value, timedelta):
        return value
    if isinstance(value, str):
        return parse_duration(value)
    return None


def make_link(evaluation, target, display_text=None, *_):
    if target is None:
        return None
    if isinstance(target, (list, tuple)):
        return [make_link(evaluation, item, display_text) for item in target]
    if isinstance(target, Link):
        return Link(target.path, display_text if display_text is not None else target.display,
                    target.embed, target.subpath)
    return evaluation.pages.link(_text(target, 'link'), None if display_text is None else display(display_text))


def round_number(evaluation, value, digits=0):
    if value is None:
        return None
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise DQLError('round() expects a number.')
    digits = int(digits or 0)
    factor = 10 ** digits
    result = math.floor(value * factor + 0.5) / factor
    return int(result) if digits <= 0 else result


def minimum(evaluation, *arguments):
    values = _numbers(arguments)
    return min(values, key=sort_key) if values else None


def maximum(evaluation, *arguments):
    values = _numbers(arguments)
    return max(values, key=sort_key) if values else None


def total(evaluation, values=None, *_):
    values = [value for value in _list(values) if value is not None]
    if not values:
        return None
    result = values[0]
    for value in values[1:]:
        result = evaluation.binary('+', result, value)
    return result


def average(evaluation, values=None, *_):
    values = [value for value in _list(values) if value is not None]
    if not values:
        return None
    return evaluation.binary('/', total(evaluation, values), len(values))


def split(evaluation, text, delimiter, limit=None):
    text = _bounded(_text(text, 'split'), 'split')
    if text is None:
        return None
    expression = _regex(delimiter, 'split')
    parts = expression.split(text)
    if expression.groups:
        parts = [part for part in parts if part is not None]
    return parts[:int(limit)] if limit is not None else parts


def regexreplace(evaluation, text, pattern, replacement):
    if isinstance(text, (list, tuple)):
        return [regexreplace(evaluation, item, pattern, replacement) for item in text]
    text = _bounded(_text(text, 'regexreplace'), 'regexreplace')
    if text is None:
        return None
    return _regex(pattern, 'regexreplace').sub(_replacement(_text(replacement, 'regexreplace') or ''), text)


def regexmatch(evaluation, pattern, text):
    text = _bounded(_text(text, 'regexmatch'), 'regexmatch')
    return text is not None and _regex(pattern, 'regexmatch').fullmatch(text) is not None


def regextest(evaluation, pattern, text):
    text = _bounded(_text(text, 'regextest'), 'regextest')
    return text is not None and _regex(pattern, 'regextest').search(text) is not None


def replace(evaluation, text, pattern, replacement):
    if isinstance(text, (list, tuple)):
        return [replace(evaluation, item, pattern, replacement) for item in text]
    text = _text(text, 'replace')
    return None if text is None else text.replace(_text(pattern, 'replace') or '', _text(replacement, 'replace') or '')


def join(evaluation, values, separator=', '):
    if values is None:
        return None
    return display(separator).join(display(value) for value in _list(values))


def length(evaluation, value):
    if value is None:
        return 0
    if isinstance(value, (str, list, tuple, dict)):
        return len(value)
    return 0


def default(evaluation, value, fallback):
    if isinstance(value, (list, tuple)):
        return [fallback if item is None else item for item in value]
    return fallback if value is None else value


def choice(evaluation, condition, left, right):
    return left if truthy(condition) else right


def as_string(evaluation, value):
    return display(value)


def lower(evaluation, value):
    if isinstance(value, (list, tuple)):
        return [lower(evaluation, item) for item in value]
    value = _text(value, 'lower')
    return None if value is None else value.lower()


def upper(evaluation, value):
    if isinstance(value, (list, tuple)):
        return [upper(evaluation, item) for item in value]
    value = _text(value, 'upper')
    return None if value is None else value.upper()


def starts(evaluation, text, prefix):
    text = _text(text, 'startswith')
    return text is not None and text.startswith(_text(prefix, 'startswith') or '')


def ends(evaluation, text, suffix):
    text = _text(text, 'endswith')
    return text is not None and text.endswith(_text(suffix, 'endswith') or '')


def substring(evaluation, text, start, end=None):
    text = _text(text, 'substring')
    return None if text is None else text[int(start):None if end is None else int(end)]


def truncate(evaluation, text, size, suffix='...'):
    text = _text(text, 'truncate')
    if text is None:
        return None
    size = int(size)
    return text if len(text) <= size else text[:max(size - len(suffix), 0)] + suffix


def pad(side):
    def function(evaluation, text, size, padding=' '):
        text = display(text)
        fill = (display(padding) or ' ')[0]
        return text.rjust(int(size), fill) if side == 'left' else text.ljust(int(size), fill)
    return function


def filter_list(evaluation, values, predicate):
    return [value for value in _list(values) if truthy(evaluation.call(predicate, [value]))]


def map_list(evaluation, values, function):
    return [evaluation.call(function, [value]) for value in _list(values)]


def reduce_list(evaluation, values, function):
    values = _list(values)
    if not values:
        return None
    result = values[0]
    for value in values[1:]:
        result = evaluation.call(function, [result, value])
    return result


def sort_list(evaluation, values, function=None):
    values = _list(values)
    if function is None:
        return sorted(values, key=sort_key)
    return sorted(values, key=lambda value: sort_key(evaluation.call(function, [value])))


def flat(evaluation, values, depth=1):
    result = []
    for value in _list(values):
        if isinstance(value, (list, tuple)) and depth > 0:
            result.extend(flat(evaluation, value, depth - 1))
        else:
            result.append(value)
    return result


def unique(evaluation, values):
    result = []
    for value in _list(values):
        if not any(equal(value, seen) for seen in result):
            result.append(value)
    return result


def every(evaluation, values, predicate=None):
    values = _list(values)
    return all(truthy(evaluation.call(predicate, [value]) if predicate else value) for value in values)


def some(evaluation, values, predicate=None):
    values = _list(values)
    return any(truthy(evaluation.call(predicate, [value]) if predicate else value) for value in values)


def none(evaluation, values, predicate=None):
    return not some(evaluation, values, predicate)


def dateformat(evaluation, value, pattern):
    """Common Luxon tokens: yyyy, yy, MMMM, MMM, MM, M, dd, d, HH, H, hh, h, mm, ss, a, EEEE, EEE."""
    if not isinstance(value, (date, datetime)):
        return None
    moment = value if isinstance(value, datetime) else datetime.combine(value, datetime.min.time())
    names = {
        'yyyy': f'{moment.year:04d}', 'yy': f'{moment.year % 100:02d}',
        'MMMM': moment.strftime('%B'), 'MMM': moment.strftime('%b'), 'MM': f'{moment.month:02d}', 'M': str(moment.month),
        'dd': f'{moment.day:02d}', 'd': str(moment.day), 'EEEE': moment.strftime('%A'), 'EEE': moment.strftime('%a'),
        'HH': f'{moment.hour:02d}', 'H': str(moment.hour), 'hh': f'{moment.hour % 12 or 12:02d}',
        'h': str(moment.hour % 12 or 12), 'mm': f'{moment.minute:02d}', 'ss': f'{moment.second:02d}',
        'a': 'AM' if moment.hour < 12 else 'PM',
    }
    pattern = _text(pattern, 'dateformat') or ''
    return re.sub(r"'[^']*'|yyyy|yy|MMMM|MMM|MM|M|dd|d|EEEE|EEE|HH|H|hh|h|mm|ss|a",
                  lambda match: match[0][1:-1] if match[0].startswith("'") else names[match[0]], pattern)


def striptime(evaluation, value):
    return value.date() if isinstance(value, datetime) else value


def object_value(evaluation, *arguments):
    if len(arguments) % 2:
        raise DQLError('object() takes key/value pairs.')
    return {display(arguments[index]): arguments[index + 1] for index in range(0, len(arguments), 2)}


def nonnull(evaluation, *arguments):
    return [value for value in arguments if value is not None]


def firstvalue(evaluation, values):
    return next((value for value in _list(values) if value is not None), None)


def reverse(evaluation, value):
    if isinstance(value, str):
        return value[::-1]
    return list(reversed(_list(value)))


def elink(evaluation, url, text=None):
    return display(text if text is not None else url)


FUNCTIONS = {
    'startswith': starts,
    'endswith': ends,
    'contains': lambda evaluation, container, value: contains(evaluation, container, value),
    'icontains': lambda evaluation, container, value: contains(evaluation, container, value, insensitive=True),
    'econtains': lambda evaluation, container, value: contains(evaluation, container, value, exact=True),
    'containsword': lambda evaluation, text, word: bool(
        text is not None and re.search(r'(?<!\w)' + re.escape(display(word)) + r'(?!\w)', display(text), re.IGNORECASE)),
    'regexreplace': regexreplace,
    'regexmatch': regexmatch,
    'regextest': regextest,
    'lower': lower,
    'upper': upper,
    'replace': replace,
    'split': split,
    'join': join,
    'length': length,
    'default': default,
    'ldefault': lambda evaluation, value, fallback: fallback if value is None else value,
    'choice': choice,
    'round': round_number,
    'floor': lambda evaluation, value: None if value is None else math.floor(value),
    'ceil': lambda evaluation, value: None if value is None else math.ceil(value),
    'trunc': lambda evaluation, value: None if value is None else math.trunc(value),
    'min': minimum,
    'max': maximum,
    'sum': total,
    'product': lambda evaluation, values=None: math.prod(value for value in _list(values) if value is not None)
    if _list(values) else None,
    'average': average,
    'date': make_date,
    'dur': make_duration,
    'link': make_link,
    'embed': lambda evaluation, value, embed=True: Link(value.path, value.display, bool(embed), value.subpath)
    if isinstance(value, Link) else None,
    'elink': elink,
    'number': lambda evaluation, value: to_number(value),
    'string': as_string,
    'list': lambda evaluation, *values: list(values),
    'array': lambda evaluation, *values: list(values),
    'object': object_value,
    'filter': filter_list,
    'map': map_list,
    'reduce': reduce_list,
    'sort': sort_list,
    'reverse': reverse,
    'flat': flat,
    'unique': unique,
    'all': every,
    'any': some,
    'none': none,
    'nonnull': nonnull,
    'firstvalue': firstvalue,
    'typeof': lambda evaluation, value: type_name(value),
    'substring': substring,
    'truncate': truncate,
    'padleft': pad('left'),
    'padright': pad('right'),
    'dateformat': dateformat,
    'striptime': striptime,
    'meta': lambda evaluation, value: {'path': value.path, 'display': value.display, 'embed': value.embed,
                                       'subpath': value.subpath, 'type': 'file'} if isinstance(value, Link) else None,
}


def call_function(evaluation, name, arguments):
    function = FUNCTIONS.get(name)
    if function is None:
        raise DQLError(f'Unknown function "{name}".')
    try:
        return function(evaluation, *arguments)
    except TypeError as error:
        if 'positional argument' in str(error):
            raise DQLError(f'Wrong number of arguments for {name}().') from error
        raise DQLError(f'{name}() cannot use these values.') from error
    except (OverflowError, ValueError) as error:
        if isinstance(error, DQLError):
            raise
        raise DQLError(f'{name}() cannot use these values.') from error

