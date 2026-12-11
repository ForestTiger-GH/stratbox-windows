from __future__ import annotations

from stratbox_windows.runtime.context import AppContext
from stratbox_windows.application.operations.catalog.models import OperationSpec, OperationRegistry
from stratbox_windows.application.operations.forms.defaults import default_cbr_target_dir, default_escrow_target_dir
from stratbox_windows.application.operations.forms.models import OperationParamSpec


_FIELDS = {
    'source_ids': ('Идентификаторы источников', 'Через запятую. Пустое поле выбирает весь стандартный набор.'),
    'date_from': ('Дата начала', 'ГГГГ-ММ-ДД.'),
    'date_to': ('Дата окончания', 'ГГГГ-ММ-ДД.'),
    'issues': ('Обязательные выпуски', 'Даты ГГГГ-ММ-ДД через запятую. Можно указать даты отсутствующих выпусков.'),
    'custom_regions': ('Регионы', 'Названия из публикаций через запятую. Пустое поле берёт состав последнего выпуска.'),
    'output_format': ('Формат результата', 'Excel-файл или архив с расчётом.'),
    'include_originals_in_zip': ('Добавить исходники в ZIP', 'Архив содержит использованные оригиналы.'),
    'allow_partial': ('Разрешить частичный результат', 'Доставить подтверждённый результат при наличии пробелов.'),
    'data_root': ('Каталог исходных данных', 'Каталог зарегистрированной редакции входных файлов витрины.'),
    'geography': ('Территориальные коды', 'Коды территорий через запятую.'),
}


def _parameters(contract: dict, target_dir: str) -> tuple[OperationParamSpec, ...]:
    parameters = [OperationParamSpec('target_dir', 'Каталог результата', 'path_dir', target_dir, required=True)]
    for name, metadata in contract['parameters'].items():
        if name not in _FIELDS:
            continue
        title, description = _FIELDS[name]
        default = metadata['default']
        kind, choices = 'text', ()
        if metadata['type'] == 'boolean':
            kind = 'bool'
        if metadata['type'] == 'local_catalog':
            kind = 'path_dir'
        if metadata.get('choices'):
            kind = 'select'
            choices = tuple((value.upper(), value) for value in metadata['choices'])
        if metadata['type'] == 'string_list':
            default = ', '.join(default or ())
        parameters.append(OperationParamSpec(name, title, kind, default, description=description, options=choices,
                                             required=metadata.get('required', False)))
    if 'refresh' in contract['modes']:
        parameters.append(OperationParamSpec('refresh', 'Обновить исходники', 'bool', False))
    if 'original_inputs' in contract['parameters']:
        parameters.append(OperationParamSpec('originals_dir', 'Каталог офлайн-исходников', 'path_dir',
            description='Папка в текущей рабочей области. Имена XLSX должны содержать дату ГГГГ-ММ-ДД или escrow_ДДММГГГГ.',
            section='advanced'))
        parameters.append(OperationParamSpec('publication_index', 'Сохранённый указатель выпусков', 'path_file',
            description='HTML-страница Банка России со списком опубликованных выпусков.', section='advanced'))
    return tuple(parameters)


def build_operation_registry(context: AppContext, *, include_analytical: bool = True) -> OperationRegistry:
    diagnostics = OperationSpec(
        id='system.diagnostics', title='Техническая диагностика',
        description='Проверяет рабочую среду приложения, доступность workspace и базовых зависимостей.',
        handler='stratbox_windows.application.operations.handlers.diagnostics:run',
        group='Система', kind='service', search_aliases=('система', 'проверка среды', 'workspace'),
        result_preview_kind='diagnostics', order=10, group_order=90,
        requires_workspace=False, submit_label='Проверить среду',
    )
    if not include_analytical:
        return OperationRegistry(items=(diagnostics,))

    from stratbox.sdk.analytical.machine import analytical_task_catalog

    contracts = {item['id']: item for item in analytical_task_catalog()}
    items = (
        OperationSpec(
            id='cbr_file_collector.collect', analytical_task_id='cbr_originals',
            title='Загрузчик исходных файлов ЦБ',
            description='Сохраняет подтверждённый ZIP-архив исходников Банка России и отчёт о покрытии.',
            group='Банк России', search_aliases=('исходники', 'zip', 'Банк России'),
            result_preview_kind='artifact_summary', order=10, group_order=10,
            params=_parameters(contracts['cbr_originals'], default_cbr_target_dir(context)),
            submit_label='Загрузить файлы',
        ),
        OperationSpec(
            id='escrow.history.export', analytical_task_id='escrow_history',
            title='История счетов эскроу',
            description='Собирает историческую сводку по публикациям Банка России за выбранный период и регионы.',
            group='Банк России', search_aliases=('эскроу', 'счета эскроу', 'Банк России'),
            result_preview_kind='artifact_summary', order=20, group_order=10,
            params=_parameters(contracts['escrow_history'], default_escrow_target_dir(context)),
            submit_label='Собрать сводку',
        ),
        OperationSpec(
            id='regional.mart.build', analytical_task_id='regional_mart',
            title='Региональная витрина',
            description='Проверяет редакцию локальных исходников и собирает три книги Excel и индекс проверки.',
            group='Аналитика', search_aliases=('витрина', 'макроэкономика', 'регионы'),
            result_preview_kind='artifact_summary', order=10, group_order=20,
            params=_parameters(contracts['regional_mart'], str(context.workspace_root_path / 'output' / 'regional_mart')
                               if context.workspace_root_path else ''),
            submit_label='Собрать витрину',
        ),
        diagnostics,
    )
    return OperationRegistry(items=items)
