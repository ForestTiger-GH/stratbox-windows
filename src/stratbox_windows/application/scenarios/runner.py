from __future__ import annotations

from datetime import datetime
from pathlib import Path
from time import sleep
from typing import Any, Callable

from stratbox_windows.application.artifacts.models import ArtifactRecord
from stratbox_windows.application.cases.models import ScenarioRunCase, ScenarioStepRun
from stratbox_windows.application.events.models import OperationalEvent
from stratbox_windows.application.execution.models import ExecutionView
from stratbox_windows.application.execution.port import ExecutionClient
from stratbox_windows.application.logs.models import LogRecord
from stratbox_windows.application.operations.catalog.models import OperationRegistry, OperationSpec
from stratbox_windows.application.operations.execution.analytical import analytical_request
from stratbox_windows.application.operations.execution.requests import OperationResult
from stratbox_windows.application.operations.execution.runner import run_operation
from stratbox_windows.runtime.context import AppContext
from .models import ScenarioSpec

CaseUpdated = Callable[[ScenarioRunCase], None]
EventEmitted = Callable[[OperationalEvent], None]
ArtifactEmitted = Callable[[list[ArtifactRecord]], None]
LogEmitted = Callable[[LogRecord], None]


def _build_step_params(*, scenario_params: dict[str, Any], step) -> dict[str, Any]:
    """Build operation params for one scenario step.

    Atomic scenarios pass scenario params through as-is. Composite scenarios may
    expose their own user-facing params and map them to operation-specific names.
    Step overrides always win.
    """
    if step.params_map:
        resolved: dict[str, Any] = {}
        for source_key, target_key in step.params_map.items():
            if source_key in scenario_params:
                resolved[target_key] = scenario_params[source_key]
    else:
        resolved = dict(scenario_params)
    resolved.update(step.params_override)
    return resolved


def build_case_for_scenario(*, scenario: ScenarioSpec, context: AppContext, params: dict[str, Any]) -> ScenarioRunCase:
    steps = [
        ScenarioStepRun(step_id=step.id, operation_id=step.operation_id, title=step.title)
        for step in sorted(scenario.steps, key=lambda item: item.order)
    ]
    return ScenarioRunCase.create(
        scenario_id=scenario.id,
        scenario_title=scenario.title,
        params=dict(params),
        author_id=context.user_id,
        author_label=context.account_name or 'Пользователь',
        steps=steps,
    )


def analytical_artifacts(case: ScenarioRunCase, workspace: Path, view: ExecutionView) -> list[ArtifactRecord]:
    execution = view.execution
    output = workspace / execution.output_scope / execution.action_id / execution.run_id
    return [ArtifactRecord.from_path(str(output / ref.name), scenario_id=case.scenario_id,
              case_id=case.case_id, operation_id=execution.action_id, author_id=case.author_id,
              author_label=case.author_label, delivery=ref)
            for ref in sorted(view.artifacts, key=lambda item: not item.primary)]


def execution_case_status(view: ExecutionView) -> str:
    return {'succeeded': 'success', 'partial': 'warning', 'unknown': 'warning',
            'cancelled': 'cancelled'}.get(view.execution_outcome, 'failed')


def execution_message(view: ExecutionView) -> str:
    outcome = {'succeeded': 'Расчёт завершён.', 'partial': 'Расчёт завершён с частичным результатом.',
               'cancelled': 'Выполнение отменено.', 'unknown': 'Итог исполнения требует сверки.'}.get(
                   view.execution_outcome, 'Выполнение завершилось с ошибкой.')
    coverage = {'complete': 'полное', 'partial': 'частичное', 'unknown': 'неизвестно',
                'none': 'отсутствует', 'not_applicable': 'не применяется'}.get(view.coverage_status, 'недоступно')
    diagnostic = ', '.join(view.diagnostic_codes)
    message = f'{outcome} Покрытие: {coverage}. Подтверждённых файлов: {len(view.artifacts)}.'
    return f'{message} {diagnostic}' if diagnostic else message


def _run_analytical(operation: OperationSpec, *, context: AppContext, params: dict,
                    case: ScenarioRunCase, client: ExecutionClient | None,
                    cancelled: Callable[[], bool], update: CaseUpdated) -> OperationResult:
    workspace = context.workspace_root_path
    if client is None or workspace is None or not context.workspace_status.available:
        return OperationResult(False, 'Выберите доступную рабочую область.')
    try:
        request = analytical_request(operation, params, workspace)
        preflight = client.preflight(request)
        if not preflight['admissible']:
            return OperationResult(False, ', '.join(preflight['diagnostic_codes']) or 'Запрос не прошёл проверку.')
        if cancelled():
            return OperationResult(False, 'Выполнение отменено.', details={'status': 'cancelled'})
        execution = client.submit(request, case_id=case.case_id)
    except (OSError, ValueError) as error:
        return OperationResult(False, str(error))
    case.execution = ExecutionView(execution, 'starting')
    update(case)
    cancellation_sent = False
    while True:
        if cancelled() and not cancellation_sent:
            client.cancel(execution)
            cancellation_sent = True
        final = client.result(execution)
        if final is not None:
            break
        case.execution = client.progress(execution)
        case.current_stage = ('Отмена запрошена' if case.execution.cancel_requested else
                              'Подтверждение результата' if case.execution.phase in {'finishing', 'finished'} else
                              operation.title)
        update(case)
        sleep(0.25)
    case.execution = final
    status = execution_case_status(final)
    return OperationResult(status in {'success', 'warning'}, execution_message(final),
                           details={'status': status})


