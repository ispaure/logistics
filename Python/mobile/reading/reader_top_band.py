"""Project retained native reader chrome beside a measured edge status cluster."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass
import weakref

from services.mobile_sizes import COMPACT_BUTTON_HEIGHT

NOTEBOOK_TOOLBAR_CLEARANCE = (48, 352)
# UIKit's horizontal notebook toolbar sits seven points below the center of
# the unfolded portrait status band (48pt in the measured 82pt band).
NATIVE_TOOLBAR_CENTER_OFFSET = 7


CONTROL_GAP = 8


def free_top_band(regions, width, safe_top, required_width, *, row_height=60, center_offset=0, content_gap=8):
    """Choose only a wide edge column; missing/central/full-width data declines."""
    if safe_top < row_height or required_width <= 0 or width <= 0:
        return None
    top = [(x, y, w, h) for x, y, w, h in regions
           if w > 0 and h > 0 and y <= safe_top and y + h > 0]
    if not top or any(x > 0 and x + w < width for x, y, w, h in top):
        return None
    # Centre the controls in the actual system band, rather than pinning their
    # 48pt targets six points below the display edge. Recheck the entire moved
    # row against live reserved regions, including detached activity bubbles.
    row_top = min(safe_top - row_height, (safe_top - row_height) / 2 + center_offset)
    row_bottom = row_top + row_height
    intervals = available_intervals(regions, 0., float(width), row_top, row_bottom)
    choices = [(left, right) for left, right in intervals
               if (left == 0 or right == width) and right - left >= required_width]
    if not choices:
        return None
    left, right = max(choices, key=lambda pair: pair[1] - pair[0])
    from ..platform.ios.system_occlusions import control_top_clearance
    reserve = max(row_bottom, control_top_clearance(regions, 0, width, 0, target=row_height, gap=content_gap))
    return dict(left=left, right=right, width=width, row_height=row_height,
                row_top=row_top, reserve=reserve)


def available_intervals(regions, left, right, row_top, row_bottom):
    """Return horizontal intervals unoccupied for the full height of a row."""
    intervals = [(left, right)]
    for x, y, w, h in regions:
        if w <= 0 or h <= 0 or y >= row_bottom or y + h <= row_top:
            continue
        updated = []
        for left, right in intervals:
            if x >= right or x + w <= left:
                updated.append((left, right))
            else:
                if left < x:
                    updated.append((left, min(right, x)))
                if x + w < right:
                    updated.append((max(left, x + w), right))
        intervals = updated
    return intervals


def notebook_geometry(geometry, regions, contract, *, origin_x=0, margins=(0, 0, 0)):
    """Contract-backed DOM clearance, only in a wholly unoccluded tool column."""
    if contract != NOTEBOOK_TOOLBAR_CLEARANCE or abs(origin_x) > .5 or any(margins):
        return None
    row_height, toolbar_width = contract
    width = geometry['width']
    left, right = (width - toolbar_width) / 2, (width + toolbar_width) / 2
    if left < geometry['left'] + 8 or right > geometry['right'] - 8:
        return None
    # Check every measured region, not only the first native row. Detached
    # activity bubbles may cross the DOM toolbar farther down the screen.
    if any(w > 0 and h > 0 and x < right + 8 and x + w > left - 8
           for x, y, w, h in regions):
        return None
    return dict(geometry, reserve=max(geometry['row_top'] + geometry['row_height'], geometry['reserve'] - row_height),
                full_reserve=geometry['reserve'], content_clearance=row_height, toolbar_max_width=toolbar_width)


def reset_notebook_clearance(view):
    if getattr(view, '_notebook_dom_toolbar_contract', None) != NOTEBOOK_TOOLBAR_CLEARANCE:
        return
    view._notebook_dom_ready = None
    view._notebook_dom_epoch = getattr(view, '_notebook_dom_epoch', 0) + 1
    state = getattr(view, '_reader_top_band_state', None)
    if state is not None and 'full_reserve' in state['geometry']:
        geometry = dict(state['geometry'], reserve=state['geometry']['full_reserve'])
        state['header'].style.height = geometry['reserve']
        state['geometry'] = geometry


def restore(view, *, preserve_content=False):
    if not preserve_content:
        reset_notebook_clearance(view)
    state = getattr(view, '_reader_top_band_state', None)
    if state is None:
        return
    owner = state['owner_app']()
    projections = getattr(owner, '_reader_toolbar_projections', None) if owner is not None else None
    if projections is not None:
        projections.pop(state['controller_key'], None)
        projections.pop((state['controller_key'], 'leading'), None)
    header = state['header']
    if header.parent is not None:
        header.parent.remove(header)
    for button in state['buttons']:
        if button.parent is not None:
            button.parent.remove(button)
    for button, (left, right) in zip(state['buttons'], state['notes_margins']):
        button.style.margin_left, button.style.margin_right = left, right
    previous = state['previous_header']
    if getattr(view, '_notes_title_controls', ()) and previous is not None:
        close, files, links = state['buttons']
        previous.insert(0, close)
        previous.insert(1, files)
        previous.add(links)
    frame = getattr(view, '_reading_frame_owner', None)
    if frame is not None and header in frame.controls:
        frame.controls.remove(header)
        frame.top_controls -= 1
    view._document_title_header = previous
    view._reader_top_band_state = None


def release_other(app, view):
    reference = getattr(app, '_reader_top_band_view', None)
    previous = reference() if reference is not None else None
    if previous is not None and previous is not view:
        restore(previous)
        app._reader_top_band_view = None


@dataclass(frozen=True)
class Fallback:
    reason: str


@dataclass(frozen=True)
class ControlLayout:
    buttons: list
    groups: list
    leading_count: int
    gap_after: list
    spaced: set
    row_height: float
    required_width: float


def control_layout(close, *, menu=None, actions=(), notes=(), warning=False) -> ControlLayout | Fallback:
    """Plan the complete controls before measuring space or reparenting any view."""
    if warning:
        return Fallback('warning')
    if notes and actions:
        # An embedded notebook still needs its native editing actions.
        return Fallback('embedded actions')
    buttons = list(notes) if notes else [close, *([menu] if menu is not None else []), *actions]
    # Never collapse/drop commands to make the new row fit.
    if len({id(button) for button in buttons}) != len(buttons):
        return Fallback('duplicate')
    sizes = [(button.style.width, button.style.height) for button in buttons]
    if any(not isinstance(value, (int, float)) or value < 44
           for size in sizes for value in size):
        return Fallback('target size')
    gap_after = [close] if menu is not None and not notes else []
    if [getattr(button, 'control_icon', None) for button in actions] == ['speaker', 'more']:
        gap_after.append(actions[0])
    # Related actions share one glass capsule, as UIKit groups them in its bar
    # (previous/next comic); a deliberate gap still splits a group, and
    # neighbouring trailing bubbles keep a gap between them.
    from ..platform.ios.toolbar import action_groups
    leading_count = 2 if notes or menu is not None else 1
    groups = [[button] for button in buttons[:leading_count]]
    for group in action_groups(buttons[leading_count:]):
        groups.append([])
        for button in group:
            groups[-1].append(button)
            if button in gap_after and button is not group[-1]:
                groups.append([])
    spaced = {index for index in range(leading_count + 1, len(groups))
              if groups[index - 1][-1] not in gap_after}
    minimum_height = COMPACT_BUTTON_HEIGHT if notes else 48
    row_height = max(minimum_height, *(height for width, height in sizes)) + 12
    required_width = sum(size[0] for size in sizes) + 44 + 32 + (len(gap_after) + len(spaced)) * CONTROL_GAP
    return ControlLayout(buttons, groups, leading_count, gap_after, spaced, row_height, required_width)


def project(app, view, destination, controller):
    """Keep original native targets/menu owners; decline unsupported geometry."""
    if getattr(view, '_canvas_document_title', False):
        restore(view)
        return False
    from ..platform.ios.toolbar import vertical_edge, system_occlusions
    from commonUtils.ui.native.keyboard import native_value
    native = getattr(controller, 'view', None)
    if native is None or not hasattr(native, 'convertRect'):
        restore(view)
        return False
    window = app.main_window._impl.native
    origin = native.convertRect(native.bounds, toView=window).origin
    from .reader_chrome import reader_buttons, reader_notice
    warning = reader_notice(view).warning
    close = getattr(view, '_reader_close_button', None)
    notebook_tools = getattr(view, '_native_drawing_tools', None)
    notes_controls = getattr(view, '_notes_title_controls', ())
    if (vertical_edge(controller) or getattr(view, '_reader_fullscreen', False)
            or getattr(app, '_reader_chrome_hidden', False) or close is None
            or (notebook_tools is not None and (notebook_tools.stacked_portrait(controller)
                                                or notebook_tools.wide_landscape(controller)))
            or abs(float(origin.y)) > .5
            or (not notes_controls and (not hasattr(view, '_document_storage_status')
                                        or hasattr(view, '_document_title_controls')))):
        restore(view)
        return False
    actions = () if warning else reader_buttons(app, view)
    workspace = getattr(view, '_workspace_frame', None)
    menu = workspace.menu if workspace is not None else getattr(view, '_workspace_menu_button', None)
    layout = control_layout(close, menu=menu, actions=actions, notes=notes_controls, warning=warning)
    if isinstance(layout, Fallback):
        restore(view)
        return False
    buttons, row_height = layout.buttons, layout.row_height
    width = float(native.bounds.size.width)
    regions = system_occlusions(controller)
    geometry = free_top_band(regions, width,
                             float(native_value(window.safeAreaInsets).top),
                             layout.required_width,
                             row_height=row_height,
                             content_gap=0 if notes_controls or getattr(view, '_epub_reader', False) else 8,
                             center_offset=0 if getattr(view, '_notebook_dom_toolbar_contract', None)
                             == NOTEBOOK_TOOLBAR_CLEARANCE else NATIVE_TOOLBAR_CENTER_OFFSET)
    if geometry is None:
        restore(view)
        return False
    title = getattr(view, '_native_reader_title', '')
    title = str(title() if callable(title) else title or controller.navigationItem.title or '').replace('\n', ' ')
    margins = tuple(float(getattr(view.style, 'margin_' + side) or 0) for side in ('top', 'right', 'left'))
    candidate = notebook_geometry(geometry, regions, getattr(view, '_notebook_dom_toolbar_contract', None),
                                  origin_x=float(origin.x), margins=margins)
    candidate_token = (getattr(view, '_notebook_dom_epoch', 0), tuple(sorted(candidate.items()))) if candidate is not None else None
    if candidate_token is not None and getattr(view, '_notebook_dom_ready', None) == candidate_token:
        geometry = candidate
    subtitle = getattr(view, '_document_storage_status', '')
    signature = (tuple(sorted(geometry.items())), tuple(id(button) for button in buttons), title,
                 subtitle, tuple(getattr(view, '_document_storage_kinds', ())), margins, candidate_token)
    state = getattr(view, '_reader_top_band_state', None)
    if state is not None and state['controller'] == controller and state['signature'] == signature:
        navigation = app.native_host.adapter.navigation_for(destination)
        if not bool(navigation.isNavigationBarHidden()):
            navigation.setNavigationBarHidden(True, animated=False)
        return True
    restore(view, preserve_content=True)
    toolbar = view._native_reader_toolbar
    for widget in (toolbar, *getattr(view, '_native_reader_hidden', ())):
        if widget.parent is not None:
            widget.parent.remove(widget)
    from ..platform.ios.toolbar import clear_actions, mount_leading
    clear_actions(controller.navigationItem)
    mount_leading(controller, [], replaces_back=False)
    from ..documents.document_title_bar import mount_apple_title, place_title_in_header, release_bar_title
    mount_apple_title(view, controller, title)
    # The band shows its own copy: UIKit removes the view its bar held a frame later.
    release_bar_title(view, controller.navigationItem)
    previous = getattr(view, '_document_title_header', None)
    if previous is not None and previous.parent is not None:
        previous.parent.remove(previous)
    import toga
    from toga.style import Pack
    from toga.style.pack import COLUMN, ROW
    title_host = toga.Box(style=Pack(flex=1, height=row_height - 12, margin_left=8, margin_right=8))
    row = toga.Box(style=Pack(direction=ROW, align_items='center', height=row_height - 12,
        margin_top=geometry['row_top'] + 6, margin_bottom=6, margin_left=geometry['left'] + 8,
        margin_right=width - geometry['right'] + 8))
    # Cancel only the reader widget's existing content padding for this header.
    # Native/window safe-area insets are never made negative or rewritten.
    header = toga.Box(children=[row], style=Pack(direction=COLUMN, height=geometry['reserve'],
        margin_top=-margins[0], margin_right=-margins[1], margin_left=-margins[2]))
    notes_margins = ()
    if notes_controls:
        from ..ui.appearance.surfaces import surface
        surface(header, radius=0, background='alternate', outlined=False)
        notes_margins = tuple((button.style.margin_left, button.style.margin_right) for button in buttons)
        for button in buttons:
            button.style.margin_left = button.style.margin_right = 0
    from ..platform.ios.reader_chrome import content_control
    from ..platform.ios.toolbar import inline_action_group
    for button in buttons:
        if button.parent is not None:
            button.parent.remove(button)
        button.app, button.window = app, app.main_window
    for index, group in enumerate(layout.groups):
        if index in layout.spaced:
            row.add(toga.Box(style=Pack(width=CONTROL_GAP)))  # Space between bubbles.
        if len(group) > 1:
            row.add(inline_action_group(group))
        else:
            content_control(group[0], glass=getattr(group[0], 'control_icon', None) == 'speaker')
            row.add(group[0])
        if group[-1] in layout.gap_after:
            row.add(toga.Box(style=Pack(width=CONTROL_GAP)))
        if index + 1 == layout.leading_count:
            row.add(title_host)
    row._title_content = title_host
    place_title_in_header(row, view._document_title_view, subtitle)
    row.style.height = row_height - 12
    frame = getattr(view, '_reading_frame_owner', None)
    if frame is not None:
        frame.controls.insert(0, header)
        frame.top_controls += 1
    view.insert(0, header)
    view._document_title_header = header
    pointer = getattr(controller, 'ptr', None)
    controller_key = pointer.value if pointer is not None else id(controller)
    view._reader_top_band_state = dict(header=header, previous_header=previous,
        signature=signature, buttons=buttons, geometry=geometry, controller=controller,
        controller_key=controller_key, owner_app=weakref.ref(app), notebook_candidate=candidate_token,
        notes_margins=notes_margins)
    app._reader_top_band_view = weakref.ref(view)
    navigation = app.native_host.adapter.navigation_for(destination)
    if not bool(navigation.isNavigationBarHidden()):
        navigation.setNavigationBarHidden(True, animated=False)
    container = getattr(view._impl, 'container', None)
    if container is not None:
        app.native_host.adapter.layout_content(container)
    return True
