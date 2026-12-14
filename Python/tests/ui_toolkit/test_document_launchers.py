"""Explicit New/Open launch choices must not open an editor on cancellation."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace
from features.text_editor import declaration


class TextLauncherTests(unittest.TestCase):
    def test_open_passes_selected_path_and_cancel_creates_no_service(self):
        parent = Mock()
        service = Mock()
        from pathlib import Path
        choice = Mock(path='notes.txt', provider=SimpleNamespace(root=Path('/work'), private=False))
        with patch('ui_toolkit.qt.documents.opening.editors.choose_editor_resource', return_value=choice), patch.object(declaration, '_service', return_value=service):
            self.assertIs(declaration.launch(parent), service.open.return_value)
            service.open.assert_called_once_with(Path('/work/notes.txt'))
            choice.close.assert_called_once_with()
        with patch('ui_toolkit.qt.documents.opening.editors.choose_editor_resource', return_value=None), patch.object(declaration, '_service') as create:
            self.assertIsNone(declaration.launch(parent))
            create.assert_not_called()

    def test_new_constructs_a_blank_window_without_restoring_session(self):
        service = Mock()
        with patch.object(declaration, '_service', return_value=service), patch('features.text_editor.desktop.window.EditorWindow') as editor, patch('commonUtils.ui.document_host.show_document') as show:
            self.assertIs(declaration.new_document(Mock()), editor.return_value)
            editor.assert_called_once_with(service=service)
            show.assert_called_once_with(editor.return_value)
            service.open.assert_not_called()
