from __future__ import annotations


def test_external_stratbox_dependency_is_importable() -> None:
    from stratbox.sdk import LocalProfile, StrategyBox
    from stratbox.sdk.analytical import AnalyticalWorkspace
    from stratbox.sdk.analytical.machine import analytical_task_catalog

    assert LocalProfile and StrategyBox and AnalyticalWorkspace
    assert {item["id"] for item in analytical_task_catalog()} >= {"escrow_history", "cbr_originals"}
