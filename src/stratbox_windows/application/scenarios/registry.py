from __future__ import annotations

from stratbox_windows.application.operations.catalog.models import OperationRegistry
from .models import ScenarioRegistry, ScenarioSpec, ScenarioStepSpec


def _atomic_scenario_id(operation_id: str) -> str:
    return f'scenario.atomic.{operation_id}'


def build_scenario_registry(operation_registry: OperationRegistry) -> ScenarioRegistry:
    scenarios: list[ScenarioSpec] = []
    for operation in operation_registry.enabled():
        scenarios.append(
            ScenarioSpec(
                id=_atomic_scenario_id(operation.id),
                title=operation.title,
                description=operation.description,
                kind='atomic',
                group=operation.group,
                steps=(
                    ScenarioStepSpec(
                        id='step.main',
                        operation_id=operation.id,
                        title=getattr(operation, 'default_stage_title', None) or operation.title,
                        description=operation.description,
                        order=10,
                    ),
                ),
                params=operation.params,
                icon=operation.icon,
                order=operation.order,
                group_order=operation.group_order,
                submit_label=operation.submit_label,
                supports_repeat=operation.supports_repeat,
                visibility_policy=operation.visibility_policy,
            )
        )
    return ScenarioRegistry(tuple(sorted(
        scenarios,
        key=lambda item: (item.group_order, item.group.lower(), item.order, item.title.lower()),
    )))
