"""IDE resource adapters for shared layout topology."""

from uuid import NAMESPACE_URL, uuid5

from commonUtils.persistence.workspace_topology import groups, validate


def opaque_id(identity):
    # Old registrations can have application-defined string IDs.
    return uuid5(NAMESPACE_URL, 'logistics:ide:' + identity).hex


def editor_columns(layout):
    """Admit an IDE editor layout before opening files, including empty or unavailable columns."""
    topology = layout['topology']
    views = validate(topology)
    windows = topology['windows']
    if len(windows) != 1:
        raise ValueError('IDE files must remain within their project')
    tree = windows[0]['tree']
    leaves = list(groups(tree))
    if (not 1 <= len(leaves) <= 3 or
            (len(leaves) > 1 and (tree['axis'] != 'x' or tree['children'] != leaves))):
        raise ValueError('Invalid IDE editor columns')
    unavailable = layout.get('unavailable', [])
    if not isinstance(unavailable, list) or any(
            not isinstance(record, dict) or not isinstance(record.get('path'), str)
            for record in unavailable):
        raise ValueError('Invalid IDE unavailable file records')
    records = layout['files']
    if not isinstance(records, dict) or set(records) != set(views):
        raise ValueError('Invalid IDE file records')
    columns = []
    for leaf in leaves:
        files = []
        active = None
        resources = [tab['resource'] for tab in leaf['tabs']]
        if len(resources) != len(set(resources)):
            raise ValueError('Duplicate IDE file in an editor group')
        for tab in leaf['tabs']:
            key = tab['view']
            record = records[key]
            if (not isinstance(record, dict) or not isinstance(record.get('path'), str) or
                    not record['path'] or opaque_id(record['path']) != tab['resource'] or
                    any(type(record.get(field)) is not int or record[field] < 0
                        for field in ('cursor', 'anchor', 'scroll'))):
                raise ValueError('Invalid IDE view record')
            files.append(dict(record, view=key))
            if key == leaf['active']:
                active = record['path']
        columns.append(dict(files=files, active=active))
    active_group = next(i for i, g in enumerate(leaves) if g['group'] == windows[0]['active_group'])
    sizes = tree['sizes'] if 'sizes' in tree else [1]
    return dict(layout, groups=columns, editors=sizes, active_group=active_group)


def project_topology(topology, open_ids):
    views = validate(topology)
    if set(views) != {opaque_id(identity) for identity in open_ids} or any(k != v for k, v in views.items()):
        raise ValueError('IDE project topology disagrees with open registrations')
