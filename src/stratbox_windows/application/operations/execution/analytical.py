"""Translate desktop form fields to a public analytical task request."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
import re

from stratbox_windows.application.execution.models import ActionRequest
from stratbox_windows.application.operations.catalog.models import OperationSpec


def _names(value: str | None) -> tuple[str, ...]:
    return tuple(part.strip() for part in (value or '').split(',') if part.strip())


def _local_originals(root: Path, folder: str) -> dict[str, str]:
    root = root.resolve()
    path = Path(folder).expanduser()
    directory = (root / path).resolve()
    if not directory.is_relative_to(root) or not directory.is_dir():
        raise ValueError('Выберите существующую папку исходников в текущей рабочей области.')
    sources = {}
    for file in directory.iterdir():
        if file.suffix.lower() != '.xlsx' or not file.is_file():
            continue
        iso = re.search(r'(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)', file.stem)
        cbr = re.fullmatch(r'escrow_(\d{8})', file.stem, re.IGNORECASE)
        if iso:
            issue = date.fromisoformat(iso.group()).isoformat()
        elif cbr:
            issue = datetime.strptime(cbr.group(1), '%d%m%Y').date().isoformat()
        else:
            continue
        if issue in sources:
            raise ValueError(f'В каталоге несколько файлов выпуска {issue}.')
        sources[issue] = str(file)
        if len(sources) > 1000:
            raise ValueError('Выберите каталог с выпуском или нужным набором выпусков.')
    if not sources:
        raise ValueError('В каталоге нет XLSX с датой выпуска в имени.')
    return sources


def analytical_request(spec: OperationSpec, params: dict, workspace: Path) -> ActionRequest:
    task = spec.analytical_task_id
    if task is None:
        raise ValueError('This operation has no analytical task.')
    options = spec.resolve_params(params)
    scope = options.pop('target_dir', None)
    mode = 'offline' if task == 'regional_mart' else 'refresh' if options.pop('refresh', False) else 'update'
    folder = str(options.pop('originals_dir', '') or '').strip()
    index = str(options.pop('publication_index', '') or '').strip()
    for key in ('date_from', 'date_to'):
        if key in options:
            options[key] = str(options[key] or '').strip() or None
    for key in ('issues', 'source_ids', 'custom_regions', 'geography'):
        if key in options:
            options[key] = _names(options[key])
    if 'source_ids' in options and not options['source_ids']:
        options['source_ids'] = None
    if options.get('custom_regions'):
        options['regions_mode'] = 'custom'
    if folder or index:
        if mode == 'refresh':
            raise ValueError('Для офлайн-сборки снимите выбор обновления исходников.')
        mode = 'offline'
    if folder:
        options['original_inputs'] = _local_originals(workspace, folder)
    if index:
        options['source_inputs'] = {'index': index}
    return ActionRequest(task, 'analytical_task', parameters=options, mode=mode, output_scope=scope)
