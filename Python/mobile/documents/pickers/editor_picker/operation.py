"""Picker presentation state: the operation being presented, its origin and in-flight work."""

import threading
from dataclasses import dataclass

from services.documents.storage import DocumentPolicy

MOVE_ACTIONS = ('move', 'move-selection', 'copy-selection', 'backup')


TABLET_LOCATION = 'reMarkable'


@dataclass(frozen=True)
class PickerOrigin:
    token: tuple
    owner: object
    destination: str
    managed: bool


@dataclass
class PickerOperation:
    """One presentation's source, draft, origin and operation-specific owners.

    Native probe compatibility fields point here. Workers capture a detached
    copy before I/O; replacing a presentation invalidates its operation identity.
    """
    data: bytes | None = None
    source_document: object = None
    source_policy: DocumentPolicy | None = None
    privacy_gate: object = None
    origin: PickerOrigin | None = None
    creation: tuple | None = None
    binary_owner: object = None
    destination_action: object = None
    filename: str = ''
    mode: str = ''
    notebook_template: str = 'Blank'
    notebook_format: str = 'pro'


@dataclass
class PickerWork:
    cancel: threading.Event
    epoch: int
    client: object
    credential_generation: object
    navigation: int
    gate: object
    gate_revision: object
    location: tuple
    owner_operation: PickerOperation
    captured_operation: PickerOperation
    mutation: bool = False
    interrupted: bool = False
    committed: bool = False
    awake: object = None
    progress: object = None
    batch: object = None
