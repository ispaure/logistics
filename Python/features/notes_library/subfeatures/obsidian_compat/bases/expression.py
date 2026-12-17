"""A small, bounded interpreter for the expressions shared by Bases filters and formulas."""

from dataclasses import dataclass
from datetime import date, datetime
import json
import math
import re


class ExpressionError(ValueError):
    pass


TOKEN = re.compile(
    r"""\s*(?:(\d+(?:\.\d+)?)|("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|([^\W\d]\w*)|(\|\||&&|==|!=|<=|>=|[().,\[\]+*/%!<>-]))""",
    re.UNICODE,
)
PRECEDENCE = {
    "||": 1,
    "&&": 2,
    "==": 3,
    "!=": 3,
    "<": 4,
    "<=": 4,
    ">": 4,
    ">=": 4,
    "+": 5,
    "-": 5,
    "*": 6,
    "/": 6,
    "%": 6,
}
GLOBALS = {"if", "list", "link", "number", "min", "max", "date", "today", "now"}
METHODS = {
    "contains",
    "containsAll",
    "containsAny",
    "startsWith",
    "endsWith",
    "isEmpty",
    "isTruthy",
    "toString",
    "lower",
    "upper",
    "trim",
    "join",
    "round",
    "toFixed",
    "hasProperty",
    "hasTag",
    "hasLink",
    "inFolder",
}


class Parser:
    def __init__(self, source):
        if not isinstance(source, str) or not 0 < len(source) <= 4096:
            raise ExpressionError("Use an expression of 1–4096 characters.")
        self.tokens = []
        pos = 0
        source = source.strip()
        while pos < len(source):
            token = TOKEN.match(source, pos)
            if token is None or len(self.tokens) >= 256:
                raise ExpressionError("Unrecognized expression or too many tokens.")
            self.tokens.append(next(v for v in token.groups() if v is not None))
            pos = token.end()
        self.tokens.append("")
        self.pos = 0

    def peek(self):
        return self.tokens[self.pos]

    def take(self, expected=None):
        value = self.peek()
        if not value or (expected is not None and value != expected):
            raise ExpressionError("Incomplete expression or unexpected token.")
        self.pos += 1
        return value

    def expression(self, priority=0, depth=0):
        if depth > 32:
            raise ExpressionError("Expression nesting exceeds 32 levels.")
        token = self.take()
        if token in ("!", "-", "+"):
            node = ("unary", token, self.expression(7, depth + 1))
        elif token == "(":
            node = self.expression(0, depth + 1)
            self.take(")")
        elif token[0] in "\"'":
            try:
                encoded = (
                    token
                    if token[0] == '"'
                    else '"' + token[1:-1].replace("\\'", "'").replace('"', '\\"') + '"'
                )
                node = ("literal", json.loads(encoded))
            except ValueError as error:
                raise ExpressionError("Invalid quoted string.") from error
        elif token[0].isdigit():
            node = ("literal", float(token) if "." in token else int(token))
        elif token in ("true", "false", "null"):
            node = ("literal", {"true": True, "false": False, "null": None}[token])
        elif token.isidentifier():
            node = ("name", token)
        else:
            raise ExpressionError("Expected a property, function or value.")
        while self.peek() in (".", "[", "("):
            op = self.take()
            if op == ".":
                prop = self.take()
                if not prop.isidentifier():
                    raise ExpressionError("Expected a property name.")
                node = ("field", node, ("literal", prop))
            elif op == "[":
                prop = self.expression(0, depth + 1)
                self.take("]")
                node = ("field", node, prop)
            else:
                args = []
                if self.peek() != ")":
                    while True:
                        args.append(self.expression(0, depth + 1))
                        if self.peek() != ",":
                            break
                        self.take(",")
                self.take(")")
                if node[0] == "name" and node[1] in GLOBALS:
                    node = ("call", node[1], None, tuple(args))
                elif node[0] == "field" and node[2][0] == "literal" and node[2][1] in METHODS:
                    node = ("call", node[2][1], node[1], tuple(args))
                else:
                    raise ExpressionError("This function is unsupported in Logistics.")
        while PRECEDENCE.get(self.peek(), -1) >= priority:
            op = self.take()
            node = ("binary", op, node, self.expression(PRECEDENCE[op] + 1, depth + 1))
        return node


def compile_expression(source):
    # Compilation is retained by the open base only. Expressions may contain private names.
    parser = Parser(source)
    node = parser.expression()
    if parser.peek():
        raise ExpressionError("Unexpected text at the end of the expression.")
    return node


