"""Canvas command shapes and host-independent notebook responses.

The bridge consumes an ordered envelope. Hosts validate its action inside their
error/acknowledgement boundary so a malformed action cannot strand the JS queue.
Model validation remains authoritative for page bounds and native ink values.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
import math

from services.documents import status_text


class RecoveryIncomplete(OSError):
    """A command retains its edit after published or unconfirmed recovery work."""
    def __init__(self, message, *, published):
        super().__init__(message)
        self.published = published


MODEL_COMMANDS = frozenset({
    'copy-strokes', 'cut-strokes', 'paste-strokes', 'paste-image', 'paste-cutout', 'image-transform', 'delete-image', 'arrange-image', 'unlock-pdf',
    'page', 'stroke', 'highlight-text', 'add-layer', 'move-layer', 'delete-layer', 'layer-visible', 'transform', 'erase',
    'add-page', 'duplicate-page', 'delete-page', 'move-page', 'rename', 'undo', 'redo', 'template', 'update-template',
})
HOST_COMMANDS = frozenset({
    'save', 'save-as', 'export', 'transfer', 'library', 'show-in-folder', 'document-location', 'delete-file', 'page-previews',
    'brush-color', 'brush-intensity', 'eraser-kind', 'snap-to-text', 'paper-preview', 'paper-appearance', 'insert-photo',
    'copy-cutout', 'clear-cutout', 'working-brush',
})


def validate_action(action):
    """Reject malformed commands before mutation or a native action begins."""
    if not isinstance(action, dict) or not isinstance(action.get('op'), str):
        raise ValueError('Invalid notebook command.')
    op = action['op']
    if op not in MODEL_COMMANDS | HOST_COMMANDS:
        raise ValueError('Unknown notebook command.')
    required = {
        'copy-strokes': {'ids': list}, 'cut-strokes': {'ids': list},
        'paste-image': {'src': str, 'corners': list},
        'paste-cutout': {'corners': list, 'layer': str, 'clipboard_id': str},
        'copy-cutout': {'src': str},
        'insert-photo': {'source': str, 'layer': str, 'page_id': str, 'bounds': list},
        'image-transform': {'id': str, 'corners': list}, 'delete-image': {'id': str},
        'arrange-image': {'id': str, 'direction': str},
        'unlock-pdf': {'password': str},
        'template': {'name': str, 'format': str, 'visible': bool},
        'update-template': {'page_id': str},
        'page': {'index': int}, 'move-page': {'index': int},
        'page-previews': {'start': int},
        'brush-color': {'tool': int, 'color': int},
        'brush-intensity': {'tool': int, 'intensity': int},
        'snap-to-text': {'enabled': bool},
        'highlight-text': {'start': list, 'end': list, 'color': int, 'layer': str},
        'eraser-kind': {'kind': str}, 'paper-preview': {'muted': bool},
        'paper-appearance': {'appearance': str},
        'stroke': {'points': list}, 'add-layer': {'name': str},
        'move-layer': {'layer': str, 'target': str, 'after': bool}, 'delete-layer': {'layer': str},
        'rename': {'name': str}, 'layer-visible': {'layer': str, 'visible': bool},
        'erase': ({'points': list, 'radius': int} if 'points' in action else {'ids': list}), 'transform': {'ids': list},
    }.get(op, {})
    if any(type(action.get(key)) is not kind for key, kind in required.items()):
        raise ValueError('Invalid ' + op + ' command fields.')
    if op == 'paste-strokes' and 'single_use' in action and type(action['single_use']) is not bool:
        raise ValueError('Invalid single-use paste choice.')
    if op == 'copy-cutout' and any(type(action.get(key)) not in (int, float) or not 0 < action[key] <= 1_000_000
                                   for key in ('width', 'height')):
        raise ValueError('Invalid cutout dimensions.')
    if op == 'template' and 'fixed_size' in action and type(action['fixed_size']) is not bool:
        raise ValueError('Invalid fixed template size choice.')
    if op == 'insert-photo':
        bounds = action['bounds']
        if (action['source'] not in ('photos', 'camera') or len(bounds) != 4
                or any(type(value) not in (int, float) or not 0 <= value <= 100_000 for value in bounds)
                or min(bounds[2:]) < 10):
            raise ValueError('Choose a photo source and a valid notebook page.')
    if op == 'unlock-pdf' and len(action['password']) > 1024:
        raise ValueError('Password is too long.')
    if op == 'eraser-kind' and action['kind'] not in ('partial', 'whole'):
        raise ValueError('Invalid eraser type.')
    if op == 'paper-appearance' and action['appearance'] not in ('system', 'light', 'dark'):
        raise ValueError('Invalid notebook paper appearance.')
    if op == 'brush-color':
        from .brushes import native_color
        native_color(action['tool'], action['color'])
    if op == 'working-brush':
        from .brushes import validate_brush_settings
        validate_brush_settings(action.get('brush'))
    if op == 'highlight-text':
        from .brushes import native_color
        native_color(18, action['color'])
        if any(len(point) != 2 or any(type(v) not in (int, float) or not 0 <= v <= 1 for v in point)
               for point in (action['start'], action['end'])):
            raise ValueError('Text selection is outside the PDF page.')
    if op == 'brush-intensity':
        from .brushes import valid_intensity
        if not valid_intensity(action['tool'], action['intensity']):
            raise ValueError('Choose a pencil intensity from 1 to 100 percent.')
    if op == 'erase' and 'points' in action:
        from .eraser import SIZES
        path = action['points']
        if (action['radius'] not in SIZES.values() or action.get('kind', 'partial') not in ('partial', 'whole')
                or not 1 <= len(path) <= 100_000
                or any(not isinstance(p, list) or len(p) != 3
                       or any(type(v) not in (int, float) or not math.isfinite(v) for v in p)
                       or not 0 <= p[0] <= 1_000_000 or not 0 <= p[1] <= 1_000_000 or not 0 <= p[2] <= 1 for p in path)):
            raise ValueError('Invalid eraser path or size.')
    elif op in {'erase', 'transform', 'copy-strokes', 'cut-strokes'}:
        ids = action['ids']
        if len(ids) > 100_000 or any(not isinstance(value, str) for value in ids):
            raise ValueError('Invalid stroke selection.')
    if op == 'transform':
        if any(type(action.get(key)) not in (int, float) or not math.isfinite(action[key])
               for key in ('dx', 'dy')):
            raise ValueError('Invalid stroke movement.')
        for key, default in (('scale', 1), ('angle', 0), ('cx', 0), ('cy', 0)):
            value = action.get(key, default)
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError('Invalid stroke transform.')
        if not .05 <= action.get('scale', 1) <= 20:
            raise ValueError('Invalid stroke scale.')
    return op


def save_status(document):
    if document is None:
        return status_text.SAVED_ON_DEVICE
    if document.deletion_started:
        return 'Deleted; retry Delete to close or use Save As'
    if document.source_unavailable:
        return status_text.RECOVERED_SAVE_AS
    if document.dirty:
        return status_text.UNSAVED
    if document.resource is None and document.recovery is None:
        return status_text.NOT_SAVED_YET
    return status_text.SAVED


def document_state(editor, document):
    state = editor.state()
    state.update(save_status=save_status(document),
                 read_only=bool(document and (not document.writable or document.deletion_started)),
                 has_source=bool(document and document.resource))
    state['can_delete'] = document is not None and (document.writable or document.deletion_started)
    state['brush_colors'] = editor.brush_colors
    state['brush_intensities'] = editor.brush_intensities
    state['eraser_kind'] = editor.eraser_kind
    return state


def canvas_state_json(state):
    """Serialize one image source per distinct PNG, even after repeated pastes."""
    pictures = state.get('images')
    if pictures:
        sources = {}
        images = [dict(picture, src=sources.setdefault(picture['src'], len(sources)))
                  for picture in pictures]
        state = dict(state, images=images, image_sources=list(sources))
    return json.dumps(state, allow_nan=False)


def update_script(state, error=''):
    return 'window.notebookUpdate(' + canvas_state_json(state) + ',' + json.dumps(error) + ')'


def brush_color_script(status, setting='brush color'):
    error = f'Could not save the notebook {setting}.' if status in {'write-failed', 'locked', 'fenced'} else ''
    return 'window.notebookBrushColorUpdate(' + json.dumps(error) + ')'


def page_appended_script(editor, document):
    args = [len(editor.notebook.pages), bool(editor.undo), bool(editor.redo), save_status(document)]
    return 'window.notebookPageAppended?.(...' + json.dumps(args) + ')'


def stroke_script(editor, document):
    stroke = editor.canvas_stroke(editor.notebook.page(editor.index).strokes[-1])
    return ('window.notebookStrokeUpdate(' + json.dumps(stroke, allow_nan=False)
            + ',' + json.dumps(save_status(document)) + ')')


def ink_patch_script(editor, document, previous):
    """Send changed ink and ordering after erasing, without resending the page."""
    ink = editor.notebook.page(editor.index)
    strokes = ink.strokes
    old = {s.id: s for s in previous}
    patch = dict(order=[s.id for s in strokes], scene_order=ink.order,
                 text_highlights=[item.payload(editor.canvas_left()) for item in ink.text_highlights],
                 strokes=[editor.canvas_stroke(s) for s in strokes if old.get(s.id) is not s],
                 undo=bool(editor.undo), redo=bool(editor.redo), save_status=save_status(document))
    return 'window.notebookInkUpdate(' + json.dumps(patch, allow_nan=False) + ')'
