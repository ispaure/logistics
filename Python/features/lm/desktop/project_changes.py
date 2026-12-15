"""LM page code-mode projects: project picker and review, undo and editing of saved file changes."""

from copy import deepcopy
from pathlib import Path

from commonUtils.ui import pyside as qt


class ProjectChangesMixin:
    """Code-mode project behaviour for ``LMPage``."""

    def load_projects(self):
        key = (self.data.get('project_id', '') if self.loading and self.data
               else self.project_picker.currentData())
        try:
            self.projects = self.context_projects()
        except (ValueError, OSError) as error:
            self.status.setText(str(error))
            self.projects = {}
        self.project_picker.blockSignals(True)
        self.project_picker.clear()
        self.project_picker.addItem('Select IDE project…', '')
        for project in sorted(self.projects.values(), key=lambda p: p.name.casefold()):
            self.project_picker.addItem(project.name, project.id)
            self.project_picker.setItemData(self.project_picker.count() - 1, str(project.root), qt.Qt.ItemDataRole.ToolTipRole)
        if key:
            if key not in self.projects:
                self.project_picker.addItem('Unavailable project — select another', key)
            self.project_picker.setCurrentIndex(self.project_picker.findData(key))
        self.project_picker.blockSignals(False)

    def project_changed(self):
        self.changed()
        project = self.projects.get(self.project_picker.currentData())
        if project:
            access = 'Edits save directly' if self.allow_edits.isChecked() else 'Read-only access'
            self.status.setText(f'Code mode: {project.name}. Project text may be sent to the selected server. {access}; IDE exclusions apply.')

    def record_changes(self, changes):
        entry = self.active_message
        if entry is None:
            return
        entry['changes'] = deepcopy(changes)
        self.dirty = True
        # Publish after each successful edit, before another model round starts.
        # A later failed/cancelled response still retains its already-saved edits.
        self.checkpoint()
        self.render(entry=entry)

    def undo_changes(self, message_id):
        if self.client.busy or self.data is None or self.lease is None or not self.persist():
            return
        entry = next((item for item in self.data['messages'] if item['id'] == message_id), None)
        if not entry or not any(not item.get('undone', False) for item in entry.get('changes', [])):
            return
        changes = entry['changes']
        previous = sum(bool(item.get('undone')) for item in changes)
        try:
            request = entry.get('request', {})
            project = self.context_projects().get(request.get('project_id'))
            if project is None or not request.get('project_root') or project.root.resolve() != Path(request['project_root']).resolve():
                raise ValueError('The original IDE project registration is missing or its root changed.')
            def saved():
                self.dirty = True
                if not self.persist():
                    raise ValueError('Undo progress could not be saved. Stop here and export or retry saving the conversation.')
            self.project_edits.undo_changes(project, changes, saved)
            count = sum(bool(item.get('undone')) for item in changes) - previous
            self.status.setText(f'Undid this response’s changes in {count} file{"s" if count != 1 else ""}. Later unrelated edits were retained.')
        except (OSError, ValueError) as error:
            count = sum(bool(item.get('undone')) for item in changes) - previous
            progress = f'{count} file(s) already reverted; remaining files were not reverted. ' if count else 'No files were reverted. '
            self.status.setText('Undo stopped. ' + progress + str(error))
        self.render(entry=entry)
        self.update_controls()

    def show_changes(self, message_id, path):
        entry = next((item for item in self.data['messages'] if item['id'] == message_id), None) if self.data else None
        if entry and entry.get('changes'):
            key = (self.data['id'], message_id)
            if not self.changes_pane.isHidden() and self.changes_pane.key == key and self.changes_pane.files.currentData() == path:
                self.changes_pane.hide()
                return
            was_hidden = self.changes_pane.isHidden()
            self.changes_pane.show_changes((self.data['id'], message_id), entry['changes'], path)
            if was_hidden:
                width = max(600, self.content_splitter.width())
                self.content_splitter.setSizes([width // 2, width // 2])

    def edit_changed_file(self, message_id, path):
        entry = next((item for item in self.data['messages'] if item['id'] == message_id), None) if self.data else None
        if not entry or path not in {item['path'] for item in entry.get('changes', [])}:
            return
        try:
            from ..agent.project_tools import ProjectTools
            request = entry.get('request', {})
            project = self.context_projects().get(request.get('project_id'))
            if project is None or not request.get('project_root') or project.root.resolve() != Path(request['project_root']).resolve():
                raise ValueError('The original IDE project registration is missing or its root changed.')
            target = ProjectTools(project).path(path)
            if not target.is_file():
                raise ValueError('This file no longer exists.')
            opener = getattr(self, 'working_file_opener', None)
            if opener is None or not opener(target):
                raise ValueError('Enable and open the IDE workspace to edit this file.')
        except (OSError, ValueError) as error:
            self.status.setText(f'Could not open file in IDE: {error}')
