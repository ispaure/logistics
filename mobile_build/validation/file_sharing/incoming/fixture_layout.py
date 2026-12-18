"""Shared fixture layout for incoming-file host and native acceptance checks."""

# Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
# SPDX-License-Identifier: MIT

import json
from pathlib import PurePath


QUEUE_DIRECTORY = 'Incoming'
PARTIAL_SUFFIX = '.partial'
READY_SUFFIX = '.ready'
PRODUCER_LOCK = '.producer.lock'
FAILURE_MARKER = 'failed'
PAYLOAD_FILE = 'payload'
METADATA_FILE = 'metadata.json'


def metadata_name(data):
    """Return the one filename recorded in a handoff's metadata.json bytes."""
    if len(data) > 4096:
        raise ValueError('Incoming metadata exceeds the size limit.')
    record = json.loads(data.decode('utf-8'))
    if not isinstance(record, dict) or set(record) != {'name'} or not isinstance(record['name'], str):
        raise ValueError('Incoming metadata must contain one filename string.')
    return record['name']


def numbered_copy_name(name, taken):
    """Return name, or the first `stem (n).suffix` not in taken, as the receiver names duplicates."""
    original = PurePath(name)
    candidate, number = name, 0
    while candidate in taken:
        number += 1
        candidate = f'{original.stem} ({number}){original.suffix}'
    return candidate
