"""Presentation of the SDK's independent execution measurements."""

from __future__ import annotations

from stratbox_windows.application.execution.models import ExecutionView


_PHASES = {
    'starting': 'Подготовка исполнения',
    'queued': 'Ожидание запуска',
    'pending': 'В ожидании',
    'active': 'Выполняется',
    'running': 'Выполняется',
    'settled': 'Завершено',
    'finishing': 'Подтверждается результат',
    'interrupted': 'Наблюдение прервано',
    'finished': 'Исполнение завершено',
}
_OUTCOMES = {
    'succeeded': 'Выполнено',
    'partial': 'Частичный результат',
    'failed': 'Ошибка исполнения',
    'cancelled': 'Отменено',
    'unknown': 'Итог требует сверки',
    'blocked': 'Заблокировано',
    'skipped': 'Пропущено',
}
_COVERAGE = {
    'complete': 'полное',
    'partial': 'частичное',
    'unknown': 'неизвестно',
    'conflicted': 'противоречивое',
    'none': 'отсутствует',
    'not_applicable': 'не применяется',
}
_INVENTORIES = {
    'publications': 'Перечень публикаций',
    'geography': 'Регионы',
    'originals': 'Исходные выпуски',
    'workbook_indicators': 'Показатели книги эскроу',
    'regional_observations': 'Координаты региональной витрины',
}
_OBLIGATION_STATES = {
    'expectation_pending': 'уточняется состав',
    'expectation_unavailable': 'состав недоступен',
    'witness_pending': 'ожидается подтверждение',
    'awaiting_publication': 'подтверждение сохраняется',
    'condition_false': 'условие не выполнено',
    'not_attempted': 'обработка не начиналась',
    'producer_failed': 'ошибка формирования свидетельства',
    'recorded': 'подтверждение записано',
}
_KINDS = {
    'run': 'Запуск', 'cascade': 'Каскад', 'scenario': 'Сценарий',
    'operation': 'Операция', 'command': 'Команда',
}
_ACTIVITIES = {
    'download': 'Загрузка',
    'archive_extract': 'Распаковка архива',
    'archive_pack': 'Сборка архива',
    'dbf_scan': 'Чтение DBF',
    'workbook_inspect': 'Проверка книги',
    'workbook_read': 'Чтение книги',
    'constraints': 'Подготовка ограничений',
    'propagation': 'Уточнение границ',
    'optimization': 'Оптимизация',
    'render_rows': 'Запись строк',
    'render_sheets': 'Запись листов',
    'render_finalize': 'Завершение записи',
}
_UNITS = {
    'decoded_bytes': 'байт', 'members': 'элементов', 'records': 'записей',
    'sheets': 'листов', 'constraints': 'ограничений', 'passes': 'проходов',
    'targets': 'целей', 'rows': 'строк', 'files': 'файлов',
}
_ROUTE_PHASES = {
    'discovery': 'Поиск публикаций',
    'acquisition': 'Получение исходников',
    'extraction': 'Извлечение данных',
    'calculation': 'Расчёт',
    'rendering': 'Подготовка файлов',
    'delivery': 'Доставка',
    'reporting': 'Формирование отчёта',
    'state_update': 'Запись состояния',
}
_DELIVERY_STATES = (
    ('confirmed', 'подтверждено'),
    ('planned', 'запланировано'),
    ('pending', 'в ожидании'),
    ('initiated', 'в процессе'),
    ('partial', 'частично'),
    ('failed', 'ошибка'),
    ('rejected', 'отклонено'),
    ('unavailable', 'недоступно'),
    ('unknown', 'требует сверки'),
)


def execution_phase(view: ExecutionView) -> str:
    if view.phase == 'finished':
        return _OUTCOMES.get(view.execution_outcome, _PHASES['finished'])
    if view.cancel_requested and view.phase != 'interrupted':
        return 'Отмена запрошена'
    return _PHASES.get(view.phase, view.phase)


