"""Round-trip Obsidian Bases YAML and targeted view edits."""

from collections.abc import Mapping
from io import StringIO
import json

from ruamel.yaml import YAML, YAMLError
from ruamel.yaml.events import AliasEvent, CollectionEndEvent, CollectionStartEvent

from .base_expression import ExpressionError, compile_expression

MAX_BASE = 512 * 1024
NEW_BASE = b"views:\n  - type: table\n    name: Table\n    order:\n      - file.name\n"


def codec():
    result = YAML(typ="rt", pure=True)
    result.preserve_quotes = True
    result.indent(mapping=2, sequence=4, offset=2)
    result.width = 4096
    return result


def load_yaml(source):
    if not isinstance(source, str) or len(source.encode("utf-8")) > MAX_BASE:
        raise ValueError("Base YAML exceeds 512 KiB.")
    try:
        depth = 0
        for n, event in enumerate(codec().parse(source)):
            if isinstance(event, CollectionStartEvent):
                depth += 1
            elif isinstance(event, CollectionEndEvent):
                depth -= 1
            if isinstance(event, AliasEvent):
                raise ValueError("YAML aliases require source editing.")
            if n >= 30000 or depth > 40:
                raise ValueError("Base YAML exceeds the structure limit.")
        return codec().load(source)
    except (YAMLError, RecursionError, OverflowError, TypeError, KeyError) as error:
        raise ValueError("Invalid or unsupported Base YAML.") from error


def dump_yaml(data):
    output = StringIO()
    codec().dump(data, output)
    return output.getvalue()


def configuration(source):
    data = load_yaml(source)
    if not isinstance(data, Mapping) or not isinstance(data.get("views"), list):
        raise ValueError("A base needs a YAML mapping with a views list.")
    if not 1 <= len(data["views"]) <= 128 or any(not isinstance(v, Mapping) for v in data["views"]):
        raise ValueError("A base needs 1–128 view mappings.")
    return data


def property_key(name):
    if not isinstance(name, str) or not name or len(name) > 512:
        raise ValueError("Invalid property name.")
    if name.startswith("note."):
        plain = name[5:]
        return name if plain.startswith(("file.", "formula.", "note.")) else plain
    return name


def property_info(data, key):
    properties = data.get("properties") or {}
    if not isinstance(properties, Mapping):
        raise ValueError("Invalid properties configuration.")
    info = properties.get(key, properties.get("note." + key, {}))
    return info if isinstance(info, Mapping) else {}


def filter_tree(value, depth=0):
    if depth > 20:
        raise ExpressionError("Filter nesting exceeds 20 levels.")
    if isinstance(value, str):
        return "test", compile_expression(value)
    if not isinstance(value, Mapping) or len(value) != 1:
        raise ExpressionError("A filter needs an expression or one and, or, or not group.")
    op, parts = next(iter(value.items()))
    if op not in ("and", "or", "not") or not isinstance(parts, list) or len(parts) > 256:
        raise ExpressionError("Unsupported filter group.")
    return op, tuple(filter_tree(part, depth + 1) for part in parts)


def matches(tree, row):
    op, children = tree
    if op == "test":
        return bool(row.evaluate(children))
    if op == "and":
        return all(matches(child, row) for child in children)
    result = any(matches(child, row) for child in children)
    return not result if op == "not" else result


def sort_keys(view):
    result = []
    items = view.get("sort", [])
    if not isinstance(items, list) or len(items) > 32:
        raise ValueError("A view supports up to 32 sort keys.")
    for item in items:
        if not isinstance(item, Mapping) or item.get("direction", "ASC") not in ("ASC", "DESC"):
            raise ValueError("Unsupported sort configuration.")
        result.append((property_key(item.get("property")), item.get("direction", "ASC")))
    return result


def change(source, index, action, args):
    if action == "source":
        configuration(args["source"])
        return args["source"]
    data = configuration(source)
    view = data["views"][index]
    if action == "sort":
        proposed = args["sort"]
        sort_keys({"sort": proposed})
        existing = {property_key(item["property"]): item for item in view.get("sort", [])}
        result = []
        for spec in proposed:
            key = property_key(spec["property"])
            record = existing.get(key, {"property": spec["property"]})
            record["direction"] = spec.get("direction", "ASC")
            result.append(record)
        view["sort"] = result
    elif action == "columns":
        keys = args["columns"]
        if not isinstance(keys, list) or len(keys) > 128 or len(set(map(property_key, keys))) != len(keys):
            raise ValueError("Choose up to 128 distinct columns.")
        view["order"] = keys
    elif action == "filters":
        for key, owner in (("global", data), ("view", view)):
            if key not in args:
                continue
            source_filter = args[key].strip()
            if source_filter:
                filt = load_yaml(source_filter)
                filter_tree(filt)
                owner["filters"] = filt
            else:
                owner.pop("filters", None)
        condition = args.get("condition")
        if condition is not None:
            scope = condition["scope"]
            if scope not in ("global", "view"):
                raise ValueError("Choose a filter scope.")
            owner = data if scope == "global" else view
            key = property_key(condition["property"])
            if key.startswith(("file.", "formula.")):
                namespace, name = key.split(".", 1)
            else:
                namespace, name = "note", key.removeprefix("note.")
            field = namespace + "[" + json.dumps(name, ensure_ascii=False) + "]"
            value = condition.get("value", "")
            op = condition["operator"]
            if condition.get("numeric") and op not in ("empty", "filled"):
                try:
                    value = json.loads(value)
                except ValueError as error:
                    raise ValueError("Enter a number or true/false.") from error
                if not isinstance(value, (int, float, bool)):
                    raise ValueError("Enter a number or true/false.")
            literal = json.dumps(value, ensure_ascii=False, allow_nan=False)
            if op in ("==", "!=", ">", ">=", "<", "<="):
                expression = field + " " + op + " " + literal
            elif op in ("startsWith", "contains"):
                expression = field + "." + op + "(" + literal + ")"
            elif op in ("empty", "filled"):
                expression = ("!" if op == "filled" else "") + field + ".isEmpty()"
            else:
                raise ValueError("Choose a filter condition.")
            compile_expression(expression)
            previous = owner.get("filters")
            if isinstance(previous, Mapping) and set(previous) == {"and"} and isinstance(previous["and"], list):
                previous["and"].append(expression)
            else:
                owner["filters"] = {"and": ([previous] if previous is not None else []) + [expression]}
    elif action in ("new_view", "rename_view"):
        name = args["name"].strip()
        if not 0 < len(name) <= 256 or any(
            v.get("name") == name and (action == "new_view" or v is not view) for v in data["views"]
        ):
            raise ValueError("Choose a unique, nonempty view name.")
        if action == "new_view":
            data["views"].append({"type": "table", "name": name, "order": ["file.name"]})
        else:
            view["name"] = name
    else:
        raise ValueError("Unknown base configuration command.")
    result = dump_yaml(data)
    configuration(result)
    return result
