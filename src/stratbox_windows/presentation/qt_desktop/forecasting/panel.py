"""Desktop workspace for forecast entry, checks, revisions and export."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QFileDialog, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QTableView, QVBoxLayout, QWidget)

from stratbox.sdk.forecasting import ForecastPatch
from stratbox.shared.errors import StratboxError, standard_error_catalog
from stratbox_windows.presentation.qt_desktop.forecasting.note_editor import NoteEditor
from stratbox_windows.presentation.qt_desktop.forecasting.paste_dialog import PasteDialog
from stratbox_windows.presentation.qt_desktop.forecasting.table_model import ForecastTableModel


class ForecastPanel(QDialog):
    def __init__(self, application, parent=None):
        super().__init__(parent)
        self.application = application
        self._view = None
        self.setWindowTitle('Прогнозы')
        self.resize(1060, 670)
        self.identifier = QLineEdit()
        self.identifier.setPlaceholderText('Идентификатор прогноза')
        self.identifier.returnPressed.connect(self._open)
        navigation = QHBoxLayout()
        navigation.addWidget(self.identifier, 1)
        navigation.addWidget(self._button('Открыть', self._open))
        navigation.addWidget(self._button('Новый прогноз кредитования', self._create))
        self.scenarios = QComboBox()
        self.scenarios.currentIndexChanged.connect(self._rebuild_table)
        self.horizon = QComboBox()
        for label, code in (('Годы', 'Y'), ('Годы и кварталы', 'Q'), ('Годы, кварталы и месяцы', 'M')):
            self.horizon.addItem(label, code)
        self.horizon.currentIndexChanged.connect(self._rebuild_table)
        self.locale = QComboBox()
        self.locale.addItem('Числа: 1 234,56', 'ru-RU')
        self.locale.addItem('Числа: 1,234.56', 'en-US')
        self.locale.currentIndexChanged.connect(self._rebuild_table)
        self.model = ForecastTableModel(application, self)
        self.model.updated.connect(self._set_view)
        self.model.rejected.connect(self._error)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setDefaultSectionSize(135)
        self._paste_shortcut = QShortcut(QKeySequence.StandardKey.Paste, self.table)
        self._paste_shortcut.activated.connect(lambda: self._paste(False))
        self._clear_shortcut = QShortcut(QKeySequence.StandardKey.Delete, self.table)
        self._clear_shortcut.activated.connect(self._clear)
        self._undo_shortcut = QShortcut(QKeySequence.StandardKey.Undo, self.table)
        self._undo_shortcut.activated.connect(self._undo)
        self.status = QLabel('Откройте или создайте прогноз')
        self.actions = QWidget()
        commands = QHBoxLayout(self.actions)
        commands.setContentsMargins(0, 0, 0, 0)
        for widget in (self.scenarios, self.horizon, self.locale, self._button('Вставить', lambda: self._paste(False)),
                       self._button('Вставить по заголовкам', lambda: self._paste(True)),
                       self._button('Очистить', self._clear), self._button('Отменить правку', self._undo),
                       self._button('Опорное значение', self._authority), self._button('Записка', self._note)):
            commands.addWidget(widget)
        self.release_actions = QWidget()
        release = QHBoxLayout(self.release_actions)
        release.setContentsMargins(0, 0, 0, 0)
        self.seal_button = self._button('Зафиксировать редакцию', self._seal)
        self.revisions = QComboBox()
        for widget in (self.seal_button, self.revisions, self._button('Экспорт редакции', self._export),
                       self._button('Экспорт черновика', lambda: self._export(draft=True))):
            release.addWidget(widget)
        release.addStretch(1)
        self.checks = QPlainTextEdit()
        self.checks.setReadOnly(True)
        self.checks.setMaximumHeight(145)
        layout = QVBoxLayout(self)
        layout.addLayout(navigation)
        layout.addWidget(self.status)
        layout.addWidget(self.actions)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.checks)
        layout.addWidget(self.release_actions)
        self.actions.setEnabled(False)
        self.release_actions.setEnabled(False)

    def _button(self, label, slot):
        button = QPushButton(label)
        button.clicked.connect(lambda: slot())
        return button

    def _error(self, error):
        QMessageBox.warning(self, 'Прогнозы', str(error))

    def _work(self, action):
        try:
            return action()
        except (StratboxError, OSError) as error:
            self._error(error)
            return None

    def _open(self):
        view = self._work(lambda: self.application.view(self.identifier.text().strip()))
        if view is not None:
            self._set_view(view)

    def _create(self):
        identifier = self.identifier.text().strip()
        if not identifier:
            identifier, selected = QInputDialog.getText(self, 'Новый прогноз', 'Идентификатор')
            if not selected or not identifier.strip():
                return
        title, selected = QInputDialog.getText(self, 'Новый прогноз', 'Название', text='Прогноз кредитования')
        if not selected or not title.strip():
            return
        year, selected = QInputDialog.getInt(self, 'Новый прогноз', 'Первый год', date.today().year + 1, 2, 9997)
        if selected:
            view = self._work(lambda: self.application.new_lending(identifier.strip(), title.strip(), year))
            if view is not None:
                self._set_view(view)

    def _set_view(self, view):
        new_document = self._view is None or self._view.document.id != view.document.id
        self._view = view
        doc = view.document
        self.identifier.setText(doc.id)
        if new_document:
            self.scenarios.blockSignals(True)
            self.scenarios.clear()
            for scenario in doc.scenarios:
                self.scenarios.addItem(scenario.title, scenario.id)
            self.scenarios.blockSignals(False)
            self._show_revisions()
        self.status.setText(f'{doc.title} · черновик {doc.version}')
        errors = standard_error_catalog()
        lines = []
        for finding in view.findings:
            if finding.severity == 'info':
                continue
            key = finding.cell_key
            label = f'{key.indicator_id} · {key.scenario_id} · {key.period.label}: ' if key is not None else ''
            difference = f' Δ {finding.difference}' if finding.difference is not None else ''
            lines.append(f'{label}{finding.code} · {errors[finding.code].title}{difference}')
        self.checks.setPlainText('\n'.join(lines))
        self.actions.setEnabled(True)
        self.release_actions.setEnabled(True)
        self.seal_button.setEnabled(view.can_seal)
        self._rebuild_table()

    def _rebuild_table(self, *_):
        if self._view is None or self.scenarios.currentData() is None:
            return
        index = self.table.currentIndex()
        row, column = index.row(), index.column()
        self.model.locale = self.locale.currentData()
        self.model.show(self._view, self.scenarios.currentData(), self.horizon.currentData())
        if 0 <= row < self.model.rowCount() and 0 <= column < self.model.columnCount():
            self.table.setCurrentIndex(self.model.index(row, column))

    def _paste(self, headings: bool):
        if self._view is None:
            return
        text = QApplication.clipboard().text()
        kwargs = {'scenario_id': self.scenarios.currentData(), 'locale': self.locale.currentData()}
        workspace = self.application.workspace
        document_id = self._view.document.id
        if headings:
            preview = self._work(lambda: workspace.preview_headings(document_id, text, **kwargs))
        else:
            anchor = self.table.currentIndex()
            if not anchor.isValid():
                return
            indicators = tuple(item.id for item in self._view.document.indicators[anchor.row():])
            periods = self.model.periods[anchor.column():]
            preview = self._work(lambda: workspace.preview_rectangle(document_id, text, indicators=indicators,
                                                                       periods=periods, **kwargs))
        if preview is None:
            return
        if preview.patch.expected_version != self._view.document.version:
            self._error('forecast.version_conflict')
            return
        if PasteDialog(preview, self).exec() == QDialog.DialogCode.Accepted:
            view = self._work(lambda: self.application.apply_preview(document_id, preview))
            if view is not None:
                self._set_view(view)

    def _clear(self):
        if self._view is None:
            return
        keys = tuple(self.model.cell_key(index) for index in self.table.selectedIndexes())
        if keys:
            view = self._work(lambda: self.application.clear(self._view, keys))
            if view is not None:
                self._set_view(view)

    def _undo(self):
        if self._view is not None and self._view.document.version:
            view = self._work(lambda: self.application.undo(self._view))
            if view is not None:
                self._set_view(view)

    def _authority(self):
        index = self.table.currentIndex()
        if self._view is None or not index.isValid():
            return
        key = self.model.cell_key(index)
        selected = next((rule for rule in self._view.document.rules.rules
                         if rule.output == key and rule.purpose == 'calculate'), None)
        if selected is None:
            self._error('У выбранной ячейки нет расчётного правила')
            return
        choices = {'Проверять расхождение': 'compare', 'Использовать ручной ввод': 'entered',
                   'Использовать расчётное значение': 'derived'}
        labels = list(choices)
        choice, accepted = QInputDialog.getItem(self, 'Опорное значение', key.period.label, labels,
                                               list(choices.values()).index(selected.authority), False)
        if accepted:
            view = self._work(lambda: self.application.select_authority(self._view, key, choices[choice]))
            if view is not None:
                self._set_view(view)

    def _note(self):
        if self._view is None:
            return
        document = self._view.document
        dialog = NoteEditor(document.note, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            view = self._work(lambda: self.application.apply(document.id, ForecastPatch(document.version, note=dialog.blocks())))
            if view is not None:
                self._set_view(view)

    def _show_revisions(self, active=None):
        self.revisions.clear()
        for revision in self.application.workspace.list_revisions(self._view.document.id):
            self.revisions.addItem(f'Редакция {revision.document.version} · {revision.id[-8:]}', revision.id)
        if active is not None:
            self.revisions.setCurrentIndex(self.revisions.findData(active))

    def _seal(self):
        if self._view is not None:
            revision = self._work(lambda: self.application.seal(self._view))
            if revision is not None:
                self._show_revisions(revision.id)

    def _export(self, *, draft=False):
        revision_id = self.revisions.currentData()
        if self._view is None or not draft and revision_id is None:
            return
        doc = self._view.document
        destination, _ = QFileDialog.getSaveFileName(self, 'Экспорт XLSX', '', 'Excel (*.xlsx)')
        if destination:
            if not Path(destination).suffix:
                destination += '.xlsx'
            workspace = self.application.workspace
            if draft:
                self._work(lambda: workspace.export_draft(doc.id, destination, expected_version=doc.version, overwrite=True))
            else:
                self._work(lambda: workspace.export(revision_id, destination, overwrite=True))
