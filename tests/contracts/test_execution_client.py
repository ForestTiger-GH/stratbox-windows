from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from time import monotonic, sleep

import pytest
from openpyxl import Workbook, load_workbook

from stratbox_windows.adapters.stratbox.execution import LocalExecutionClient
from stratbox_windows.application.artifacts.store import ArtifactStore
from stratbox_windows.application.cases.models import ScenarioRunCase, ScenarioStepRun
from stratbox_windows.application.cases.store import ScenarioCaseStore
from stratbox_windows.application.events.models import OperationalEvent
from stratbox_windows.application.events.store import OperationalEventStore
from stratbox_windows.application.execution.models import ActionRequest, ExecutionView
from stratbox_windows.application.history.persistence import HistoryPersistenceService
from stratbox_windows.application.scenarios.history_export import build_ai_history_snapshot


def _publication(path: Path, value: int = 12) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append([
        'No.', 'Субъект Российской Федерации (федеральный округ)',
        'Кол-во действующих кредитных договоров', 'Сумма действующих кредитных договоров, млн руб.',
        'Задолженность, млн руб.', 'Кол-во счетов эскроу', 'Кол-во счетов эскроу, имеющих остатки',
        'Остатки средств на счетах эскроу, млн руб.',
        'Средневзвешенная ставка по кредитным договорам по федеральному округу, %',
        'Средняя ставка по кредитным договорам по федеральному округу, %',
        'Кол-во «раскрытых» счетов эскроу', 'Сумма средств, перечисленных с «раскрытых» счетов эскроу, млн руб.',
    ])
    for label, region in (('Центральный ФО', None), (1, 'Example region'), ('Итого', None)):
        sheet.append([label, region, *([value] * 10)])
    workbook.save(path)
    workbook.close()


def _result(client: LocalExecutionClient, execution) -> ExecutionView:
    deadline = monotonic() + 30
    while monotonic() < deadline:
        result = client.result(execution)
        if result is not None:
            return result
        progress = client.progress(execution)
        assert progress.execution == execution
        sleep(0.02)
    raise TimeoutError('Analytical result did not settle.')


@pytest.mark.parametrize(('issues', 'has_index', 'expected'), [
    (['2026-06-01'], False, 'complete'),
    (['2026-05-01', '2026-06-01'], False, 'unknown'),
    (['2026-05-01', '2026-06-01'], True, 'partial'),
])
def test_offline_escrow_confirms_delivery_and_recovers_exact_run(tmp_path, issues, has_index, expected):
    source = tmp_path / 'escrow_01062026.xlsx'
    _publication(source)
    client = LocalExecutionClient(tmp_path)
    parameters = {'issues': issues, 'original_inputs': {'2026-06-01': str(source)}, 'output_format': 'xlsx'}
    if has_index:
        index = tmp_path / 'cbr-index.html'
        index.write_text('<a href="https://www.cbr.ru/vfs/analytics/finansirovanie-dolevogo-stroitelstva/'
                         'escrow_01062026.xlsx">Escrow June</a>', encoding='utf-8')
        parameters['source_inputs'] = {'index': str(index)}
    request = ActionRequest('escrow_history', 'analytical_task', mode='offline', output_scope='exports',
                            parameters=parameters)
    assert client.describe('analytical_task', 'escrow_history')['parameters']['output_format']['choices'] == ['xlsx', 'zip']
    assert client.preflight(request)['admissible']
    try:
        ref = client.submit(request, case_id='offline-case')
        with pytest.raises(ValueError, match='already'):
            client.submit(request, case_id='offline-case')
        view = _result(client, ref)
        assert view.coverage_status == expected, view.to_dict()
        assert view.execution_outcome == ('succeeded' if expected == 'complete' else 'partial')
        artifact, = view.artifacts
        assert artifact.primary
        payload = json.dumps(view.to_dict())
        assert str(tmp_path) not in payload
        assert ExecutionView.from_dict(json.loads(payload)) == view
        file = client.artifact_path(artifact)
        assert client.read_artifact(artifact) == file.read_bytes()
        workbook = load_workbook(file, read_only=True)
        try:
            assert len(workbook.sheetnames) == 10
        finally:
            workbook.close()
    finally:
        client.close()
    reopened = LocalExecutionClient(tmp_path)
    try:
        assert reopened.result(ref) == view
        file.write_bytes(b'changed')
        with pytest.raises(ValueError, match='изменилось'):
            reopened.read_artifact(artifact)
    finally:
        reopened.close()


def test_analytical_preflight_rejects_outside_workspace_paths(tmp_path):
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    client = LocalExecutionClient(workspace)
    request = ActionRequest('escrow_history', 'analytical_task', mode='offline', output_scope=str(tmp_path))
    with pytest.raises(ValueError, match='внутри текущей рабочей области'):
        client.preflight(request)
    source = tmp_path / 'escrow.xlsx'
    source.write_bytes(b'outside')
    request = ActionRequest('escrow_history', 'analytical_task', mode='offline', output_scope='exports',
                            parameters={'original_inputs': {'2026-06-01': str(source)}})
    with pytest.raises(ValueError, match='внутри текущей рабочей области'):
        client.submit(request)
    assert not (workspace / 'exports').exists()


def test_direct_registered_action_uses_ordinary_sdk(tmp_path):
    client = LocalExecutionClient(tmp_path)
    try:
        discovery = client.discover('action', limit=1)
        assert len(discovery['items']) == 1 and discovery['next_offset'] == 1
        request = ActionRequest('command.request.prepare', 'action', inputs={'locator': 'https://www.cbr.ru'})
        assert client.preflight(request)['admissible']
        ref = client.submit(request)
        view = _result(client, ref)
        assert view.execution.run_kind == 'action' and view.execution_outcome == 'succeeded'
        assert view.phase == 'finished'
        assert view.logical['known'] == view.logical['completed'] == 1
        assert view.logical['total_status'] == 'exact'
        assert len(view.hierarchy['items']) == 1
        assert view.physical['invocations_finished'] == 1
        assert client.progress(ref) == view
    finally:
        client.close()


