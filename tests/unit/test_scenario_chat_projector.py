from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

from stratbox_windows.application.cases.models import ScenarioRunCase
from stratbox_windows.application.events.models import OperationalEvent
from stratbox_windows.application.execution.models import ExecutionRef, ExecutionView
from stratbox_windows.presentation.common.scenario_chat.execution import execution_details, execution_summary
from stratbox_windows.presentation.common.scenario_chat.projector import project_case, project_event


class _EmptyArtifactStore:
    def by_case(self, case_id: str):
        return ()


def test_project_case_uses_author_for_outgoing_side_and_created_at_sort_key() -> None:
    created_at = datetime(2026, 1, 1, 10, 0)
    case = ScenarioRunCase(
        case_id='case-1',
        scenario_id='scenario',
        scenario_title='Обновить данные',
        params={'scope': 'all'},
        status='success',
        created_at=created_at,
        author_id='user-1',
        author_label='Дима',
        started_at=created_at + timedelta(minutes=1),
        finished_at=created_at + timedelta(minutes=3),
        message='Готово',
    )

    message = project_case(case, _EmptyArtifactStore(), current_user_id='user-1')

    assert message.placement == 'outgoing'
    assert message.avatar_text == 'Д'
    assert message.avatar_palette_key == 'user:user-1'
    assert message.sort_key == created_at.isoformat()


def test_project_event_keeps_system_message_incoming_even_with_current_user_author() -> None:
    event = OperationalEvent.create(
        event_id='evt-1',
        kind='system_notice',
        status='info',
        title='Готово',
        body='Рабочая поверхность готова',
        actor_kind='system',
        author_id='user-1',
        author_label='Дима',
    )

    message = project_event(event, current_user_id='user-1')

    assert message.placement == 'incoming'
    assert message.avatar_text == 'SB'
    assert message.avatar_palette_key == 'system'


def test_project_event_puts_foreign_user_message_on_incoming_side() -> None:
    event = OperationalEvent.create(
        event_id='evt-2',
        kind='assignment_notice',
        status='info',
        title='Поручение обновлено',
        body='Нужно проверить выгрузку',
        actor_kind='user',
        author_id='user-2',
        author_label='Анна',
    )

    message = project_event(event, current_user_id='user-1')

    assert message.placement == 'incoming'
    assert message.avatar_text == 'А'
    assert message.avatar_palette_key == 'user:user-2'


def test_execution_projection_keeps_open_work_distinct_from_confirmed_coverage_and_delivery() -> None:
    ref = ExecutionRef('workspace', 'analytical_task', 'escrow_history', 'run-1', 'exports')
    view = ExecutionView(
        ref, 'finishing', logical={'known': 40, 'completed': 40, 'total_status': 'open'},
        coverage={'originals': {'known': 24, 'expected': 24, 'processed': 18, 'pending': 6}},
        delivery={'confirmed': 1, 'initiated': 1},
        timing={'elapsed_ns': 7_000_000_000},
    )
    case = ScenarioRunCase.create(scenario_id='scenario', scenario_title='Эскроу', params={},
                                 author_id='author', author_label='Author', steps=[])
    case.status = 'running'
    case.execution = view
    active = project_case(case, _EmptyArtifactStore())
    assert 'Подтверждается результат' in active.stage_label
    assert 'известно 40, состав открыт' in active.stage_label
    assert 'обработано 18, из 24' in ' '.join(execution_details(view))
    assert view.polling_snapshot() == replace(view, timing={'elapsed_ns': 7_900_000_000}).polling_snapshot()

    record = {'scope_id': 'history', 'rule_id': 'originals', 'phase': 'publication', 'status': 'partial',
              'basis_identity': 'basis', 'counts': {'required': 24, 'satisfied': 18, 'missing': 2, 'not_observed': 4}}
    case.execution = replace(
        view, phase='finished', coverage_status='partial', execution_outcome='partial',
        delivery={'confirmed': 1, 'unknown': 1}, fulfillment={'records': [record]})
    case.status = 'warning'
    case.message = 'Расчёт завершён с частичным результатом.'
    final = project_case(case, _EmptyArtifactStore())
    assert 'Итог покрытия — частичное' in final.summary
    assert 'Доставка — подтверждено 1, требует сверки 1' in final.summary
    assert 'подтверждённо отсутствует 2, без наблюдения 4' in ' '.join(execution_details(case.execution))
    assert 'Частичный результат' in execution_summary(case.execution)


def test_case_panel_poll_keeps_selected_step_and_switches_bar_after_horizon_closes(monkeypatch) -> None:
    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtWidgets import QApplication

    from stratbox_windows.adapters.desktop_host.services import PlatformServices
    from stratbox_windows.application.artifacts.store import ArtifactStore
    from stratbox_windows.application.cases.models import ScenarioStepRun
    from stratbox_windows.application.cases.store import ScenarioCaseStore
    from stratbox_windows.application.events.store import OperationalEventStore
    from stratbox_windows.application.logs.store import LogStore
    from stratbox_windows.presentation.qt_desktop.panels.case_panel import CasePanel

    app = QApplication.instance() or QApplication([])
    steps = [ScenarioStepRun('step-1', 'operation-1', 'Первый'),
             ScenarioStepRun('step-2', 'operation-2', 'Второй')]
    ref = ExecutionRef('workspace', 'action', 'cascade.demo', 'run-1')
    case = ScenarioRunCase.create(scenario_id='scenario', scenario_title='Сценарий', params={},
                                 author_id='author', author_label='Author', steps=steps)
    case.status = 'running'
    case.execution = ExecutionView(ref, 'running', logical={'known': 5, 'completed': 2, 'total_status': 'open'})
    store = ScenarioCaseStore()
    store.upsert(case)
    panel = CasePanel(case_store=store, artifact_store=ArtifactStore(), event_store=OperationalEventStore(),
                      log_store=LogStore(), platform=PlatformServices())
    try:
        panel.set_case_id(case.case_id)
        panel.steps.setCurrentRow(1)
        selected = panel.steps.currentItem()
        assert panel.progress_bar.maximum() == 0
        case.execution = replace(case.execution, phase='finishing',
                                 logical={'known': 5, 'completed': 5, 'total_status': 'exact'})
        panel.refresh_progress(case)
        assert panel.progress_bar.maximum() == panel.progress_bar.value() == 100
        assert 'Подтверждается результат' in panel.progress_summary.text()
        assert panel.steps.currentItem() is selected
        panel.refresh()
        assert panel.steps.currentItem() is selected
    finally:
        panel.close()
        app.processEvents()


def test_execution_summary_shows_only_estimates_for_the_displayed_revision() -> None:
    ref = ExecutionRef('workspace', 'action', 'cascade.demo', 'run-1')
    timing = {'estimate': {'state_revision': 4, 'remaining_lower_ns': 2_000_000_000,
                           'remaining_upper_ns': 4_000_000_000}}
    view = ExecutionView(ref, 'running', revision=4, timing=timing)
    assert 'Осталось примерно 2 с — 4 с' in execution_summary(view)
    assert len(execution_summary(replace(view, revision=5))) == 1
    assert len(execution_summary(replace(view, cancel_requested=True))) == 1
