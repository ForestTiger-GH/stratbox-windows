"""Local execution ownership through the public Strategy Box SDK."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from hashlib import sha256
from pathlib import Path
from threading import Lock, RLock

from stratbox.sdk import LocalProfile
from stratbox.sdk.analytical import AnalyticalTaskHandle, AnalyticalWorkspace
from stratbox.sdk.analytical.machine import (
    analytical_progress_view, analytical_result_view, analytical_task_catalog,
)
from stratbox.sdk.machine import progress_view, result_view

from stratbox_windows.application.execution.models import (
    ActionRequest, ArtifactRef, ExecutionRef, ExecutionView, RunKind,
)


@dataclass(slots=True)
class _ActiveRun:
    execution: ExecutionRef
    handle: object
    lock: Lock = field(default_factory=Lock)


def _progress_projection(execution: ExecutionRef, data: dict) -> ExecutionView:
    if (data['schema'] != 'stratbox.progress/2' or data['run_id'] != execution.run_id
            or data['action_id'] != execution.action_id or data['run_kind'] != execution.run_kind):
        raise ValueError('Unexpected execution progress projection.')
    logical, outcome, obligations = data['logical'], data['outcome'], data.get('obligations', {})
    return ExecutionView(
        execution=execution,
        phase=outcome['phase'],
        revision=logical['revision'],
        execution_outcome=outcome.get('state'),
        cancel_requested=outcome.get('cancellation_requested', False),
        logical=logical,
        coverage_status=obligations.get('coverage_status', data.get('coverage_status')),
        coverage=obligations.get('coverage', data.get('coverage', {})),
        fulfillment=data.get('fulfillment'),
        hierarchy=data.get('hierarchy', {}),
        obligations=obligations,
        physical=data.get('physical', {}),
        activity=data.get('activity'),
        timing=data.get('timing', {}),
        delivery=data.get('delivery', {}),
        phases=data.get('phases', {}),
        same_state_revision=data.get('same_state_revision'),
    )


class LocalExecutionClient:
    def __init__(self, workspace_root: Path, *, providers: dict | None = None):
        self.root = Path(workspace_root).resolve(strict=True)
        if not self.root.is_dir():
            raise NotADirectoryError(self.root)
        self.workspace_id = sha256(str(self.root).encode()).hexdigest()
        self._profile_root = self._local_path('.stratbox-desktop')
        self._providers = dict(providers or {})
        self._profile: LocalProfile | None = None
        self._lock = RLock()
        self._shutdown_lock = Lock()
        self._runs: dict[ExecutionRef, _ActiveRun] = {}
        self._results: dict[ExecutionRef, ExecutionView] = {}
        self._cases: dict[str, ExecutionRef] = {}
        self._closed = False

    def _local_path(self, entry: str | Path) -> Path:
        candidate = Path(entry).expanduser()
        if not candidate.is_absolute():
            candidate = self.root / candidate
        resolved = candidate.resolve()
        if not resolved.is_relative_to(self.root):
            raise ValueError('Выберите путь внутри текущей рабочей области.')
        return resolved

    @property
    def _box(self):
        if self._closed:
            raise RuntimeError('Execution client is closed.')
        if self._profile is None:
            root = self._profile_root / 'actions'
            self._profile = LocalProfile(root / 'state', artifact_root=root / 'retained',
                                         dataset_root=root / 'datasets', file_locations=(),
                                         providers=self._providers)
        return self._profile.box

    def _workspace(self, scope: str, *, mode: str = 'update') -> AnalyticalWorkspace:
        return AnalyticalWorkspace(self._profile_root / 'analytical', mode=mode,
                                   output_root=self._local_path(scope), providers=self._providers)

    def discover(self, run_kind: RunKind, *, offset: int = 0, limit: int = 25) -> dict:
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError('Invalid discovery page.')
        with self._lock:
            if run_kind == 'action':
                page = self._box.discover(offset=offset, limit=limit)
                items = [{'id': entry['id'], 'kind': entry['kind'], 'summary': entry['summary'][:500]}
                         for entry in page.entries]
                return {'items': items, 'total': page.total, 'next_offset': page.next_offset}
            if run_kind != 'analytical_task':
                raise ValueError('Unknown run kind.')
            tasks = analytical_task_catalog()
            stop = min(offset + limit, len(tasks))
            return {'items': list(tasks[offset:stop]), 'total': len(tasks),
                    'next_offset': stop if stop < len(tasks) else None}

    def describe(self, run_kind: RunKind, action_id: str) -> dict:
        with self._lock:
            if run_kind == 'action':
                return self._box.describe(action_id, max_bytes=65536)
            if run_kind != 'analytical_task':
                raise ValueError('Unknown run kind.')
            for task in analytical_task_catalog():
                if task['id'] == action_id:
                    return task
        raise ValueError('Unknown analytical task.')

    def _checked_analytical(self, request: ActionRequest) -> tuple[str, dict]:
        contract = self.describe(request.run_kind, request.action_id)
        if request.mode not in contract['modes'] or request.inputs or request.target or request.outputs:
            raise ValueError('Invalid analytical request.')
        if request.output_scope is None:
            raise ValueError('Каталог результата не задан.')
        output = self._local_path(request.output_scope)
        if output.is_relative_to(self._profile_root) or output.exists() and not output.is_dir():
            raise ValueError('Выберите каталог для результатов в рабочей области.')
        parameters = dict(request.parameters)
        definitions = contract['parameters']
        if parameters.keys() - definitions.keys():
            raise ValueError('Unknown analytical parameter.')
        if any(field.get('required') and not parameters.get(key) for key, field in definitions.items()):
            raise ValueError('Заполните обязательные параметры.')
        for key, value in parameters.items():
            field = definitions[key]
            if field['type'] == 'boolean' and type(value) is not bool:
                raise ValueError(f'{key} must be a boolean.')
            if field['type'] == 'date' and value is not None:
                if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
                    raise ValueError(f'{key} must use YYYY-MM-DD.')
            if field['type'] == 'local_catalog':
                directory = self._local_path(value)
                if not directory.is_dir() or directory.is_relative_to(self._profile_root):
                    raise ValueError('Выберите каталог исходных данных в рабочей области.')
                parameters[key] = directory
            if 'choices' in field and value not in field['choices']:
                raise ValueError(f'Invalid value for {key}.')
            if field['type'] == 'string_list' and value is not None and (
                    not isinstance(value, (tuple, list)) or not all(isinstance(item, str) and item for item in value)
                    or len(value) > 1000 or len(set(value)) != len(value)):
                raise ValueError(f'{key} must contain distinct nonempty names.')
        if request.action_id == 'escrow_history':
            self._check_escrow(request.mode, parameters)
        elif request.action_id == 'regional_mart' and parameters['date_from'] > parameters['date_to']:
            raise ValueError('Конец периода предшествует началу.')
        return output.relative_to(self.root).as_posix(), parameters

    def _check_escrow(self, mode: str, parameters: dict) -> None:
        first, last = parameters.get('date_from'), parameters.get('date_to')
        boundaries = (date.fromisoformat(first) if first else None, date.fromisoformat(last) if last else None)
        if all(boundaries) and boundaries[0] > boundaries[1]:
            raise ValueError('Конец периода предшествует началу.')
        for issue in parameters.get('issues', ()):
            parsed = date.fromisoformat(issue)
            if parsed.isoformat() != issue:
                raise ValueError('Даты выпусков должны быть в формате ГГГГ-ММ-ДД.')
            if (boundaries[0] and parsed < boundaries[0]) or (boundaries[1] and parsed > boundaries[1]):
                raise ValueError('Дата выпуска выходит за пределы периода.')
        if parameters.get('regions_mode') == 'custom' and not parameters.get('custom_regions'):
            raise ValueError('Укажите регионы.')
        source_inputs = parameters.get('source_inputs')
        if source_inputs is not None:
            if mode not in {'offline', 'rebuild'} or not isinstance(source_inputs, dict) or set(source_inputs) != {'index'}:
                raise ValueError('Выберите один HTML-указатель для офлайн-сборки.')
            index = self._local_path(source_inputs['index'])
            if index.suffix.lower() not in {'.htm', '.html'} or not index.is_file() or index.is_relative_to(self._profile_root):
                raise ValueError('Укажите сохранённый HTML-указатель в рабочей области.')
            parameters['source_inputs'] = {'index': index}
        originals = parameters.get('original_inputs')
        if originals is None:
            return
        if mode not in {'offline', 'rebuild'} or not isinstance(originals, dict) or len(originals) > 1000:
            raise ValueError('Локальные выпуски доступны для офлайн-сборки.')
        verified = {}
        for issue, source in originals.items():
            normalized = date.fromisoformat(issue).isoformat()
            source = self._local_path(source)
            if normalized in verified or not source.is_file() or source.suffix.lower() != '.xlsx':
                raise ValueError('Для каждого выпуска нужен отдельный XLSX-файл в рабочей области.')
            if source.is_relative_to(self._profile_root):
                raise ValueError('Выберите исходник вне служебного каталога.')
            verified[normalized] = source
        parameters['original_inputs'] = verified

    @staticmethod
    def _action_arguments(request: ActionRequest) -> dict:
        if request.mode != 'update' or request.output_scope is not None:
            raise ValueError('Action requests use the direct execution profile.')
        return {'inputs': request.inputs, 'parameters': request.parameters,
                'target': request.target, 'outputs': request.outputs}

    def preflight(self, request: ActionRequest) -> dict:
        with self._lock:
            if self._closed:
                raise RuntimeError('Execution client is closed.')
            if request.run_kind == 'analytical_task':
                self._checked_analytical(request)
                return {'admissible': True, 'scope': 'analytical_request', 'diagnostic_codes': []}
            if request.run_kind != 'action':
                raise ValueError('Unknown run kind.')
            report = self._box.preflight(request.action_id, **self._action_arguments(request))
            return {'admissible': report.admissible, 'scope': 'action_plan',
                    'diagnostic_codes': [item.code for item in report.diagnostics]}

    def submit(self, request: ActionRequest, *, case_id: str | None = None) -> ExecutionRef:
        with self._lock:
            if self._closed:
                raise RuntimeError('Execution client is closed.')
            if case_id is not None and case_id in self._cases:
                raise ValueError('This case already has an execution.')
            if request.run_kind == 'analytical_task':
                scope, parameters = self._checked_analytical(request)
                handle = self._workspace(scope, mode=request.mode).submit(request.action_id, **parameters)
            elif request.run_kind == 'action':
                scope = None
                handle = self._box.submit(request.action_id, **self._action_arguments(request))
            else:
                raise ValueError('Unknown run kind.')
            execution = ExecutionRef(self.workspace_id, request.run_kind, request.action_id, handle.run_id, scope)
            self._runs[execution] = _ActiveRun(execution, handle)
            if case_id is not None:
                self._cases[case_id] = execution
            return execution

    def _check_workspace(self, execution: ExecutionRef) -> None:
        if execution.workspace_id != self.workspace_id:
            raise ValueError('Результат относится к другой рабочей области.')

    def progress(self, execution: ExecutionRef) -> ExecutionView:
        self._check_workspace(execution)
        with self._lock:
            final = self._results.get(execution)
            if final is not None:
                return final
            active = self._runs[execution]
        with active.lock:
            with self._lock:
                final = self._results.get(execution)
            return final if final is not None else self._snapshot(active)

    @staticmethod
    def _snapshot(active: _ActiveRun) -> ExecutionView:
        handle = active.handle
        if isinstance(handle, AnalyticalTaskHandle):
            data = analytical_progress_view(handle.progress(), limit=20)
        else:
            data = progress_view(handle, limit=20)
        return _progress_projection(active.execution, data)

    def cancel(self, execution: ExecutionRef) -> bool:
        self._check_workspace(execution)
        with self._lock:
            active = self._runs.get(execution)
        return bool(active and not active.handle.done() and active.handle.cancel())

    def _analytical_view(self, execution: ExecutionRef, raw) -> ExecutionView:
        data = analytical_result_view(raw, limit=50, max_bytes=131072)
        if data['run_id'] != execution.run_id or data['action_id'] != execution.action_id:
            raise ValueError('Unexpected analytical result projection.')
        progress = data.get('progress')
        summary = _progress_projection(execution, progress) if progress else ExecutionView(execution, 'finished')
        artifacts = tuple(ArtifactRef(execution, row['name'], row['sha256'], row['size'], row['role'], row['primary'])
                          for row in data['deliveries'] if row.get('available') is True)
        return replace(summary, phase='finished', execution_outcome=data['execution_outcome'],
                       cancel_requested=summary.cancel_requested or data['execution_outcome'] == 'cancelled',
                       coverage_status=data['coverage_status'], coverage=data['coverage'],
                       deliveries=tuple(data['deliveries']), artifacts=artifacts,
                       diagnostic_codes=tuple(data['diagnostic_codes']),
                       fulfillment=data['fulfillment'], edition_identity=data['edition_identity'])

    def result(self, execution: ExecutionRef) -> ExecutionView | None:
        return self._result(execution, wait=False)

    def _result(self, execution: ExecutionRef, *, wait: bool) -> ExecutionView | None:
        self._check_workspace(execution)
        with self._lock:
            final = self._results.get(execution)
            if final is not None:
                return final
            active = self._runs.get(execution)
        if active is None:
            return self.reopen(execution)
        handle = active.handle
        if not wait and not handle.done():
            return None
        with active.lock:
            with self._lock:
                final = self._results.get(execution)
            if final is not None:
                return final
            try:
                raw = handle.result()
            except Exception as error:
                final = ExecutionView(execution, 'finished', execution_outcome='failed',
                                      diagnostic_codes=(getattr(error, 'code', type(error).__name__),))
            else:
                if isinstance(handle, AnalyticalTaskHandle):
                    final = self._analytical_view(execution, raw)
                else:
                    with raw:
                        summary = self._snapshot(active)
                        data = result_view(raw, limit=20)
                        final = replace(summary, phase='finished', execution_outcome=data['outcome'],
                                        diagnostic_codes=raw.diagnostic_codes)
            with self._lock:
                self._results[execution] = final
                del self._runs[execution]
            return final

    def reopen(self, execution: ExecutionRef) -> ExecutionView:
        self._check_workspace(execution)
        with self._lock:
            final = self._results.get(execution)
            if final is not None:
                return final
            if execution in self._runs:
                raise RuntimeError('The execution is still owned by an active handle.')
            if execution.run_kind != 'analytical_task' or execution.output_scope is None:
                raise FileNotFoundError('No recoverable direct action projection.')
            result = self._workspace(execution.output_scope).open_result(execution.action_id, execution.run_id)
            final = self._analytical_view(execution, result)
            self._results[execution] = final
            return final

    def _artifact_path(self, artifact: ArtifactRef) -> Path:
        execution = artifact.execution
        view = self.result(execution)
        if view is None or artifact not in view.artifacts or execution.output_scope is None:
            raise FileNotFoundError('Доставка файла не подтверждена.')
        output = self._local_path(execution.output_scope) / execution.action_id / execution.run_id
        expected = output / artifact.name
        resolved = self._local_path(expected)
        if resolved != expected or not resolved.is_relative_to(output) or not resolved.is_file():
            raise FileNotFoundError('Файл недоступен в исходном каталоге доставки.')
        return resolved

    @staticmethod
    def _verify(stream, artifact: ArtifactRef, *, keep_bytes: bool) -> bytes:
        digest, remaining = sha256(), artifact.size
        content = bytearray() if keep_bytes else None
        while remaining:
            block = stream.read(min(remaining, 1024**2))
            if not block:
                break
            digest.update(block)
            remaining -= len(block)
            if content is not None:
                content.extend(block)
        if remaining or stream.read(1) or digest.hexdigest() != artifact.sha256:
            raise ValueError('Содержимое файла изменилось после подтверждения доставки.')
        return bytes(content) if content is not None else b''

    def artifact_path(self, artifact: ArtifactRef) -> Path:
        """Verify a delivery immediately before handing it to the desktop host."""
        path = self._artifact_path(artifact)
        with path.open('rb') as stream:
            self._verify(stream, artifact, keep_bytes=False)
        return path

    def read_artifact(self, artifact: ArtifactRef, *, max_bytes: int = 16 * 1024**2) -> bytes:
        if type(max_bytes) is not int or max_bytes < 0 or artifact.size < 0 or artifact.size > max_bytes:
            raise ValueError('Artifact exceeds the read limit.')
        with self._artifact_path(artifact).open('rb') as stream:
            return self._verify(stream, artifact, keep_bytes=True)

    def close(self, *, cancel: bool = True) -> None:
        with self._shutdown_lock:
            with self._lock:
                self._closed = True
                active = tuple(self._runs.values())
            try:
                if cancel:
                    for run in active:
                        run.handle.cancel()
                for run in active:
                    self._result(run.execution, wait=True)
            finally:
                with self._lock:
                    profile, self._profile = self._profile, None
                if profile is not None:
                    profile.close(cancel=cancel)
