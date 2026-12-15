"""Bulk rename work state: the running phase, queued inputs and which preview plan may be applied."""

from dataclasses import dataclass
from pathlib import Path

from commonUtils.filesystem.rename import RenamePlan, RenameResult


@dataclass
class RenameWork:
    phase: str = ''
    generation: int = 0
    plan_generation: int = -1
    plan: RenamePlan | None = None
    receipt: RenameResult | None = None
    pending_preview: bool = False
    pending_inputs: tuple[Path | str | None, tuple[Path, ...]] | None = None

    def queue_inputs(self, directory, paths):
        self.pending_inputs = (directory, paths)
        self.pending_preview = False
        self.invalidate_plan()

    def take_inputs(self):
        inputs, self.pending_inputs = self.pending_inputs, None
        self.receipt = None
        return inputs

    def invalidate_plan(self):
        self.plan = None
        self.generation += 1

    def admit_plan(self, generation, plan):
        if generation != self.generation:
            return False
        self.plan, self.plan_generation = plan, generation
        return True

    def can_apply(self):
        return bool(self.plan and self.plan.valid and self.plan.changes and
                    self.plan_generation == self.generation)

    def finish(self):
        phase, self.phase = self.phase, ''
        return phase
