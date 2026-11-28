"""Prompt copy and action IDs for document and library workflows."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "marcandre.voyer@gmail.com"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.mobile_prompts import Action, ChoicePrompt, Role


class DocumentDialog(ChoicePrompt):
    def __init__(self, title, message, *, delete=False, discard_label='Quit without saving'):
        actions = [Action('delete', 'Delete', Role.DESTRUCTIVE)] if delete else [
            Action('save', 'Save'), Action('discard', discard_label, Role.DESTRUCTIVE)]
        super().__init__(title, message, [*actions, Action('cancel', 'Cancel', Role.CANCEL)],
                         preferred='cancel')


class LibraryOpenDialog(ChoicePrompt):
    """Two explicit, non-destructive choices for a marked Notes Library folder."""

    def __init__(self):
        super().__init__('Open Notes Library folder',
            'Open this folder as a Notes Library to browse and edit Markdown notes by filename, or browse its files.',
            [Action('notes', 'Open as Notes Library'), Action('files', 'Browse Files')])


class DocumentTypeDialog(ChoicePrompt):
    """Choose format before entering the retained naming/location flow."""

    def __init__(self, *, choices=None):
        options = choices or (('▧  Remarkable Document', 'rmdoc'), ('Ⓜ  Markdown', 'md'))
        super().__init__('New Document', 'Choose a document type.',
            [*(Action(value, title) for title, value in options), Action('cancel', 'Cancel', Role.CANCEL)],
            list_items=True, preferred='cancel')


class SearchNoteOpenDialog(DocumentTypeDialog):
    def __init__(self):
        super().__init__(choices=(
            ('Open in Notes Library', 'notes'), ('Open in Regular Viewer', 'viewer'),
            ('Always Open in Notes Library', 'remember-notes'),
            ('Always Open in Regular Viewer', 'remember-viewer'),
        ))
        self.title = 'Open note from search'
        self.message = 'You can change the default in Settings → Markdown.'
