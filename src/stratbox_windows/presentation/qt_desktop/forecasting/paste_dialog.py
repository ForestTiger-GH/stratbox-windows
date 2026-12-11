"""Preview the complete typed patch before accepting clipboard input."""
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QPlainTextEdit, QVBoxLayout


class PasteDialog(QDialog):
    def __init__(self, preview, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Предпросмотр вставки')
        self.resize(650, 400)
        lines = [f'Изменений: {len(preview.changes)}. Пропущено: {preview.skipped}.']
        verbs = {'addition': 'Добавить', 'replacement': 'Заменить', 'clearance': 'Очистить'}
        for change in preview.changes:
            key = change.key
            lines.append(f'{verbs[change.kind]} · {key.indicator_id} · {key.period.label}: '
                         f'{change.before if change.before is not None else "—"} → '
                         f'{change.after if change.after is not None else "—"}')
        for finding in (*preview.errors, *preview.findings):
            row = f'строка {finding.row}, столбец {finding.column}: ' if finding.row else ''
            key = finding.cell_key
            coordinate = f'{key.indicator_id} · {key.period.label}: ' if key is not None else ''
            lines.append(f'{row}{coordinate}{finding.code}')
        text = QPlainTextEdit('\n'.join(lines))
        text.setReadOnly(True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        accept = buttons.button(QDialogButtonBox.StandardButton.Ok)
        accept.setText('Применить')
        accept.setEnabled(preview.applicable and bool(preview.changes))
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout = QVBoxLayout(self)
        layout.addWidget(text)
        layout.addWidget(buttons)
