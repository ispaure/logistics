"""What the Text Editor feature declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui.features import BrowserExtension, FileActivation, SelectionAction
from commonUtils.filesystem.files import File
from commonUtils.persistence.text import is_text_path
from feature_registry.contributions import Feature, SettingsContribution, DocumentLauncherContribution
from pathlib import Path


def create_controller(host):
    from features.text_editor.documents.desktop.service import BrowserController

    return BrowserController(host)


def open_text(context):
    return [context.controller.open(path) for path in context.paths]


def force_text(context):
    return [context.controller.open(path, force=True) for path in context.paths]


def text_selection(context):
    return all(is_text_path(item.path) for item in context.selection)


def activate_text(context):
    from commonUtils.formats.markdown.file import MarkdownFile
    from commonUtils.formats.txtType import TXTFile

    item = context.item
    return (
        not isinstance(item, MarkdownFile)
        and (type(item) is File or isinstance(item, TXTFile))
        and is_text_path(context.path)
    )


def declare():
    return Feature(
        id="text_editor",
        label="Text Editor",
        document_launchers=[DocumentLauncherContribution("text", "Text Editor", launch, "text", 10, new_document, "Edit plain text and code files.")],
        browser=BrowserExtension(
            actions=(
                SelectionAction(
                    "open",
                    "Open in Text Editor",
                    File,
                    open_text,
                    is_available=text_selection,
                    category="open",
                    order=5,
                ),
                SelectionAction(
                    "force", "Open as Plain Text", File, force_text,
                    is_available=lambda context: not text_selection(context),
                    category="open", order=90
                ),
            ),
            activation=(FileActivation(File, open_text, is_available=activate_text),),
            create_controller=create_controller,
        ),
        settings=[
            SettingsContribution(
                "Editor defaults",
                "text_editor",
                config_files=(Path(__file__).with_name("config") / "config.ini",),
                search_terms=("word wrap", "indentation", "line numbers", "syntax highlighting"),
            )
        ],
    )


def _service(parent):
    from features.text_editor.documents.desktop.service import EditorService
    parent = getattr(parent, 'document_service_owner', parent)
    service = getattr(parent, '_text_editor_service', None)
    if service is None:
        service = parent._text_editor_service = EditorService(parent)
    return service


def launch(parent):
    from ui_toolkit.qt.documents.opening.editors import choose_editor_resource, open_text_choice
    choice = choose_editor_resource(parent, 'open')
    if choice:
        return open_text_choice(choice, parent, lambda path: _service(parent).open(path))


def new_document(parent):
    from features.text_editor.desktop.window import EditorWindow
    from commonUtils.ui.document_host import show_document
    window = EditorWindow(service=_service(parent))
    show_document(window)
    return window