def test_cancelled_task_has_terminal_result_after_admission(tmp_path):
    client = LocalExecutionClient(tmp_path)
    try:
        ref = client.submit(ActionRequest('escrow_history', 'analytical_task', mode='offline', output_scope='exports'))
        assert client.cancel(ref)
        result = _result(client, ref)
        assert result.execution_outcome == 'cancelled'
        assert result.cancel_requested
        assert result.timing['estimate'] is None
        assert not result.artifacts
    finally:
        client.close()


def test_progress_does_not_hold_client_lock_during_sdk_read(tmp_path, monkeypatch):
    client = LocalExecutionClient(tmp_path)
    request = ActionRequest('command.request.prepare', 'action', inputs={'locator': 'https://www.cbr.ru'})
    first, second = client.submit(request), client.submit(request)
    entered, release = Event(), Event()
    snapshot = client._snapshot

    def blocked(active):
        if active.execution == first and not entered.is_set():
            entered.set()
            assert release.wait(10)
        return snapshot(active)

    monkeypatch.setattr(client, '_snapshot', blocked)
    try:
        with ThreadPoolExecutor(max_workers=3) as executor:
            poll = executor.submit(client.progress, first)
            assert entered.wait(5)
            finalize = executor.submit(_result, client, first)
            try:
                assert executor.submit(client.progress, second).result(5).execution == second
            finally:
                release.set()
            assert poll.result(5).execution == first
            final = finalize.result(5)
            assert client.progress(first) == final
    finally:
        client.close()


def test_reconciliation_recovers_confirmed_view_only_in_source_workspace(tmp_path):
    source = tmp_path / 'workspace'
    other = tmp_path / 'other-workspace'
    source.mkdir()
    other.mkdir()
    publication = source / 'escrow_01062026.xlsx'
    _publication(publication)
    july = source / 'escrow_01072026.xlsx'
    _publication(july, 23)
    request = ActionRequest(
        'escrow_history', 'analytical_task', mode='offline', output_scope='exports',
        parameters={'issues': ['2026-06-01', '2026-07-01'],
                    'original_inputs': {'2026-06-01': str(publication), '2026-07-01': str(july)},
                    'output_format': 'xlsx'},
    )
    client = LocalExecutionClient(source)
    try:
        ref = client.submit(request)
        final = _result(client, ref)
        assert final.coverage_status == 'complete'
        assert final.logical['completed'] > 0
        assert final.delivery['confirmed'] == 1
        assert any(row['counts']['satisfied'] == 2 for row in final.fulfillment['records'])
    finally:
        client.close()
    case = ScenarioRunCase.create(scenario_id='escrow', scenario_title='Escrow', params={},
                                 author_id='author', author_label='Author',
                                 steps=[ScenarioStepRun('step-1', 'escrow', 'Escrow', status='running')])
    case.status = 'running'
    case.execution = ExecutionView(ref, 'running', timing={'elapsed_ns': 1, 'estimate': {'remaining_ns': 1}})
    cases, artifacts = ScenarioCaseStore(), ArtifactStore()
    other_client = LocalExecutionClient(other)
    try:
        with pytest.raises(ValueError, match='другой рабочей области'):
            other_client.progress(ref)
        cases.upsert(case)
        HistoryPersistenceService.reconcile_executions(
            case_store=cases, artifact_store=artifacts, client=other_client, workspace=other)
        assert case.status == 'warning'
        assert case.execution.phase == 'interrupted'
        assert case.steps[0].status == 'interrupted'
        assert 'estimate' not in case.execution.timing
        assert not artifacts.by_case(case.case_id)
    finally:
        other_client.close()
    reopened = LocalExecutionClient(source)
    try:
        case = ScenarioRunCase.from_dict(json.loads(json.dumps(case.to_dict())))
        cases.upsert(case)
        HistoryPersistenceService.reconcile_executions(
            case_store=cases, artifact_store=artifacts, client=reopened, workspace=source)
        assert case.status == 'success'
        assert case.execution == final
        assert case.steps[0].status == 'success'
        artifact, = artifacts.by_case(case.case_id)
        assert artifact.delivery == final.artifacts[0]
    finally:
        reopened.close()


def test_history_projection_is_limited_to_authorized_case_ids(tmp_path):
    cases, events = ScenarioCaseStore(), OperationalEventStore()
    allowed = ScenarioRunCase.create(scenario_id='escrow', scenario_title='Escrow', params={'path': str(tmp_path)},
                                     author_id='author', author_label='Private name', steps=[])
    hidden = ScenarioRunCase.create(scenario_id='private', scenario_title='Hidden', params={},
                                    author_id='author', author_label='Private name', steps=[])
    for case in (allowed, hidden):
        cases.upsert(case)
        events.add(OperationalEvent.create(kind='case_started', status='running', title='start',
                                          body=str(tmp_path), case_id=case.case_id))
    snapshot = build_ai_history_snapshot(case_store=cases, event_store=events, artifact_store=ArtifactStore(),
                                         visible_case_ids=[allowed.case_id])
    payload = json.dumps(snapshot)
    assert snapshot['total_cases'] == 1 and snapshot['next_offset'] is None
    assert len(snapshot['events']) == 1 and snapshot['events'][0]['case_id'] == allowed.case_id
    assert hidden.case_id not in payload and str(tmp_path) not in payload and 'Private name' not in payload
