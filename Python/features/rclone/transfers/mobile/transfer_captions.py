"""Plain-text captions and fact rows for native transfer progress and review."""


def transfer_size(size):
    if size >= 1_000_000_000:
        return f'{size / 1_000_000_000:,.2f} GB'
    if size >= 1_000_000:
        return f'{size / 1_000_000:,.1f} MB'
    return f'{size:,} bytes'


def review_status(model):
    return model.get('notice') or 'Review the changes before starting.'


def review_fields(model):
    counts = model.get('counts', {})
    return [
        (('Add', f"{counts.get('add', 0):,}"), ('Replace', f"{counts.get('replace', 0):,}")),
        (('Delete', f"{counts.get('delete', 0):,}"), ('Local cleanup', f"{counts.get('cleanup', 0):,}")),
    ]


def review_page_caption(model):
    page, size, total = model.get('page', 0), model.get('page_size', 30), model.get('total', 0)
    return f"{total:,} matching changes · Page {page + 1} of {max(1, (total + size - 1) // size)}"


def progress_status(model):
    phase = model.get('phase', 'idle')
    if phase == 'idle':
        return model.get('message') or 'No transfer is running.'
    if model.get('busy'):
        if model.get('retrying'):
            return f"Retrying · Attempt {model.get('attempt', 0)} of {model.get('max_attempts', 0)}"
        status = {'scan': model.get('status') or 'Finding and comparing files…',
                  'verify': model.get('status') or 'Verifying the destination…',
                  'stopping': 'Stopping transfer…'}.get(phase, model.get('status', 'Copying files…'))
        if (phase == 'transfer' and model.get('operation') in ('Pull', 'Push')
                and model.get('percentage') is not None):
            status += ' Totals reflect work found so far.'
        return status
    return model.get('message') or model.get('status') or 'No transfer is running.'


def progress_fields(model):
    done = transfer_size(model.get('done', 0))
    total = model.get('total', 0)
    files = model.get('files', 0)
    total_files = model.get('total_files', 0)
    amount = f'{done} / {transfer_size(total)}' if total else done
    count = f'{files:,} / {total_files:,}' if total_files else f'{files:,}'
    rows = [(('Files copied', count), ('Data copied', amount))]
    verified = model.get('verified_bytes')
    verification_total = model.get('verification_total')
    if model.get('phase') == 'verify' and verified is not None and verification_total:
        rows.append((('Verified on disk', f'{transfer_size(verified)} / {transfer_size(verification_total)}'),))
    if model.get('busy'):
        rate = model.get('bytes_per_second')
        minutes, seconds = divmod(model.get('elapsed', 0), 60)
        rows.append((('Speed', f'{rate / 1_000_000:,.2f} MB/s' if rate is not None else '—'),
                     ('Elapsed', f'{minutes}:{seconds:02d}')))
        if model.get('retrying') and model.get('max_attempts'):
            rows.append((('Attempt', f"{model.get('attempt', 1)} / {model['max_attempts']}"),))
    if model.get('checks') or model.get('listed'):
        rows.append((('Files found', f"{model.get('listed', 0):,}"),
                     ('Files compared', f"{model.get('checks', 0):,}")))
    removals = tuple((label, f'{model[key]:,}') for key, label in (
        ('file_delete_attempts', 'File deletion attempts'), ('folder_removal_attempts', 'Folder removal attempts'))
        if model.get(key) is not None)
    if removals:
        rows.append(removals)
    rows.extend(((('Source', model.get('source', '—')),), (('Destination', model.get('destination', '—')),)))
    return rows
