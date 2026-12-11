"""Bounded case history for an already authorized workspace reader."""

from __future__ import annotations

from collections.abc import Collection

from stratbox_windows.application.artifacts.store import ArtifactStore
from stratbox_windows.application.cases.store import ScenarioCaseStore
from stratbox_windows.application.events.store import OperationalEventStore


def build_ai_history_snapshot(*, case_store: ScenarioCaseStore, event_store: OperationalEventStore,
                              artifact_store: ArtifactStore, visible_case_ids: Collection[str],
                              offset: int = 0, limit: int = 25) -> dict:
    """Project only permitted case identities and confirmed references.

    The calling surface supplies case identities from its own access check.
    The projection contains no local paths or free-text event payloads.
    """
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('Invalid history page.')
    allowed = frozenset(visible_case_ids)
    cases = [case for case in reversed(case_store.all()) if case.case_id in allowed]
    selected = cases[offset:offset + limit]
    selected_ids = {case.case_id for case in selected}
    next_offset = offset + len(selected)
    return {
        'schema': 'stratbox-windows.case-history/1',
        'total_cases': len(cases), 'next_offset': next_offset if next_offset < len(cases) else None,
        'cases': [{
            'case_id': case.case_id,
            'scenario_id': case.scenario_id,
            'status': case.status,
            'created_at': case.created_at.isoformat(),
            'execution': ({'run_id': case.execution.execution.run_id,
                           'run_kind': case.execution.execution.run_kind,
                           'action_id': case.execution.execution.action_id,
                           'phase': case.execution.phase,
                           'outcome': case.execution.execution_outcome,
                           'coverage_status': case.execution.coverage_status,
                           'diagnostic_codes': list(case.execution.diagnostic_codes)} if case.execution else None),
        } for case in selected],
        'events': [{
            'event_id': event.event_id, 'kind': event.kind, 'status': event.status,
            'case_id': event.case_id, 'created_at': event.created_at.isoformat(),
        } for event in [row for row in event_store.all() if row.case_id in selected_ids][:limit * 10]],
        'artifacts': [{
            'artifact_id': artifact.artifact_id, 'name': artifact.delivery.name, 'case_id': artifact.case_id,
            'role': artifact.delivery.role, 'sha256': artifact.delivery.sha256, 'size': artifact.delivery.size,
        } for artifact in [row for row in artifact_store.all()
                            if row.case_id in selected_ids and row.delivery is not None][:limit * 10]],
    }
