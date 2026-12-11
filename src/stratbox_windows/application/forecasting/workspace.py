"""Bind forecast workspace actions to local project storage."""
from __future__ import annotations

from datetime import date
from functools import cached_property
from pathlib import Path

from stratbox.sdk.forecasting import (CellEdit, CellKey, ForecastPatch, ForecastScenario, ForecastWorkspace,
                                      NumberLocale, PatchPreview, lending_forecast, parse_number)
from stratbox.shared.errors import StratboxValueError


class ForecastApplication:
    def __init__(self, workspace_root: Path):
        self.workspace_root = workspace_root

    @cached_property
    def workspace(self) -> ForecastWorkspace:
        return ForecastWorkspace(self.workspace_root / '.stratbox' / 'forecasting.sqlite3')

    def new_lending(self, document_id: str, title: str, first_year: int | None = None):
        year = first_year if first_year is not None else date.today().year + 1
        document = lending_forecast(document_id, title, first_year=year, last_year=year + 2, scenarios=(
            ForecastScenario('base', 'Базовый'), ForecastScenario('alternative', 'Альтернативный'),
        ))
        self.workspace.create(document)
        return self.workspace.evaluate(document.id)

    def view(self, document_id: str):
        return self.workspace.evaluate(document_id)

    def edit(self, view, key: CellKey, text: str, *, locale: NumberLocale):
        unit = next(indicator.unit for indicator in view.document.indicators if indicator.id == key.indicator_id)
        if text.strip().endswith('%') and unit != '1':
            raise StratboxValueError('forecast.unit_mismatch')
        value = parse_number(text, locale=locale) if text.strip() else None
        patch = ForecastPatch(view.document.version, (CellEdit(key, value),))
        return self.apply(view.document.id, patch)

    def clear(self, view, keys: tuple[CellKey, ...]):
        return self.apply(view.document.id, ForecastPatch(view.document.version, tuple(CellEdit(key, None) for key in keys)))

    def apply(self, document_id: str, patch: ForecastPatch):
        self.workspace.apply_patch(document_id, patch)
        return self.view(document_id)

    def apply_preview(self, document_id: str, preview: PatchPreview):
        if not preview.applicable:
            raise StratboxValueError(preview.errors[0].code)
        return self.apply(document_id, preview.patch)

    def undo(self, view):
        self.workspace.undo(view.document.id, expected_version=view.document.version)
        return self.view(view.document.id)

    def select_authority(self, view, key, authority):
        doc = view.document
        self.workspace.select_authority(doc.id, key, authority, expected_version=doc.version)
        return self.view(doc.id)

    def seal(self, view):
        return self.workspace.seal_revision(view.document.id, expected_version=view.document.version)