def rewrite_references(text, path, references):
    """Update literal file and folder references in Base formulas and filters."""
    from features.notes_library.links.relocation import replace_spans, rewrite_yaml

    def expression(value):
        try:
            compile_expression(value)
        except ExpressionError:
            return value
        tokens = list(TOKEN.finditer(value))
        replacements = []
        for index, token in enumerate(tokens):
            if token[2] is None:
                continue
            literal = compile_expression(token[2])[1]
            target = link_path(literal)
            if target is not None:
                updated = literal.replace('[[' + target, '[[' + references.vault_link(target, path), 1)
            else:
                previous = [match[0].strip() for match in tokens[max(0, index - 2):index]]
                next_token = tokens[index + 1][0].strip() if index + 1 < len(tokens) else ''
                if previous == ['inFolder', '('] and next_token == ')':
                    folder = literal.strip('/')
                    moved = references.literal_path(folder, folder=True)
                    updated = literal if moved == folder else moved
                elif previous in (['link', '('], ['hasLink', '(']) and next_token in {')', ','}:
                    updated = references.vault_link(literal, path)
                else:
                    continue
            if updated != literal:
                replacements.append((*token.span(2), json.dumps(updated, ensure_ascii=False)))
        return replace_spans(value, replacements)

    return rewrite_yaml(text, expression)


@dataclass(frozen=True)
class Link:
    path: str


def link_path(value):
    if isinstance(value, Link):
        return value.path
    if isinstance(value, str) and value.startswith("[[") and value.endswith("]]"):
        return value[2:-2].partition("|")[0]
    return None


def instant(value):
    if not isinstance(value, datetime):
        value = datetime.combine(value, datetime.min.time())
    try:
        return value.timestamp()
    except (ValueError, OSError, OverflowError) as error:
        raise ExpressionError("Date exceeds the supported time range.") from error


def equal(a, b):
    left, right = link_path(a), link_path(b)
    if left is not None or right is not None:
        return left is not None and right is not None and left.removesuffix(".md") == right.removesuffix(".md")
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    if isinstance(a, date) and isinstance(b, date):
        return instant(a) == instant(b)
    return a == b


def display(value):
    if value is None:
        return ""
    if isinstance(value, Link):
        return value.path
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return ", ".join(display(v)[:4096] for v in value[:128])[:8192]
    if isinstance(value, (str, int, float)):
        return str(value)[:8192]
    return ""


