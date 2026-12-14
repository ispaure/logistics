"""Read packaged editor and viewer shortcut declarations."""

import json

from commonUtils.configuration.keymap import read_keymap


def qt_keys(package, command, *, section='qt'):
    """Use Qt's platform-default bindings for values prefixed with @."""
    from commonUtils.ui import pyside as qt

    values = read_keymap(package, section).get(command, '').split('|')
    return tuple(getattr(qt.QKeySequence.StandardKey, value[1:]) if value.startswith('@') else value
                 for key in values if (value := key.strip()))


def qt_aliases(package):
    return read_keymap(package, 'macOS aliases').items()


def web_keys(package):
    """Embed only packaged declarations in the offline editor surface."""
    bindings = {command: [value.strip().lower().split('+') for value in keys.split('|')]
                for command, keys in read_keymap(package, 'web').items()}
    return 'const keymap = ' + json.dumps(bindings) + ''';
function editorKey(command, event) {
    return (keymap[command] || []).some(parts => {
        const key = parts[parts.length - 1];
        const pressed = event.key === ' ' ? 'space' : event.key === '+' ? 'plus' : event.key.toLowerCase();
        return (pressed === key || key === 'code:' + (event.code || '').toLowerCase()) &&
            !!(event.ctrlKey || event.metaKey) === parts.includes('mod') &&
            !!event.altKey === parts.includes('alt') && !!event.shiftKey === parts.includes('shift');
    });
}
'''
