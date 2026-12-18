"""Find and tap uiautomator nodes on a leased Android emulator."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import re
import subprocess
from xml.etree import ElementTree as ET

from mobile_build.validation.file_sharing.evidence import require
from mobile_build.validation.file_sharing.incoming.android_device import RECEIVER, wait_for


def node_labels(node):
    return (node.get('text', ''), node.get('content-desc', ''))


def has_label(node, *labels):
    """True when the node's text or content description equals one label (whitespace and case folded)."""
    return any(' '.join(value.split()).casefold() == label.casefold()
               for value in node_labels(node) for label in labels)


def is_enabled(node):
    return node.get('enabled') == 'true'


def is_receiver_node(node):
    return node.get('package') == RECEIVER


def is_button(node):
    return node.get('class', '').endswith('Button')


def wait_for_ui(device, checkpoint, find, timeout=30):
    """Dump the UI as checkpoint until find(tree) returns a result; transient dump failures retry."""
    def inspect():
        try:
            tree = device.dump_ui(checkpoint)
        except (RuntimeError, ET.ParseError, subprocess.TimeoutExpired):
            return None
        return find(tree)

    return wait_for(f'UI checkpoint {checkpoint}', inspect, timeout)


def unique_enabled_node(tree, predicate):
    """Return the one enabled node matching predicate, None if absent; fail when ambiguous."""
    nodes = [node for node in tree.iter('node') if is_enabled(node) and predicate(node)]
    require(len(nodes) <= 1, f'Ambiguous UI target: {[node.attrib for node in nodes]}')
    return nodes[0] if nodes else None


def sharesheet_app_cell(tree, package):
    """Resolve a unique app cell even if its label is a separate child node."""
    parents = {child: parent for parent in tree.iter('node') for child in parent}
    targets = set()
    for node in tree.iter('node'):
        if node.get('package') != package or not has_label(node, 'Logisticks'):
            continue
        cell = node
        while cell is not None and cell.get('clickable') != 'true':
            cell = parents.get(cell)
        if cell is not None and is_enabled(cell):
            targets.add(cell)
    require(len(targets) <= 1, f'Ambiguous Logisticks Sharesheet cells: {[node.attrib for node in targets]}')
    return next(iter(targets), None)


def node_bounds(node):
    matched = re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', node.get('bounds', ''))
    require(matched, f'Invalid UI bounds: {node.attrib}')
    left, top, right, bottom = map(int, matched.groups())
    require(right > left and bottom > top, f'UI target has no touch area: {node.attrib}')
    return left, top, right, bottom


def tap_node(device, node):
    left, top, right, bottom = node_bounds(node)
    device.shell('input', 'tap', str((left + right) // 2), str((top + bottom) // 2))


def tap_control(device, checkpoint, predicate):
    """Wait for the one enabled node matching predicate, screenshot the checkpoint and tap it."""
    node = wait_for_ui(device, checkpoint, lambda tree: unique_enabled_node(tree, predicate))
    device.screenshot(checkpoint)
    tap_node(device, node)
