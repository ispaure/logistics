"""Messages between a structured page's web view and Python.

``script`` builds the call into the page's namespace object; ``request`` checks
and unpacks a command the page sent back.
"""

import json


def script(method, payload=None, *, namespace="Base"):
    data = json.dumps(payload, ensure_ascii=True, allow_nan=False)
    return "window." + namespace + " && " + namespace + "." + method + "(" + data + ")"


def request(payload):
    if not isinstance(payload, str) or len(payload) > 2_000_000:
        raise ValueError("Base command exceeds the editing limit.")
    data = json.loads(payload)
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("action"), str)
        or not isinstance(data.get("args"), dict)
    ):
        raise ValueError("Invalid base command.")
    return data["action"], data["args"]