def numeric(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ExpressionError("This expression requires a number.")
    if abs(value) > 1e100 or not math.isfinite(value):
        raise ExpressionError("Number exceeds the expression limit.")
    return value


def arity(args, minimum, maximum=None):
    if not minimum <= len(args) <= (minimum if maximum is None else maximum):
        raise ExpressionError("Incorrect number of function arguments.")


class Evaluation:
    def __init__(self, note, file, context, formulas, now, budget):
        self.note, self.file, self.context = note, file, context
        self.formulas, self.now, self.budget = formulas, now, budget
        self.values, self.pending = {}, set()

    def spend(self, units):
        self.budget[0] -= units
        if self.budget[0] < 0:
            raise ExpressionError("Base expression work limit exceeded.")

    def evaluate(self, node, depth=0):
        self.spend(1)
        if depth > 80:
            raise ExpressionError("Base expression work limit exceeded.")
        child = lambda part: self.evaluate(part, depth + 1)
        kind = node[0]
        if kind == "literal":
            return node[1]
        if kind == "name":
            scopes = {"file": self.file, "note": self.note, "this": self.context, "formula": self}
            return scopes[node[1]] if node[1] in scopes else self.note.get(node[1])
        if kind == "field":
            obj, key = child(node[1]), child(node[2])
            if obj is self:
                return self.formula(key)
            if isinstance(obj, dict) and isinstance(key, str):
                if (obj is self.file or obj is self.context.get("file")) and key not in obj:
                    raise ExpressionError("Unsupported file property: " + key)
                return obj.get(key)
            if isinstance(obj, (list, tuple, str)):
                if key == "length":
                    return len(obj)
                if type(key) is int and 0 <= key < len(obj):
                    return obj[key]
            return None
        if kind == "unary":
            value = child(node[2])
            if node[1] == "!":
                return not value
            return numeric(value) * (-1 if node[1] == "-" else 1)
        if kind == "binary":
            op, a = node[1], child(node[2])
            if op == "&&":
                return bool(a) and bool(child(node[3]))
            if op == "||":
                return bool(a) or bool(child(node[3]))
            b = child(node[3])
            if op in ("==", "!="):
                return equal(a, b) == (op == "==")
            if op in ("<", "<=", ">", ">="):
                if a is None or b is None:
                    return False
                if isinstance(a, date) and isinstance(b, date):
                    a, b = instant(a), instant(b)
                try:
                    return {"<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op]
                except TypeError:
                    return False
            if isinstance(a, date) or isinstance(b, date):
                raise ExpressionError("Date and duration arithmetic is unsupported in Logistics.")
            if op == "+" and (isinstance(a, str) or isinstance(b, str)):
                if any(isinstance(v, str) and len(v) > 8192 for v in (a, b)):
                    raise ExpressionError("Calculated text exceeds 8192 characters.")
                result = display(a) + display(b)
                if len(result) > 8192:
                    raise ExpressionError("Calculated text exceeds 8192 characters.")
                return result
            a, b = numeric(a), numeric(b)
            if op in ("/", "%") and b == 0:
                return None
            return numeric(
                {
                    "+": lambda: a + b,
                    "-": lambda: a - b,
                    "*": lambda: a * b,
                    "/": lambda: a / b,
                    "%": lambda: a % b,
                }[op]()
            )
        _, name, receiver, arguments = node
        if name == "if":
            arity(arguments, 2, 3)
            if child(arguments[0]):
                return child(arguments[1])
            return child(arguments[2]) if len(arguments) == 3 else None
        args = [child(arg) for arg in arguments]
        if receiver is None:
            return self.global_call(name, args)
        return self.method(name, child(receiver), args)

    def formula(self, key):
        if not isinstance(key, str):
            raise ExpressionError("A formula name must be text.")
        if key in self.values:
            return self.values[key]
        if key not in self.formulas:
            raise ExpressionError("Unknown formula: " + str(key))
        if key in self.pending or len(self.pending) >= 16:
            raise ExpressionError("Circular or deeply nested formula.")
        self.pending.add(key)
        try:
            expression = self.formulas[key]
            if isinstance(expression, ExpressionError):
                raise expression
            self.values[key] = self.evaluate(expression)
            return self.values[key]
        finally:
            self.pending.remove(key)

    def global_call(self, name, args):
        if name in ("now", "today"):
            arity(args, 0)
            return self.now if name == "now" else self.now.date()
        if name in ("min", "max"):
            arity(args, 1, 32)
            return (min if name == "min" else max)(numeric(a) for a in args)
        arity(args, 1, 2 if name == "link" else 1)
        value = args[0]
        if name == "link":
            return Link(link_path(value) or display(value))
        if name == "list":
            return value if isinstance(value, (list, tuple)) else [value]
        if name == "date":
            if isinstance(value, date):
                return value
            try:
                return date.fromisoformat(value) if len(value) == 10 else datetime.fromisoformat(value)
            except (ValueError, TypeError):
                return None
        if name == "number":
            try:
                return numeric(float(value))
            except (TypeError, ValueError):
                return None

    def method(self, name, value, args):
        if name in ("inFolder", "hasProperty", "hasTag", "hasLink"):
            arity(args, 1, 32 if name == "hasTag" else 1)
            if value is not self.file and value is not self.context.get("file"):
                raise ExpressionError("This function requires a file.")
            arg = args[0]
            if name == "hasProperty":
                return isinstance(arg, str) and arg in value["properties"]
            if name == "inFolder":
                folder, prefix = value["folder"], display(arg).strip("/")
                return not prefix or folder == prefix or folder.startswith(prefix + "/")
            if name == "hasLink":
                self.spend(len(value["links"]))
                path = arg.get("path") if isinstance(arg, dict) else link_path(arg) or display(arg)
                if not isinstance(path, str):
                    raise ExpressionError("A file link requires a path.")
                return any(equal(item, Link(path)) for item in value["links"])
            self.spend(len(value["tags"]) * len(args))
            return any(
                tag == display(a).lstrip("#") or tag.startswith(display(a).lstrip("#") + "/")
                for tag in value["tags"]
                for a in args
            )
        if name in ("contains", "containsAny", "containsAll"):
            arity(args, 1, 1 if name == "contains" else 32)

            def contains(item):
                if isinstance(value, str):
                    self.spend(1 + len(value) // 256)
                    return isinstance(item, str) and item in value
                if isinstance(value, (tuple, list)):
                    self.spend(len(value))
                return isinstance(value, (tuple, list)) and any(equal(x, item) for x in value)

            return (all if name == "containsAll" else any)(contains(arg) for arg in args)
        if name in ("startsWith", "endsWith"):
            arity(args, 1)
            return (
                isinstance(value, str)
                and isinstance(args[0], str)
                and (value.startswith(args[0]) if name == "startsWith" else value.endswith(args[0]))
            )
        if name in ("round", "toFixed"):
            arity(args, 0, 1)
            digits = args[0] if args else 0
            if type(digits) is not int or not 0 <= digits <= 16:
                raise ExpressionError("Choose 0–16 decimal places.")
            number = numeric(value)
            return round(number, digits) if name == "round" else format(number, f".{digits}f")
        if name == "join":
            arity(args, 1)
            if not isinstance(value, (tuple, list)) or not isinstance(args[0], str):
                return None
            self.spend(len(value))
            length = sum(len(display(item)) for item in value) + len(args[0]) * max(0, len(value) - 1)
            if length > 8192:
                raise ExpressionError("Calculated text exceeds 8192 characters.")
            return args[0].join(display(item) for item in value)
        arity(args, 0)
        if name == "isEmpty":
            return value is None or isinstance(value, (str, list, tuple, dict)) and not value
        if name == "isTruthy":
            return bool(value)
        if name == "toString":
            return display(value)
        if not isinstance(value, str):
            return None
        if len(value) > 8192:
            raise ExpressionError("Calculated text exceeds 8192 characters.")
        return {"trim": str.strip, "lower": str.lower, "upper": str.upper}[name](value)
