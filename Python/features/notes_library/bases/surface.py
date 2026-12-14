"""Static local table surface and the commands shared by its Qt and mobile hosts."""

import json
from pkgutil import get_data

from services.appearance_palette import css_variables
from services.documents.keymap import web_keys
from services.web_assets import editor_chrome_css
from .query import form_text


def surface_html(token, *, mobile=False):
    def asset(name):
        data = get_data(__package__, "assets/" + name)
        if data is None:
            raise ValueError("The packaged Bases editor could not be loaded.")
        return data.decode("utf-8")

    return (
        asset("table.html")
        .replace("/*palette*/", css_variables(mobile=mobile) + editor_chrome_css())
        .replace("/*script*/", web_keys(__package__) + asset("table.js"))
        .replace("HOST_MOBILE", "true" if mobile else "false")
        .replace("BRIDGE_TOKEN", token)
    )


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


def execute(session, action, args, cancelled):
    if action == "inspect":
        row, key, value = session.property(args)
        return "editProperty", dict(
            row=args["row"],
            column=key,
            name=row.record["path"].rsplit("/", 1)[-1],
            value=form_text(value),
            valueType="text" if isinstance(value, str) else "yaml",
        )
    if action == "open":
        return "open", session.library.contained(session.target(args).record["path"])
    if action == "load":
        return "draw", session.model(cancelled)
    return "draw", session.command(action, args, cancelled)
