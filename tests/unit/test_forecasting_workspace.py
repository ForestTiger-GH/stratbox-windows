"""The Windows surface uses the shared forecast editor without a GUI runtime."""
from decimal import Decimal

import pytest

from stratbox.sdk.forecasting import CellKey, ForecastPatch, NoteBlock, parse_period
from stratbox_windows.application.forecasting.workspace import ForecastApplication


def test_windows_forecast_edits_reopen_and_recalculate(tmp_path):
    first = ForecastApplication(tmp_path)
    view = first.new_lending('finance', 'Forecast', 2027)
    annual = CellKey('corporate', 'base', parse_period('2027'))
    december = CellKey('corporate', 'base', parse_period('2027-12'))
    view = first.edit(view, annual, '12,5', locale='ru-RU')
    view = first.edit(view, december, '13', locale='ru-RU')
    assert view.cells[annual].alternate == 13
    assert any(item.code == 'forecast.discrepancy' and item.blocking for item in view.findings)
    view = first.select_authority(view, annual, 'derived')
    assert view.cells[annual].value == 13
    blocks = (NoteBlock('stable-id', 'factor', 'Assumption'),)
    view = first.apply('finance', ForecastPatch(view.document.version, note=blocks))
    later = ForecastApplication(tmp_path)
    reopened = later.view('finance')
    assert reopened.cells[annual].value == 13
    assert reopened.document.note == blocks
    assert reopened.document.entered[annual] == Decimal('12.5')
    assert reopened.document.version == 4
    undone = later.undo(reopened)
    assert not undone.document.note and undone.document.version == 5
    with pytest.raises(ValueError, match='forecast.version_conflict'):
        first.clear(view, (annual,))
