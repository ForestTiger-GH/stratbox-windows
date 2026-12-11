"""Edit versioned paragraphs and factors without losing their identifiers."""
from uuid import uuid4

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout)

from stratbox.sdk.forecasting import NoteBlock


class NoteEditor(QDialog):
    def __init__(self, blocks, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Аналитическая записка')
        self.resize(760, 420)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(('Тип', 'Текст'))
        self.table.horizontalHeader().setStretchLastSection(True)
        for block in blocks:
            self._add(block.id, block.kind, block.text)
        add = QPushButton('Добавить')
        add.clicked.connect(lambda: self._add(uuid4().hex, 'paragraph', ''))
        remove = QPushButton('Удалить')
        remove.clicked.connect(lambda: self.table.removeRow(self.table.currentRow()) if self.table.currentRow() >= 0 else None)
        tools = QHBoxLayout()
        tools.addWidget(add)
        tools.addWidget(remove)
        tools.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(tools)
        layout.addWidget(self.table)
        layout.addWidget(buttons)

    def _add(self, block_id, kind, value):
        row = self.table.rowCount()
        self.table.insertRow(row)
        types = QComboBox()
        types.addItem('Абзац', 'paragraph')
        types.addItem('Фактор', 'factor')
        types.setCurrentIndex(types.findData(kind))
        self.table.setCellWidget(row, 0, types)
        text = QTableWidgetItem(value)
        text.setData(Qt.ItemDataRole.UserRole, block_id)
        self.table.setItem(row, 1, text)

    def blocks(self):
        values = []
        for row in range(self.table.rowCount()):
            text = self.table.item(row, 1)
            if text.text().strip():
                values.append(NoteBlock(text.data(Qt.ItemDataRole.UserRole),
                                        self.table.cellWidget(row, 0).currentData(), text.text()))
        return tuple(values)
