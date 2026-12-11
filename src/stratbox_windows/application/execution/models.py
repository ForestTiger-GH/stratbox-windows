"""Versioned DTOs shared by execution clients and application views."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

RunKind = Literal['action', 'analytical_task']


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
    schema: str = 'stratbox-windows.execution/1'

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
