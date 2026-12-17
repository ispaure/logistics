'use strict';

// Pages supply their form contents, commands and anchor. The panel supplies
// the accessible shell and the behavior shared by editor dialogs.
function createEditorDialog(id, {label, labelledBy} = {}) {
    const dialog = document.createElement('dialog');
    dialog.id = id;
    dialog.className = 'ec-dialog ec-controls';
    if (labelledBy)
        dialog.setAttribute('aria-labelledby', labelledBy);
    else if (label)
        dialog.setAttribute('aria-label', label);
    document.body.append(dialog);
    return dialog;
}

function fitEditorDialog(dialog, scrollArea) {
    const viewport = window.visualViewport;
    const height = viewport?.height ?? innerHeight;
    dialog.style.setProperty('--dialog-height', Math.max(0, height - 16) + 'px');
    dialog.style.setProperty('--dialog-center', ((viewport?.offsetTop ?? 0) - scrollY + height / 2) + 'px');
    const field = document.activeElement;
    if (dialog.open && scrollArea?.contains(field)) {
        const frame = scrollArea.getBoundingClientRect(), control = field.getBoundingClientRect();
        if (control.top < frame.top)
            scrollArea.scrollTop += control.top - frame.top;
        else if (control.bottom > frame.bottom)
            scrollArea.scrollTop += Math.min(control.bottom - frame.bottom, control.top - frame.top);
    }
    return height;
}
