"""Editor page edits on chosen ink: copy, paste, transform, erase and image stacking order."""

from copy import deepcopy


class SelectionEditsMixin:
    """Edits that act on selected strokes and images of the editor's current page."""

    def _paste_selection(self, ink, clipboard, pasted_indexes, left, right, height):
        from uuid import uuid4
        from .native_images import add_picture
        from .native_ink import MAX_PAGE_POINTS

        if ink.warning:
            raise ValueError(ink.warning)
        visible = [key for key, _, shown in ink.layers if shown]
        if not visible or not clipboard:
            raise ValueError('Copy a selection and choose a visible layer first.')
        point_count = sum(len(s.points) for s in ink.strokes)
        point_count += sum(len(item.points) for item, data in clipboard if data is None)
        if point_count > MAX_PAGE_POINTS:
            raise ValueError('Too many points on this page.')
        for item, data in clipboard:
            if data is not None:
                add_picture(self.notebook, self.index, data, visible[-1], item.corners)
                pasted_indexes.append(('images', len(ink.images) - 1))
                continue
            stroke = deepcopy(item)
            if any(not left <= x <= right or not 0 <= y <= height for x, y, _, _ in stroke.points):
                raise ValueError('Keep pasted strokes inside the page.')
            stroke.id, stroke.layer = uuid4().hex, visible[-1]
            ink.strokes.append(stroke)
            ink.order = [*ink.order, stroke.id]
            pasted_indexes.append(('strokes', len(ink.strokes) - 1))
        if ink.images:
            ink.ordering_dirty = True

    def _transform_selection(self, ink, action, left, right, height):
        import math
        from .native_images import validate_corners

        if ink.warning:
            raise ValueError(ink.warning)
        self.selected_items(ink, action['ids'])
        dx, dy = action['dx'], action['dy']
        scale, angle = action.get('scale', 1), action.get('angle', 0)
        if (dx, dy, scale, angle) == (0, 0, 1, 0):
            return
        selected_ids = set(action['ids'])
        cx, cy = action.get('cx', 0), action.get('cy', 0)
        cosine, sine = math.cos(angle), math.sin(angle)

        def transform(x, y):
            return [cx + scale * ((x-cx)*cosine - (y-cy)*sine) + dx,
                    cy + scale * ((x-cx)*sine + (y-cy)*cosine) + dy]

        for index, stroke in enumerate(ink.strokes):
            if stroke.id in selected_ids:
                moved = deepcopy(stroke)
                moved.points = [[*transform(x, y), p, w * scale] for x, y, p, w in moved.points]
                moved.scale *= scale
                if not math.isfinite(moved.scale) or moved.scale <= 0:
                    raise ValueError('Invalid native stroke scale.')
                if any(not left <= x <= right or not 0 <= y <= height
                       or not math.isfinite(w) or not 0 <= w <= 65535 / 4
                       for x, y, p, w in moved.points):
                    raise ValueError('Keep transformed strokes inside the page and supported width range.')
                ink.strokes[index] = moved
        for index, picture in enumerate(ink.images):
            if picture.id in selected_ids:
                corners = [transform(x, y) for x, y in picture.corners]
                validate_corners(corners)
                ink.images[index] = type(picture)(picture.id, picture.layer, picture.resource, corners)

    def _erase(self, ink, action, left, right, height):
        old_ids = {s.id for s in ink.strokes}
        if ink.warning:
            raise ValueError(ink.warning)
        if 'points' in action:
            if any(not left <= x <= right or y > height for x, y, _ in action['points']):
                raise ValueError('Eraser is outside the page.')
            from .eraser import erase, hit_text_highlights
            radius = action['radius'] * self.eraser_scale()
            removed = hit_text_highlights(ink.text_highlights, ink.layers, action['points'], radius)
            ink.text_highlights = tuple(item for item in ink.text_highlights if item.id not in removed)
            ink.order = [key for key in ink.order if key not in removed]
            ink.strokes = erase(ink.strokes, ink.layers, action['points'], radius, action.get('kind') == 'whole')
        else:
            ids = set(action['ids'])
            shown = {key for key, _, visible in ink.layers if visible}
            ids.difference_update(p.id for p in ink.images if p.layer not in shown)
            self.remove_selection(ink, ids)
        fragments, owner = {}, None
        for stroke in ink.strokes:
            if stroke.id in old_ids:
                owner = stroke.id
            fragments.setdefault(owner, []).append(stroke.id)
        ink.order = [part for key in ink.order for part in
                     (fragments.get(key, []) if key in old_ids else [key])]
        if ink.images:
            ink.ordering_dirty = True

    @staticmethod
    def _arrange_image(ink, action):
        if ink.warning:
            raise ValueError(ink.warning)
        picture = next((p for p in ink.images if p.id == action['id']), None)
        shown = {key for key, _, visible in ink.layers if visible}
        if picture is None or picture.layer not in shown:
            raise ValueError('Select a visible image.')
        members = {s.id for s in [*ink.strokes, *ink.images] if s.layer == picture.layer}
        order = [key for key in ink.order if key in members]
        order += [s.id for s in [*ink.strokes, *ink.images] if s.id in members and s.id not in order]
        old = order.index(picture.id)
        positions = {'front': len(order) - 1, 'back': 0,
                     'forward': min(old + 1, len(order) - 1), 'backward': max(0, old - 1)}
        if action['direction'] not in positions:
            raise ValueError('Unknown image arrangement.')
        order.insert(positions[action['direction']], order.pop(old))
        other = [key for key in ink.order if key not in members]
        ink.order = [*other, *order]
        ink.ordering_dirty = True

    @staticmethod
    def selected_items(ink, ids):
        shown = {key for key, _, visible in ink.layers if visible}
        wanted = set(ids)
        chosen = [s for s in [*ink.strokes, *ink.images] if s.id in wanted and s.layer in shown]
        if not wanted or {s.id for s in chosen} != wanted:
            raise ValueError('Select visible strokes or images first.')
        # Follow scene order when copied ink overlaps images or other strokes.
        order = {key: i for i, key in enumerate(ink.order)}
        return sorted(chosen, key=lambda s: order.get(s.id, len(order)))

    def copy_selection(self, ids):
        from .native_images import Picture, picture_assets
        ink = self.notebook.page(self.index)
        read = picture_assets(self.notebook, self.index)
        return [(deepcopy(item), read(item) if isinstance(item, Picture) else None)
                for item in self.selected_items(ink, ids)]

    @staticmethod
    def remove_selection(ink, ids):
        ink.ordering_dirty |= bool(ink.images)
        ink.strokes = [s for s in ink.strokes if s.id not in ids]
        ink.images = [p for p in ink.images if p.id not in ids]
        ink.order = [key for key in ink.order if key not in ids]
