"""Shared contracts for intent-driven workflows (P5.1)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class WorkflowBudget:
    """Bounded resource limits threaded through every step of a workflow."""

    max_requests: int = 3
    max_pages: int = 3
    max_records: int = 200
    max_seconds: int = 60
    max_batches: int = 10
    batch_size: int = 500
    max_candidates: int = 200

    def __post_init__(self) -> None:
        for name in (
            "max_requests",
            "max_pages",
            "max_records",
            "max_seconds",
            "max_batches",
            "batch_size",
            "max_candidates",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"workflow budget {name} must be a positive integer")

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class WorkflowStepResult:
    """Structured outcome of one composed step inside a workflow."""

    step: str
    status: str
    counts: dict[str, Any] = field(default_factory=dict)
    refs: dict[str, Any] = field(default_factory=dict)
    reason: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class WorkflowSummary:
    """Single provenance-linked summary returned by every workflow driver."""

    workflow: str
    input_ref: str
    mode: str
    status: str
    budget: WorkflowBudget
    steps: tuple[WorkflowStepResult, ...]
    provenance: dict[str, Any] = field(default_factory=dict)
    resume_hints: dict[str, Any] = field(default_factory=dict)
    next_actions: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "workflow": self.workflow,
            "input_ref": self.input_ref,
            "mode": self.mode,
            "status": self.status,
            "budget": self.budget.as_dict(),
            "steps": [step.as_dict() for step in self.steps],
            "provenance": self.provenance,
            "resume_hints": self.resume_hints,
            "next_actions": list(self.next_actions),
        }
