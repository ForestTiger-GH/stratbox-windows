"""Versioned DTOs shared by execution clients and application views."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from typing import Literal

RunKind = Literal['action', 'analytical_task']
_NANOSECONDS_PER_SECOND = 1_000_000_000


def _polling_times(data: dict, *clock_fields: str) -> dict:
    return {
        key: value // _NANOSECONDS_PER_SECOND * _NANOSECONDS_PER_SECOND
        if key in clock_fields and type(value) is int else value
        for key, value in data.items()
    }


@dataclass(frozen=True, slots=True)
class ActionRequest:
    action_id: str
    run_kind: RunKind
    parameters: dict = field(default_factory=dict)
    inputs: dict = field(default_factory=dict)
    target: str | None = None
    outputs: tuple[str, ...] | None = None
    mode: str = 'update'
    output_scope: str | None = None


@dataclass(frozen=True, slots=True)
class ExecutionRef:
    workspace_id: str
    run_kind: RunKind
    action_id: str
    run_id: str
    output_scope: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ArtifactRef:
    execution: ExecutionRef
    name: str
    sha256: str
    size: int
    role: str
    primary: bool

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> ArtifactRef:
        return cls(**{**data, 'execution': ExecutionRef(**data['execution'])})


@dataclass(frozen=True, slots=True)
class ExecutionView:
    execution: ExecutionRef
    phase: str
    revision: int | None = None
    execution_outcome: str | None = None
    cancel_requested: bool = False
    logical: dict = field(default_factory=dict)
    coverage_status: str | None = None
    coverage: dict = field(default_factory=dict)
    deliveries: tuple[dict, ...] = ()
    artifacts: tuple[ArtifactRef, ...] = ()
    diagnostic_codes: tuple[str, ...] = ()
    activity: dict | None = None
    fulfillment: dict | None = None
    edition_identity: str | None = None
    hierarchy: dict = field(default_factory=dict)
    obligations: dict = field(default_factory=dict)
    physical: dict = field(default_factory=dict)
    timing: dict = field(default_factory=dict)
    delivery: dict = field(default_factory=dict)
    phases: dict = field(default_factory=dict)
    same_state_revision: bool | None = None
    schema: str = 'stratbox-windows.execution/1'

    def polling_snapshot(self) -> ExecutionView:
        """Ignore elapsed subsecond changes when comparing periodic observations."""
        timing = _polling_times(self.timing, 'elapsed_ns')
        if timing.get('estimate'):
            timing['estimate'] = _polling_times(timing['estimate'], 'age_ns')
        activity = self.activity
        if activity:
            activity = {
                **activity,
                **{key: [_polling_times(row, 'elapsed_ns', 'age_ns') for row in activity[key]]
                   for key in ('items', 'rows') if key in activity},
            }
        return replace(self, timing=timing, activity=activity)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> ExecutionView:
        if data.get('schema') != 'stratbox-windows.execution/1':
            raise ValueError('Unsupported execution projection schema.')
        return cls(**{**data, 'execution': ExecutionRef(**data['execution']),
                      'deliveries': tuple(data['deliveries']),
                      'artifacts': tuple(ArtifactRef.from_dict(item) for item in data['artifacts']),
                      'diagnostic_codes': tuple(data['diagnostic_codes'])})
