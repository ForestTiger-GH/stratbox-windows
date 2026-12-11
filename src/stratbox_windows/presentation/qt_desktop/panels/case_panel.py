from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QLabel, QListWidget, QListWidgetItem, QProgressBar, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from stratbox_windows.adapters.desktop_host.services import PlatformServices
from stratbox_windows.application.artifacts.store import ArtifactStore
from stratbox_windows.application.cases.models import ScenarioRunCase
from stratbox_windows.application.cases.store import ScenarioCaseStore
from stratbox_windows.application.events.store import OperationalEventStore
from stratbox_windows.application.logs.store import LogStore
from stratbox_windows.presentation.common.scenario_chat.execution import execution_details, execution_summary
from stratbox_windows.presentation.common.scenario_chat.projector import status_label


class CasePanel(QWidget):
    artifact_open_requested = Signal(str)
    cancel_requested = Signal(str)

    def __init__(
        self,
        *,
        case_store: ScenarioCaseStore,
        event_store: OperationalEventStore,
        artifact_store: ArtifactStore,
        log_store: LogStore,
        platform: PlatformServices,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._case_store = case_store
        self._event_store = event_store
        self._artifact_store = artifact_store
        self._log_store = log_store
        self._platform = platform
        self._case_id: str | None = None
        self._step_ids: tuple[str, ...] = ()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 16)
        layout.setSpacing(10)
        title = QLabel('Кейс')
        title.setObjectName('leftPanelTitle')
        layout.addWidget(title)
        self.summary = QLabel('Кейс не выбран. Выберите карточку запуска в центральной истории.')
        self.summary.setObjectName('composerPlaceholder')
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.summary)
        self.progress_summary = QLabel()
        self.progress_summary.setTextFormat(Qt.PlainText)
        self.progress_summary.setWordWrap(True)
        self.progress_summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.progress_summary)
        self.progress_bar = QProgressBar()
        self.progress_bar.setAccessibleName('Прогресс команд')
        self.progress_bar.setTextVisible(False)
        layout.addWidget(self.progress_bar)
        self.tabs = QTabWidget()
        self.steps = QListWidget()
        self.steps.setObjectName('artifactList')
        self.details = QListWidget()
        self.details.setWordWrap(True)
        self.tabs.addTab(self.steps, 'Шаги')
        self._details_tab = self.tabs.addTab(self.details, 'Исполнение')
        layout.addWidget(self.tabs, 1)
        self.open_log_button = QPushButton('Открыть первый лог кейса')
        self.open_log_button.setObjectName('secondaryActionButton')
        self.open_log_button.clicked.connect(self._open_first_log)
        layout.addWidget(self.open_log_button)
        self.open_artifact_button = QPushButton('Открыть первый артефакт')
        self.open_artifact_button.setObjectName('secondaryActionButton')
        self.open_artifact_button.clicked.connect(self._open_first_artifact)
        layout.addWidget(self.open_artifact_button)
        self.cancel_button = QPushButton('Отменить выполнение')
        self.cancel_button.setObjectName('secondaryActionButton')
        self.cancel_button.clicked.connect(self._request_cancel)
        layout.addWidget(self.cancel_button)
        self.refresh()

    def set_case_id(self, case_id: str | None) -> None:
        if self._case_id != case_id:
            self.steps.setCurrentRow(-1)
        self._case_id = case_id or None
        self.refresh()

    def refresh(self) -> None:
        if not self._case_id or not self._case_store.has(self._case_id):
            self.summary.setText('Кейс не выбран. Выберите карточку запуска в центральной истории.')
            self.steps.clear()
            self._step_ids = ()
            self.progress_summary.hide()
            self.progress_bar.hide()
            self.tabs.setTabVisible(self._details_tab, False)
            self.open_log_button.setEnabled(False)
            self.open_artifact_button.setEnabled(False)
            self.cancel_button.setVisible(False)
            return
        case = self._case_store.get(self._case_id)
        artifacts = self._artifact_store.by_case(case.case_id)
        logs = self._log_store.by_case(case.case_id)
        events = self._event_store.by_case(case.case_id)
        duration = f' · {case.duration_label()}' if case.duration_label() else ''
        header = (
            f'{case.scenario_title}\n'
            f'Статус: {status_label(case.status)}{duration}\n'
            f'Автор: {case.author_label or "Пользователь"}\n'
            f'Параметры: {case.short_params_text()}\n'
            f'Артефакты: {len(artifacts)} · Логи: {len(logs)} · События: {len(events)}\n'
            f'{case.current_stage or case.message}'
        )
        if self.summary.text() != header:
            self.summary.setText(header)
        self._refresh_steps(case)
        self.open_log_button.setEnabled(bool(logs))
        self.open_artifact_button.setEnabled(bool(artifacts))
        self.refresh_progress(case)

    def _refresh_steps(self, case: ScenarioRunCase) -> None:
        step_ids = tuple(step.step_id for step in case.steps)
        if step_ids != self._step_ids:
            position = self.steps.currentRow()
            selected = self._step_ids[position] if position >= 0 else None
            self.steps.clear()
            for _ in step_ids:
                self.steps.addItem(QListWidgetItem())
            self._step_ids = step_ids
            if selected in step_ids:
                self.steps.setCurrentRow(step_ids.index(selected))
        for index, step in enumerate(case.steps):
            item = self.steps.item(index)
            title = f'{status_label(step.status)} · {step.title}\n{step.message or step.log_path or ""}'
            if item.text() != title:
                item.setText(title)
            tooltip = step.log_path or step.message
            if item.toolTip() != tooltip:
                item.setToolTip(tooltip)

    def refresh_progress(self, case: ScenarioRunCase) -> None:
        if case.case_id != self._case_id:
            return
        view = case.execution
        self.progress_summary.setVisible(view is not None)
        active = bool(view and case.status == 'running' and view.phase not in {'finished', 'interrupted'})
        self.cancel_button.setVisible(active)
        self.cancel_button.setEnabled(active and not view.cancel_requested)
        self.progress_bar.setVisible(active)
        if view is None:
            self.tabs.setTabVisible(self._details_tab, False)
            return
        summary = '\n'.join(execution_summary(view))
        if self.progress_summary.text() != summary:
            self.progress_summary.setText(summary)
        known = view.logical.get('known', 0)
        if active and view.logical.get('total_status') == 'exact' and known > 0:
            completed = view.logical.get('completed', view.logical.get('settled', 0))
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(100 * completed // known)
        elif active:
            self.progress_bar.setRange(0, 0)
        rows = execution_details(view)
        self.tabs.setTabVisible(self._details_tab, bool(rows))
        while self.details.count() > len(rows):
            self.details.takeItem(self.details.count() - 1)
        for index, line in enumerate(rows):
            item = self.details.item(index)
            if item is None:
                self.details.addItem(QListWidgetItem(line))
            elif item.text() != line:
                item.setText(line)

    def _open_first_log(self) -> None:
        if not self._case_id:
            return
        logs = self._log_store.by_case(self._case_id)
        if logs:
            self._platform.open_path(logs[0].path)

    def _open_first_artifact(self) -> None:
        if not self._case_id:
            return
        artifacts = self._artifact_store.by_case(self._case_id)
        if artifacts:
            primary = next((item for item in artifacts if item.delivery and item.delivery.primary), artifacts[0])
            self.artifact_open_requested.emit(primary.path)

    def _request_cancel(self) -> None:
        if self._case_id:
            self.cancel_requested.emit(self._case_id)
