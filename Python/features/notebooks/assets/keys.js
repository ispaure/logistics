// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

// Editor shortcuts shared by the desktop and mobile notebook pages: Ctrl on
// Windows, Linux and Android, Cmd on macOS and iPadOS. Save, undo and redo go
// through the same queue as the toolbar, so pending ink and the save guards
// still apply. Text fields keep their own undo; Save works from them too.
function notebookKeyCommand(op) {
  if (window.notebookCommand) window.notebookCommand({op});
  else if (['save', 'save-as'].includes(op) && window.notebookNativeAction) window.notebookNativeAction(op);
  else if (active === null && !$(op)?.disabled) send({op})
}
document.addEventListener('keydown', e => {
  if (!(e.metaKey || e.ctrlKey) || e.altKey) return;
  if ($('templatePicker')?.open || $('deleteLayerDialog')?.open || $('pagesDialog')?.open) return;
  const matches = name => editorKey(name, e);
  if (matches('fit')) setZoom('page');
  else if (matches('zoom-in')) pageZoom.zoomIn();
  else if (matches('zoom-out')) pageZoom.zoomOut();
  else if (matches('save-as')) notebookKeyCommand('save-as');
  else if (matches('save')) notebookKeyCommand('save');
  else if (e.target.closest?.('input,select,textarea,[contenteditable=true]')) return;
  else if (matches('undo')) notebookKeyCommand('undo');
  else if (matches('redo')) notebookKeyCommand('redo');
  else return;
  e.preventDefault()
});