def command_progress(logical: dict) -> str:
    if 'known' not in logical:
        return ''
    known, completed = logical['known'], logical.get('completed', logical.get('settled', 0))
    if logical.get('total_status') == 'exact':
        return f'Завершено команд {completed} из {known}'
    horizon = 'состав открыт' if logical.get('total_status') == 'open' else 'состав определён частично'
    return f'Завершено команд {completed}, известно {known}, {horizon}'


def _duration(ns: int) -> str:
    seconds = ns // 1_000_000_000
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    if hours:
        return f'{hours} ч {minutes} мин'
    if minutes:
        return f'{minutes} мин {seconds} с'
    return f'{seconds} с'


def result_details(view: ExecutionView) -> tuple[str, ...]:
    lines = []
    if view.coverage_status:
        lines.append(f'Итог покрытия — {_COVERAGE.get(view.coverage_status, view.coverage_status)}')
    deliveries = view.delivery.get('products', view.delivery)
    file_effects = view.delivery.get('files', {})
    for title, counts in (('Доставка', deliveries), ('Запись файлов', file_effects)):
        figures = [f'{label} {counts[key]}' for key, label in _DELIVERY_STATES if counts.get(key)]
        if figures:
            lines.append(f'{title} — {", ".join(figures)}')
    if view.deliveries:
        lines.append(f'Доступно файлов по квитанциям — {len(view.artifacts)}')
    return tuple(lines)


def execution_summary(view: ExecutionView) -> tuple[str, ...]:
    lines = [execution_phase(view)]
    if view.phase in {'running', 'finishing'}:
        phases = [_ROUTE_PHASES.get(phase, phase) for phase, status in view.phases.items() if status == 'active']
        if phases:
            lines.append(' · '.join(phases))
    commands = command_progress(view.logical)
    if commands:
        lines.append(commands)
    lines.extend(result_details(view))
    if (elapsed := view.timing.get('elapsed_ns')) is not None:
        lines.append(f'Прошло {_duration(elapsed)}')
    estimate = view.timing.get('estimate')
    if (estimate and view.phase == 'running' and not view.cancel_requested
            and estimate.get('state_revision') == view.revision):
        lower = estimate['remaining_lower_ns']
        upper = estimate['remaining_upper_ns']
        lines.append(f'Осталось примерно {_duration(lower)} — {_duration(upper)}')
    return tuple(lines)


def _inventory_details(view: ExecutionView) -> list[str]:
    lines = []
    for name, group in view.coverage.items():
        if not isinstance(group, dict) or 'processed' not in group:
            continue
        expected = group.get('expected')
        volume = f'из {expected}' if expected is not None else f'известно {group["known"]}, состав открыт'
        extra = [
            f'{label} {group[key]}'
            for key, label in (('pending', 'в ожидании'), ('missing', 'отсутствует по инвентарю'),
                               ('failed', 'ошибок'), ('not_attempted', 'без попытки'))
            if group.get(key)
        ]
        line = f'{_INVENTORIES.get(name, name)} · обработано {group["processed"]}, {volume}'
        lines.append(f'{line} · {", ".join(extra)}' if extra else line)
    return lines


def _confirmed_coverage(row: dict) -> str:
    name = _INVENTORIES.get(row['rule_id'], row['rule_id'])
    counts = row.get('counts')
    status = row.get('coverage_status') or row.get('status')
    label = _COVERAGE.get(status, 'ожидается подтверждение' if status == 'pending' else status)
    if not counts:
        return f'{name} · {label}'
    extra = [
        f'{text} {counts[key]}'
        for key, text in (('missing', 'подтверждённо отсутствует'), ('not_observed', 'без наблюдения'),
                          ('conflicted', 'противоречий'), ('unexpected', 'вне запроса'),
                          ('unsatisfied_groups', 'альтернативных групп без подтверждения'))
        if counts.get(key)
    ]
    line = f'{name} · {label}, подтверждено {counts["satisfied"]}, обязательных позиций {counts["required"]}'
    return f'{line} · {", ".join(extra)}' if extra else line


