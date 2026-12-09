import pandas as pd

from scripts.calculate_metrics import (
    calculate_metrics,
    calculate_sla,
    load_dataset,
)


def _events(rows: list[tuple[str, float | None, bool]]) -> pd.DataFrame:
    return pd.DataFrame(
        rows,
        columns=["workflow_tier", "sla_target_min", "sla_breached"],
    )


def test_monitor_events_do_not_count_toward_main_compliance() -> None:
    # Two targeted events, one breached: 50%. Adding Monitor events with
    # no target must not change that figure.
    targeted = [("Review", 30.0, False), ("Activate", 5.0, True)]
    monitor = [("Monitor", None, False)] * 8

    without_monitor = calculate_sla(_events(targeted))
    with_monitor = calculate_sla(_events(targeted + monitor))

    assert without_monitor["compliance_percent"] == 50.0
    assert with_monitor["compliance_percent"] == 50.0
    assert with_monitor["events_with_target"] == 2
    assert with_monitor["events_without_target"] == 8


def test_all_events_figure_is_kept_separately_with_its_denominator() -> None:
    sla = calculate_sla(
        _events([("Activate", 5.0, True)] + [("Monitor", None, False)] * 3)
    )

    assert sla["compliance_percent"] == 0.0
    assert sla["sla_compliance_all_events"] == {
        "events": 4,
        "compliant": 3,
        "compliance_percent": 75.0,
        "note": sla["sla_compliance_all_events"]["note"],
    }


def test_generated_dataset_sla_figures() -> None:
    sla = calculate_metrics(load_dataset())["sla"]

    assert sla["events_with_target"] == 282
    assert sla["events_without_target"] == 218
    assert sla["met"] == 101
    assert sla["breaches"] == 181
    assert sla["compliance_percent"] == 35.8
    assert sla["sla_compliance_all_events"]["events"] == 500
    assert sla["sla_compliance_all_events"]["compliance_percent"] == 63.8
