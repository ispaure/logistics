"""Presentation of one phase. The worker owner controls identity and available recovery."""

from dataclasses import dataclass
from math import isfinite
from typing import Literal

Phase = Literal['idle', 'prepare', 'read', 'search', 'scan', 'transfer', 'verify',
                'stopping', 'complete', 'cancelled', 'failed', 'conflict']


@dataclass(frozen=True)
class OperationStatus:
    phase: Phase
    completed: int | float | None = None
    total: int | float | None = None

    @property
    def can_cancel(self):
        return self.phase in ('prepare', 'read', 'search', 'scan', 'transfer', 'verify')

    @property
    def notice_outcome(self):
        """Only the worker's terminal result can qualify for a completion notice."""
        return {'complete': 'success', 'failed': 'failure', 'conflict': 'failure'}.get(self.phase, self.phase)

    @property
    def measured(self):
        def count(value):
            return type(value) is int or (type(value) is float and isfinite(value))

        return (self.can_cancel and count(self.completed) and count(self.total)
                and 0 <= self.completed <= self.total and self.total > 0)

    @property
    def percentage(self):
        if self.measured:
            return self.completed / self.total * 100
        return None

    @classmethod
    def reading(cls, completed, total):
        return cls('prepare' if completed is None else 'read', completed, total)

    @property
    def reading_label(self):
        if self.phase == 'prepare':
            return 'Preparing document…'
        if self.measured:
            return f'Reading {int(self.completed * 100 // self.total)}%'
        return 'Reading file…'
