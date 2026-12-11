"""Virtual view of a forecast projection. The SDK owns every edit."""
from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QFont

from stratbox.sdk.forecasting import CellKey
from stratbox.shared.errors import StratboxError


class ForecastTableModel(QAbstractTableModel):
    updated = Signal(object)
    rejected = Signal(str)

    def __init__(self, application, parent=None):
        super().__init__(parent)
        self.application = application
        self.view = None
        self.scenario_id = ''
        self.periods = ()
        self.locale = 'ru-RU'
        self._level = 'Y'

    def show(self, view, scenario_id: str, level: str):
        self.beginResetModel()
        self.view = view
        self.scenario_id = scenario_id
        self._level = level
        periods = {period for item in view.document.indicators for period in item.periods}
        periods.update(key.period for key in view.cells if key.scenario_id == scenario_id)
        periods.update(rule.output.period for rule in view.document.rules.rules if rule.output.scenario_id == scenario_id)
        ranks = {'Y': 0, 'Q': 1, 'M': 2}
        self.periods = tuple(sorted((period for period in periods if ranks[period.frequency] <= ranks[level]),
                                    key=lambda period: (period.start, ranks[period.frequency])))
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return len(self.view.document.indicators) if self.view is not None and not parent.isValid() else 0

    def columnCount(self, parent=QModelIndex()):
        return len(self.periods) if not parent.isValid() else 0

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole or self.view is None:
            return None
        if orientation == Qt.Orientation.Horizontal:
            return self.periods[section].label
        indicator = self.view.document.indicators[section]
        return f'{indicator.title} [{indicator.unit}]' if indicator.unit != '1' else indicator.title

    def cell_key(self, index):
        indicator = self.view.document.indicators[index.row()]
        return CellKey(indicator.id, self.scenario_id, self.periods[index.column()])

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        key = self.cell_key(index)
        cell = self.view.cells.get(key)
        if role == Qt.ItemDataRole.EditRole:
            entered = self.view.document.entered.get(key)
            if entered is None:
                return ''
            text = format(entered, 'f')
            return text.replace('.', ',') if self.locale == 'ru-RU' else text
        if cell is None:
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            text = format(cell.value, 'f')
            return text.replace('.', ',') if self.locale == 'ru-RU' else text
        if role == Qt.ItemDataRole.ToolTipRole:
            origin = {'entered': 'Введено', 'derived': 'Рассчитано', 'fact': 'Факт'}[cell.origin]
            return f'{origin} · {cell.rule_id}' if cell.rule_id else origin
        if role == Qt.ItemDataRole.FontRole and cell.origin != 'entered':
            font = QFont()
            font.setItalic(True)
            return font
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None

    def flags(self, index):
        flags = super().flags(index)
        if index.isValid():
            key = self.cell_key(index)
            indicator = self.view.document.indicators[index.row()]
            facts = self.view.document.facts
            if (not indicator.periods or key.period in indicator.periods) and (facts is None or key.period.end > facts.cutoff):
                flags |= Qt.ItemFlag.ItemIsEditable
        return flags

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if role != Qt.ItemDataRole.EditRole or not self.flags(index) & Qt.ItemFlag.ItemIsEditable:
            return False
        key = self.cell_key(index)
        try:
            view = self.application.edit(self.view, key, str(value), locale=self.locale)
        except (StratboxError, OSError) as error:
            self.rejected.emit(str(error))
            return False
        self.updated.emit(view)
        return True
