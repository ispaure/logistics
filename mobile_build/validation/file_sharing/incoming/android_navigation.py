"""Drive the receiver's ordinary browser to the device root and open published SendFile06 files."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from mobile_build.validation.file_sharing.incoming.android_ui import (
    has_label, is_button, is_receiver_node as owned, node_labels, tap_control, tap_node, unique_enabled_node,
    wait_for_ui)


def _is_local_tab(node):
    return owned(node) and is_button(node) and has_label(node, 'Local', 'Local selected')


def _is_workspaces_control(node):
    return owned(node) and has_label(node, 'Workspaces') and node.get('clickable') == 'true'


def _is_close_document(node):
    return owned(node) and has_label(node, 'Close document')


def _is_file_actions(node):
    return owned(node) and has_label(node, 'File and folder actions')


def _browser_back_control(tree):
    if not any(_is_file_actions(node) for node in tree.iter('node')):
        return None
    return unique_enabled_node(tree, lambda node: owned(node) and has_label(node, 'Back', 'Back to Workspaces'))


def _way_to_sources(tree):
    """Pick the control that leads back to the Local sources tab from the current screen."""
    for find in (lambda: unique_enabled_node(tree, _is_local_tab),
                 lambda: unique_enabled_node(tree, _is_close_document),
                 lambda: _browser_back_control(tree)):
        node = find()
        if node is not None:
            return node
    return unique_enabled_node(tree, _is_workspaces_control)


def _return_to_local_sources(device, prefix):
    node = wait_for_ui(device, prefix + '-workspaces', _way_to_sources, timeout=90)
    device.screenshot(prefix + '-workspaces')
    if has_label(node, 'Close document'):
        tap_node(device, node)
        node = wait_for_ui(device, prefix + '-reader-closed', lambda tree: (
            None if any(_is_close_document(candidate) for candidate in tree.iter('node'))
            else _way_to_sources(tree)))
    if not _is_local_tab(node):
        tap_node(device, node)
    tap_control(device, prefix + '-local', _is_local_tab)


def _open_device_root(device, label, prefix):
    def device_tab(node):
        return owned(node) and (
            has_label(node, label + ' selected') or
            (has_label(node, label) and node.get('content-desc', '').casefold() == label.casefold()
             and is_button(node)))

    def ordinary_root(tree):
        return any(owned(node) and has_label(node, label) and not is_button(node)
                   for node in tree.iter('node')) and unique_enabled_node(tree, _is_file_actions)

    tap_control(device, prefix + '-device-tab', device_tab)
    tap_control(device, prefix + '-device-root', lambda node: (
        owned(node) and has_label(node, label)
        and node.get('content-desc', '').casefold().startswith(label.casefold() + ', ')))
    wait_for_ui(device, prefix + '-ordinary-root', ordinary_root)
    device.screenshot(prefix + '-ordinary-root')


def open_ordinary_root(device, label, prefix):
    """From any receiver screen, return to Local sources and open the device's ordinary root."""
    _return_to_local_sources(device, prefix)
    _open_device_root(device, label, prefix)


def _file_row(tree, name):
    for suffix in ('. File', '. Document'):
        node = unique_enabled_node(tree, lambda node: owned(node) and has_label(node, name + suffix))
        if node is not None:
            return node
    return unique_enabled_node(tree, lambda node: owned(node) and has_label(node, name))


def open_published_file(device, name, item, prefix):
    """Open name from the current folder (searching if it is off screen) and wait for its fixture marker."""
    tree = wait_for_ui(device, prefix + '-file-row', lambda tree: tree)
    node = _file_row(tree, name)
    if node is None:
        # Use the normal browser's search when the recycled list does not show
        # the row in its current viewport.
        tap_control(device, prefix + '-search', lambda node: owned(node) and has_label(node, 'Search this folder'))
        # The leading fixture identifier is enough to find a numbered copy and
        # keeps Android's input tool from interpreting parenthesized suffixes.
        device.shell('input', 'text', name[:7].replace(' ', '%s'))
        node = wait_for_ui(device, prefix + '-file-row', lambda tree: _file_row(tree, name))
    device.screenshot(prefix + '-file-row')
    tap_node(device, node)

    marker = f'SendFile06 marker {item}'

    def opened(tree):
        nodes = [node for node in tree.iter('node') if owned(node)]
        title = any(has_label(node, name) for node in nodes)
        visible_content = any(marker in value for node in nodes for value in node_labels(node))
        return title and visible_content

    wait_for_ui(device, prefix + '-reader', opened, timeout=45)
    device.screenshot(prefix + '-reader')


def open_each_publication(device, label, opened, prefix):
    """Reopen every published name from the ordinary root; with none, just reach the root."""
    if not opened:
        open_ordinary_root(device, label, prefix)
    for index, (name, item) in enumerate(opened.items()):
        checkpoint = f'{prefix}-{index + 1}'
        open_ordinary_root(device, label, checkpoint)
        open_published_file(device, name, item, checkpoint)