def run_scenario(
    *,
    scenario: ScenarioSpec,
    operation_registry: OperationRegistry,
    context: AppContext,
    params: dict[str, Any],
    case: ScenarioRunCase,
    on_case_updated: CaseUpdated,
    on_event: EventEmitted,
    on_artifacts: ArtifactEmitted,
    on_log: LogEmitted,
    execution_client: ExecutionClient | None = None,
    cancelled: Callable[[], bool] = lambda: False,
) -> ScenarioRunCase:
    case.status = 'running'
    case.started_at = datetime.now()
    case.current_stage = 'Подготовка сценария'
    on_case_updated(case)
    on_event(OperationalEvent.create(
        kind='case_started',
        status='running',
        title=f'{scenario.title} запущен',
        body=f'Параметры: {case.short_params_text()}',
        actor_kind='user',
        author_id=case.author_id,
        author_label=case.author_label,
        case_id=case.case_id,
        scenario_id=scenario.id,
    ))

    all_outputs: list[str] = []
    step_specs = {step.id: step for step in scenario.steps}
    for step_run in case.steps:
        if cancelled():
            case.status = 'cancelled'
            case.message = 'Выполнение отменено.'
            break
        step_spec = step_specs[step_run.step_id]
        operation = operation_registry.get(step_run.operation_id)
        step_run.status = 'running'
        step_run.started_at = datetime.now()
        case.current_stage = step_run.title
        on_case_updated(case)
        on_event(OperationalEvent.create(
            kind='step_started',
            status='running',
            title=step_run.title,
            body='Шаг сценария принят в обработку.',
            actor_kind='system',
            case_id=case.case_id,
            scenario_id=scenario.id,
            operation_id=operation.id,
        ))
        step_params = _build_step_params(scenario_params=params, step=step_spec)
        if operation.analytical_task_id is not None:
            result = _run_analytical(operation, context=context, params=step_params, case=case,
                                     client=execution_client, cancelled=cancelled, update=on_case_updated)
        else:
            result = run_operation(operation, context=context, params=step_params,
                                   scenario_id=scenario.id, case_id=case.case_id, step_id=step_run.step_id)
        step_run.finished_at = datetime.now()
        step_run.outputs = result.outputs
        step_run.message = result.message
        step_run.log_path = str(result.details.get('operation_log') or '') or None
        status = result.details.get('status', 'success' if result.ok else 'failed')
        step_run.status = status
        if step_run.log_path:
            on_log(LogRecord.create(
                title=f'Лог: {step_run.title}',
                path=step_run.log_path,
                case_id=case.case_id,
                scenario_id=scenario.id,
                operation_id=operation.id,
                step_id=step_run.step_id,
                status=('success' if result.ok else 'error'),
            ))
        artifacts = [
            ArtifactRecord.from_path(
                output,
                scenario_id=scenario.id,
                case_id=case.case_id,
                operation_id=operation.id,
                author_id=case.author_id,
                author_label=case.author_label,
            )
            for output in result.outputs
        ]
        if operation.analytical_task_id is not None and context.workspace_root_path and case.execution:
            artifacts.extend(analytical_artifacts(case, context.workspace_root_path, case.execution))
        if artifacts:
            on_artifacts(artifacts)
        step_run.outputs = tuple(artifact.path for artifact in artifacts)
        all_outputs.extend(step_run.outputs)
        on_event(OperationalEvent.create(
            kind='step_failed' if status == 'failed' else 'step_completed',
            status={'failed': 'error', 'cancelled': 'warning'}.get(status, status),
            title=step_run.title,
            body=result.message,
            actor_kind='system',
            case_id=case.case_id,
            scenario_id=scenario.id,
            operation_id=operation.id,
            artifact_ids=tuple(artifact.artifact_id for artifact in artifacts),
        ))
        on_case_updated(case)
        if status == 'cancelled' or status == 'failed' and scenario.error_policy == 'fail_fast':
            case.status = status
            case.message = result.message
            break

    case.outputs = tuple(all_outputs)
    case.finished_at = datetime.now()
    if case.status in {'failed', 'cancelled'}:
        event_kind = 'case_failed' if case.status == 'failed' else 'case_completed'
        event_status = 'error' if case.status == 'failed' else 'warning'
        event_title = scenario.title
    elif any(step.status in {'failed', 'warning'} for step in case.steps):
        case.status = 'warning'
        case.message = execution_message(case.execution) if case.execution else 'Сценарий завершён с замечаниями.'
        event_kind, event_status, event_title = 'case_completed', 'warning', scenario.title
    else:
        case.status = 'success'
        case.message = execution_message(case.execution) if case.execution else 'Сценарий завершён.'
        event_kind = 'case_completed'
        event_status = 'success'
        event_title = f'{scenario.title} завершён'
    case.current_stage = ''
    on_event(OperationalEvent.create(
        kind=event_kind,
        status=event_status,
        title=event_title,
        body=case.message,
        actor_kind='system',
        author_id=case.author_id,
        author_label=case.author_label,
        case_id=case.case_id,
        scenario_id=scenario.id,
    ))
    on_case_updated(case)
    return case
