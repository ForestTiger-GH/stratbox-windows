"""Runtime assembly for Strategy Box app.

This module is the canonical place where the desktop surface wires runtime,
platform and application services together. The UI is scenario-first: operations
remain atomic internal steps, while ScenarioRunCase is the user-visible working unit.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from stratbox_windows.application.artifacts.store import ArtifactStore
from stratbox_windows.application.assignments.store import AssignmentStore
from stratbox_windows.application.background.registry import build_background_registry
from stratbox_windows.application.background.store import BackgroundProcessStore
from stratbox_windows.application.cases.store import ScenarioCaseStore
from stratbox_windows.application.events.store import OperationalEventStore
from stratbox_windows.application.forecasting.workspace import ForecastApplication
from stratbox_windows.application.logs.store import LogStore
from stratbox_windows.application.history.persistence import HistoryPersistenceService
from stratbox_windows.application.operations.catalog.models import OperationRegistry
from stratbox_windows.application.operations.catalog.registry import build_operation_registry
from stratbox_windows.application.presence.service import PresenceService
from stratbox_windows.application.scenarios.models import ScenarioRegistry
from stratbox_windows.application.scenarios.registry import build_scenario_registry
from stratbox_windows.adapters.appdock.bridge import AppDockBridge
from stratbox_windows.adapters.appdock.surface_state import AppSurfaceStateService
from stratbox_windows.adapters.desktop_host.services import PlatformServices
from stratbox_windows.runtime.context import AppContext
from stratbox_windows.runtime.user_preferences import PreferencesService

if TYPE_CHECKING:
    from stratbox_windows.adapters.stratbox.execution import LocalExecutionClient


@dataclass(slots=True)
class AppRuntime:
    context: AppContext
    operation_registry: OperationRegistry
    scenario_registry: ScenarioRegistry
    case_store: ScenarioCaseStore
    event_store: OperationalEventStore
    artifact_store: ArtifactStore
    log_store: LogStore
    background_store: BackgroundProcessStore
    assignment_store: AssignmentStore
    history_persistence: HistoryPersistenceService
    presence_service: PresenceService
    preferences: PreferencesService
    surface_state: AppSurfaceStateService
    platform: PlatformServices
    appdock_bridge: AppDockBridge
    scenario_coordinator: Any
    execution_client: LocalExecutionClient | None
    forecasting: ForecastApplication | None = None


def _build_application_services(context: AppContext) -> tuple[
    OperationRegistry,
    ScenarioRegistry,
    ScenarioCaseStore,
    OperationalEventStore,
    ArtifactStore,
    LogStore,
    BackgroundProcessStore,
    AssignmentStore,
    PresenceService,
    PreferencesService,
]:
    operation_registry = build_operation_registry(context)
    scenario_registry = build_scenario_registry(operation_registry)
    case_store = ScenarioCaseStore()
    event_store = OperationalEventStore()
    artifact_store = ArtifactStore()
    log_store = LogStore()
    background_store = BackgroundProcessStore(build_background_registry())
    assignment_store = AssignmentStore()
    presence_service = PresenceService(context)
    preferences = PreferencesService(context)
    return (
        operation_registry,
        scenario_registry,
        case_store,
        event_store,
        artifact_store,
        log_store,
        background_store,
        assignment_store,
        presence_service,
        preferences,
    )


def _build_platform_services(context: AppContext) -> tuple[AppSurfaceStateService, PlatformServices, AppDockBridge]:
    surface_state = AppSurfaceStateService(context)
    platform = PlatformServices()
    bridge = AppDockBridge(context)
    return surface_state, platform, bridge


def build_runtime(context: AppContext) -> AppRuntime:
    (
        operation_registry,
        scenario_registry,
        case_store,
        event_store,
        artifact_store,
        log_store,
        background_store,
        assignment_store,
        presence_service,
        preferences,
    ) = _build_application_services(context)
    execution_client = None
    if context.workspace_status.available and context.workspace_root_path is not None:
        from stratbox_windows.adapters.stratbox.execution import LocalExecutionClient

        execution_client = LocalExecutionClient(context.workspace_root_path)
    history_persistence = HistoryPersistenceService(context.paths.runtime_dir)
    history_persistence.load_into(
        case_store=case_store,
        event_store=event_store,
        artifact_store=artifact_store,
        log_store=log_store,
        assignment_store=assignment_store,
    )
    history_persistence.reconcile_executions(case_store=case_store, artifact_store=artifact_store,
                                             client=execution_client, workspace=context.workspace_root_path)
    surface_state, platform, bridge = _build_platform_services(context)
    from stratbox_windows.presentation.qt_desktop.scenario_coordinator import ScenarioCoordinator

    scenario_coordinator = ScenarioCoordinator(
        context=context,
        execution_client=execution_client,
        operation_registry=operation_registry,
        case_store=case_store,
        event_store=event_store,
        artifact_store=artifact_store,
        log_store=log_store,
    )
    return AppRuntime(
        context=context,
        operation_registry=operation_registry,
        scenario_registry=scenario_registry,
        case_store=case_store,
        event_store=event_store,
        artifact_store=artifact_store,
        log_store=log_store,
        background_store=background_store,
        assignment_store=assignment_store,
        history_persistence=history_persistence,
        presence_service=presence_service,
        preferences=preferences,
        surface_state=surface_state,
        platform=platform,
        appdock_bridge=bridge,
        scenario_coordinator=scenario_coordinator,
        execution_client=execution_client,
        forecasting=ForecastApplication(context.workspace_root_path)
        if context.workspace_status.available and context.workspace_root_path is not None else None,
    )