def execution_details(view: ExecutionView) -> tuple[str, ...]:
    lines = [f'Запуск {view.execution.run_id}']
    if view.same_state_revision is False:
        lines.append('Разделы исполнения обновляются отдельно')
    for row in view.hierarchy.get('items', ()):
        name = row.get('action_id') or row.get('task_id') or row.get('run_id') or row.get('scope_id')
        if name is None:
            continue
        kind_id = row.get('kind', 'run')
        kind = _KINDS.get(kind_id, kind_id)
        outcome = row.get('confirmed_outcome', row.get('outcome'))
        phase = row.get('execution_phase', row.get('phase'))
        state = ('Команды завершены, подтверждается результат' if phase in {
                    'awaiting_confirmation', 'awaiting_scope_acceptance'}
                 else _OUTCOMES.get(outcome) or _PHASES.get(phase, phase))
        children = row.get('children_known')
        line = f'{kind} · {name}'
        if state:
            line += f' · {state}'
        if children:
            line += f' · вложенных областей {children}'
        if row.get('open_horizon'):
            line += ' · состав открыт'
        if commands := command_progress(row.get('logical') or {}):
            line += f' · {commands}'
        lines.append(line)
    lines.extend(_inventory_details(view))
    records = (view.fulfillment or {}).get('records', ())
    confirmed = {(row['scope_id'], row['rule_id'], row['phase'], row.get('basis_identity'))
                 for row in records if 'rule_id' in row}
    lines.extend(_confirmed_coverage(row) for row in records if 'rule_id' in row)
    for row in view.obligations.get('items', ()):
        if 'rule_id' not in row:
            continue
        if (row['scope_id'], row['rule_id'], row['phase'], row.get('basis_identity')) in confirmed:
            continue
        if row['status'] == 'recorded':
            lines.append(_confirmed_coverage(row))
            continue
        status = _OBLIGATION_STATES.get(row['status'], row['status'])
        line = f'{row["rule_id"]} · {status}'
        if (known := row.get('known_required')) is not None:
            line += f' · обязательных позиций {known}'
            if row.get('expected') is None:
                line += ' · состав открыт'
        if alternatives := row.get('alternative_groups'):
            line += f' · групп альтернатив {alternatives}'
        lines.append(line)
    physical = view.physical.get('counts', view.physical)
    if 'invocations_started' in physical:
        lines.append(
            f'Вызовы обработчиков · начато {physical["invocations_started"]}, '
            f'завершено {physical.get("invocations_finished", 0)}, '
            f'присоединений {physical.get("joined_consumers", physical.get("joined_with_invocation", 0))}, '
            f'переиспользовано {physical.get("cache_hits", 0)}'
        )
    for row in (view.activity or {}).get('items', ()):
        if 'activity_id' not in row:
            continue
        phase = _ACTIVITIES.get(row['phase'], row['phase'])
        units = _UNITS.get(row['unit'], row['unit'])
        fraction = f'{row["completed"]} из {row["total"]}' if row['total'] is not None else str(row['completed'])
        line = f'{phase} · {fraction} {units}'
        if row.get('attempt', 1) > 1:
            line += f' · попытка {row["attempt"]}'
        if row.get('consumers', 1) > 1:
            line += f' · потребителей {row["consumers"]}'
        if row.get('estimate'):
            line += f' · на этап около {_duration(row["estimate"]["remaining_ns"])}'
        lines.append(line)
    if view.hierarchy.get('next_offset') is not None:
        lines.append('В сводке показана первая страница областей исполнения')
    if (view.activity or {}).get('truncated'):
        lines.append('В сводке показана часть активных стадий')
    return tuple(lines)
