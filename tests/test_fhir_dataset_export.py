from datetime import datetime
import json

from app.fhir.synthetic_events import (
    REPO_ROOT,
    SAMPLE_BUNDLE_PATH,
    build_first_valid_sample_bundle,
    export_workflow_bundles_from_dataset,
    serialize_fhir_bundle,
)
from scripts.calculate_metrics import calculate_metrics, load_dataset


def _parse_utc(ts: str) -> datetime:
    assert ts.endswith("Z"), f"Expected UTC Z suffix, got: {ts}"
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def test_strict_bundle_export_split_and_zero_coercion() -> None:
    result = export_workflow_bundles_from_dataset()
    summary = result.summary

    assert summary.total_events == 500
    assert summary.exported_count == 352
    assert summary.rejected_count == 148
    assert summary.exported_count + summary.rejected_count == summary.total_events
    assert summary.exported_by_state == {"Completed": 352}
    assert summary.rejected_by_state == {"Acknowledged": 109, "Pending": 39}
    assert len(result.bundles) == 352
    assert len(summary.rejected_events) == 148

    for rejected in summary.rejected_events:
        assert rejected.event_id.startswith("EVT-")
        assert rejected.escalation_state in {"Pending", "Acknowledged"}
        assert "Inconsistent workflow event" in rejected.reason


def test_exported_bundles_have_three_resources_and_are_deterministic() -> None:
    first = export_workflow_bundles_from_dataset()
    second = export_workflow_bundles_from_dataset()

    assert [b.entry[2].resource.id for b in first.bundles] == [
        b.entry[2].resource.id for b in second.bundles
    ]

    for bundle in first.bundles:
        assert bundle.resourceType == "Bundle"
        assert bundle.type == "collection"
        assert len(bundle.entry) == 3
        resource_types = [entry.resource.resourceType for entry in bundle.entry]
        assert resource_types == ["Patient", "Observation", "Task"]
        assert "Device" not in resource_types


def test_exported_bundles_preserve_required_fhir_r4_fields_and_synthetic_tags() -> None:
    result = export_workflow_bundles_from_dataset()

    for bundle in result.bundles:
        payload = bundle.model_dump(by_alias=True, exclude_none=True)
        patient_entry, obs_entry, task_entry = payload["entry"]

        patient = patient_entry["resource"]
        obs = obs_entry["resource"]
        task = task_entry["resource"]

        assert obs["subject"]["reference"] == patient_entry["fullUrl"]
        assert task["for"]["reference"] == patient_entry["fullUrl"]
        assert task["focus"]["reference"] == obs_entry["fullUrl"]

        assert obs["status"] == "unknown"
        assert obs["dataAbsentReason"]["coding"][0]["code"] == "unsupported"
        assert not any(key.startswith("value") for key in obs)
        assert "Synthetic" in obs["note"][0]["text"]

        assert task["status"] == "completed"
        assert task["intent"] == "order"
        assert task["businessStatus"]["coding"][0]["system"].endswith(
            "/CodeSystem/escalation-state"
        )
        assert task["code"]["coding"][0]["system"].endswith(
            "/CodeSystem/workflow-tier"
        )
        assert "Synthetic" in task["note"][0]["text"]
        assert patient["id"]


def test_exported_bundles_preserve_timestamp_ordering() -> None:
    result = export_workflow_bundles_from_dataset()

    for bundle in result.bundles:
        obs = bundle.entry[1].resource
        task = bundle.entry[2].resource

        assert obs.effectiveDateTime is not None
        assert task.authoredOn is not None
        assert task.executionPeriod is not None
        assert task.executionPeriod.start is not None
        assert task.executionPeriod.end is not None

        generated = _parse_utc(obs.effectiveDateTime)
        detected = _parse_utc(task.authoredOn)
        initiated = _parse_utc(task.executionPeriod.start)
        completed = _parse_utc(task.executionPeriod.end)

        assert generated <= detected <= initiated <= completed


def test_summary_metrics_remain_unchanged() -> None:
    committed_metrics = json.loads(
        (REPO_ROOT / "output" / "metrics.json").read_text(encoding="utf-8")
    )
    computed_metrics = calculate_metrics(load_dataset())

    assert computed_metrics == committed_metrics
    assert computed_metrics["workflow_volume"]["workflow_events"] == 500
    assert computed_metrics["workflow_volume"]["unique_patients"] == 497
    assert computed_metrics["latency"]["median"] == 36.0
    assert computed_metrics["sla"]["met"] == 101
    assert computed_metrics["sla"]["events_with_target"] == 282
    assert computed_metrics["sla"]["compliance_percent"] == 35.8


def test_sample_fhir_bundle_file_is_valid_and_matches_evt_00001() -> None:
    assert SAMPLE_BUNDLE_PATH.exists(), (
        "examples/sample_fhir_bundle.json is missing"
    )

    on_disk = json.loads(SAMPLE_BUNDLE_PATH.read_text(encoding="utf-8"))
    expected = json.loads(
        serialize_fhir_bundle(build_first_valid_sample_bundle())
    )

    assert on_disk == expected
    assert on_disk["resourceType"] == "Bundle"
    assert on_disk["type"] == "collection"
    assert [entry["resource"]["resourceType"] for entry in on_disk["entry"]] == [
        "Patient",
        "Observation",
        "Task",
    ]
    assert on_disk["entry"][0]["resource"]["id"] == "PT-98696"
    assert on_disk["entry"][1]["resource"]["id"] == "EVT-00001-observation"
    assert on_disk["entry"][2]["resource"]["identifier"][0]["value"] == "EVT-00001"
