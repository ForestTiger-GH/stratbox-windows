from __future__ import annotations

from importlib.resources import files

from stratbox_windows.runtime.bootstrap import build_runtime
from stratbox_windows.runtime.context import AppContext


def run_gui(context: AppContext) -> int:
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        context.logger.error('PySide6 is not installed. Reinstall project dependencies.')
        print('ERROR: PySide6 is not installed. Reinstall project dependencies.')
        return 1

    from stratbox_windows.presentation.qt_desktop.shell.main_window import MainWindow

    app = QApplication([])
    app.setApplicationName('Strategy Box')
    runtime = build_runtime(context)
    try:
        stylesheet = files('stratbox_windows').joinpath('resources', 'styles', 'app.qss').read_text(encoding='utf-8')
        app.setStyleSheet(stylesheet)
    except Exception:
        context.logger.warning('GUI stylesheet was not loaded')

    try:
        window = MainWindow(runtime)
        prefs = runtime.preferences.current()
        window.resize(prefs.width, prefs.height)
        window.show()
        runtime.surface_state.mark_running()
    except Exception:
        context.logger.exception('Strategy Box GUI startup failed')
        runtime.surface_state.mark_closed(clean_shutdown=False)
        raise
    try:
        status = int(app.exec())
        runtime.scenario_coordinator.wait_for_shutdown()
        if runtime.execution_client is not None:
            runtime.execution_client.close()
    except Exception:
        runtime.surface_state.mark_closed(clean_shutdown=False)
        raise
    runtime.surface_state.mark_closed(clean_shutdown=True)
    return status
