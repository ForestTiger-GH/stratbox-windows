from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from stratbox_windows.application.artifacts.models import ArtifactRecord
from stratbox_windows.application.artifacts.store import ArtifactStore
from stratbox_windows.application.assignments.models import AssignmentRecord
from stratbox_windows.application.assignments.store import AssignmentStore
from stratbox_windows.application.cases.models import ScenarioRunCase
from stratbox_windows.application.cases.store import ScenarioCaseStore
from stratbox_windows.application.events.models import OperationalEvent
from stratbox_windows.application.events.store import OperationalEventStore
from stratbox_windows.application.execution.port import ExecutionClient
from stratbox_windows.application.logs.models import LogRecord
from stratbox_windows.application.logs.store import LogStore


class HistoryPersistenceService:
    """Lightweight JSON persistence for recent Strategy Box history.

    The goal here is not full database-grade durability. The service stores the
    latest projections of cases, events, artifacts, logs and assignments inside
    the app-owned runtime area so the desktop surface can restore recent context
    across restarts and AppDock relaunches.
    """

    def __init__(self, runtime_dir: Path) -> None:
        self._history_dir = Path(runtime_dir).expanduser() / 'history'
        self._history_dir.mkdir(parents=True, exist_ok=True)
        self._cases_path = self._history_dir / 'cases.json'
        self._events_path = self._history_dir / 'events.json'
        self._artifacts_path = self._history_dir / 'artifacts.json'
        self._logs_path = self._history_dir / 'logs.json'
        self._assignments_path = self._history_dir / 'assignments.json'

    def load_into(
        self,
        *,
        case_store: ScenarioCaseStore,
        event_store: OperationalEventStore,
        artifact_store: ArtifactStore,
        log_store: LogStore,
        assignment_store: AssignmentStore,
    ) -> None:
        case_store.replace_all(tuple(self._decode_cases(self._load_list(self._cases_path))))
        event_store.replace_all(tuple(self._decode_events(self._load_list(self._events_path))))
        artifact_store.replace_all(tuple(self._decode_artifacts(self._load_list(self._artifacts_path))))
        log_store.replace_all(tuple(self._decode_logs(self._load_list(self._logs_path))))
        assignment_store.replace_all(tuple(self._decode_assignments(self._load_list(self._assignments_path))))

    def save_from(
        self,
        *,
        case_store: ScenarioCaseStore,
        event_store: OperationalEventStore,
        artifact_store: ArtifactStore,
        log_store: LogStore,
        assignment_store: AssignmentStore,
    ) -> None:
        self._save_list(self._cases_path, [item.to_dict() for item in case_store.all()])
        self._save_list(self._events_path, [item.to_dict() for item in event_store.all()])
        self._save_list(self._artifacts_path, [item.to_dict() for item in artifact_store.all()])
        self._save_list(self._logs_path, [item.to_dict() for item in log_store.all()])
        self._save_list(self._assignments_path, [item.to_dict() for item in assignment_store.all()])

    @staticmethod
    def reconcile_executions(*, case_store: ScenarioCaseStore, artifact_store: ArtifactStore,
                             client: ExecutionClient | None, workspace: Path | None) -> None:
        from stratbox_windows.application.scenarios.runner import (
            analytical_artifacts, execution_case_status, execution_message,
        )

        for case in case_store.all():
            interrupted = case.execution is not None and case.execution.phase == 'interrupted'
            if case.status not in {'queued', 'running'} and not interrupted:
                continue
            case.finished_at = case.finished_at or datetime.now()
            case.current_stage = ''
            recovered = None
            if case.execution and client and workspace is not None:
                try:
                    candidate = client.result(case.execution.execution)
                    if candidate and candidate.phase == 'finished' and candidate.execution == case.execution.execution:
                        recovered = candidate
                except (OSError, ValueError, RuntimeError):
                    pass
            if recovered is None:
                case.status = 'warning'
                case.message = 'Наблюдение прервано. Подтверждённый итог недоступен.'
                if case.execution and case.execution.phase != 'finished':
                    case.execution = replace(
                        case.execution, phase='interrupted',
                        timing={key: value for key, value in case.execution.timing.items() if key != 'estimate'},
                        activity=None,
                    )
                for step in case.steps:
                    if step.status == 'running':
                        step.status, step.message, step.finished_at = 'interrupted', case.message, case.finished_at
                continue
            case.execution = recovered
            step_status = execution_case_status(recovered)
            case.status = step_status
            case.message = execution_message(recovered)
            artifacts = analytical_artifacts(case, workspace, recovered)
            existing = {item.delivery for item in artifact_store.by_case(case.case_id)}
            artifact_store.extend([item for item in artifacts if item.delivery not in existing])
            recovered_outputs = tuple(item.path for item in artifacts)
            case.outputs = tuple(dict.fromkeys((*case.outputs, *recovered_outputs)))
            for step in case.steps:
                if step.status in {'running', 'interrupted'}:
                    step.status, step.message, step.finished_at = step_status, case.message, case.finished_at
                    step.outputs = recovered_outputs
            if case.status == 'success' and any(step.status in {'pending', 'failed', 'warning'} for step in case.steps):
                case.status = 'warning'
                case.message = 'Сценарий восстановлен с замечаниями. Проверьте итоги шагов.'

    def _load_list(self, path: Path) -> list[dict[str, Any]]:
        if not path.exists():
            return []
        try:
            payload = json.loads(path.read_text(encoding='utf-8'))
        except Exception:
            return []
        if not isinstance(payload, list):
            return []
        return [item for item in payload if isinstance(item, dict)]

    def _save_list(self, path: Path, payload: list[dict[str, Any]]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as stream:
                temporary = Path(stream.name)
                json.dump(payload, stream, ensure_ascii=False, indent=2)
            temporary.replace(path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    @staticmethod
    def _decode_cases(items: list[dict[str, Any]]) -> list[ScenarioRunCase]:
        records: list[ScenarioRunCase] = []
        for item in items:
            try:
                records.append(ScenarioRunCase.from_dict(item))
            except Exception:
                continue
        return records

    @staticmethod
    def _decode_events(items: list[dict[str, Any]]) -> list[OperationalEvent]:
        records: list[OperationalEvent] = []
        for item in items:
            try:
                records.append(OperationalEvent.from_dict(item))
            except Exception:
                continue
        return records

    @staticmethod
    def _decode_artifacts(items: list[dict[str, Any]]) -> list[ArtifactRecord]:
        records: list[ArtifactRecord] = []
        for item in items:
            try:
                records.append(ArtifactRecord.from_dict(item))
            except Exception:
                continue
        return records

    @staticmethod
    def _decode_logs(items: list[dict[str, Any]]) -> list[LogRecord]:
        records: list[LogRecord] = []
        for item in items:
            try:
                records.append(LogRecord.from_dict(item))
            except Exception:
                continue
        return records

    @staticmethod
    def _decode_assignments(items: list[dict[str, Any]]) -> list[AssignmentRecord]:
        records: list[AssignmentRecord] = []
        for item in items:
            try:
                records.append(AssignmentRecord.from_dict(item))
            except Exception:
                continue
        return records
