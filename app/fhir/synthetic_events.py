from collections import Counter
import json
from pathlib import Path

import pandas as pd
from pydantic import BaseModel, Field

from app.fhir.observation import (
    FHIRObservation,
    build_observation_from_event,
)
from app.fhir.workflow_bundle import (
    FHIRBundle,
    build_fhir_bundle_from_event,
)


REPO_ROOT = Path(__file__).resolve().parents[2]

DATASET_PATH = (
    REPO_ROOT
    / "data"
    / "generated"
    / "synthetic_icu_workflow.csv"
)

SAMPLE_BUNDLE_PATH = (
    REPO_ROOT
    / "examples"
    / "sample_fhir_bundle.json"
)


class RejectedEventRecord(BaseModel):
    """Audit record for a synthetic event rejected by strict FHIR validation."""

    event_id: str
    escalation_state: str
    reason: str


class StrictBundleExportSummary(BaseModel):
    """Structured audit summary of strict dataset-to-FHIR Bundle export."""

    total_events: int
    exported_count: int
    rejected_count: int
    exported_by_state: dict[str, int] = Field(default_factory=dict)
    rejected_by_state: dict[str, int] = Field(default_factory=dict)
    rejected_events: list[RejectedEventRecord] = Field(default_factory=list)


class StrictBundleExportResult(BaseModel):
    """Strict batch export output: valid FHIR Bundles plus rejection audit summary."""

    bundles: list[FHIRBundle] = Field(default_factory=list)
    summary: StrictBundleExportSummary


def load_synthetic_events() -> list[dict]:
    """
    Load the reproducible synthetic ICU workflow dataset.
    """

    if not DATASET_PATH.exists():
        raise FileNotFoundError(
            f"Synthetic dataset not found: {DATASET_PATH}"
        )

    dataframe = pd.read_csv(DATASET_PATH)

    return dataframe.to_dict(orient="records")


def build_observations_from_dataset() -> list[FHIRObservation]:
    """
    Convert every synthetic workflow event into
    a FHIR Observation.
    """

    events = load_synthetic_events()

    return [
        build_observation_from_event(event)
        for event in events
    ]


def export_workflow_bundles_from_dataset(
    events: list[dict] | None = None,
) -> StrictBundleExportResult:
    """
    Deterministically export state-consistent synthetic workflow events into
    3-resource HL7 FHIR R4 collection Bundles (Patient, Observation, Task).

    Events that fail strict Task state/timestamp validation are never coerced;
    they are recorded in the returned audit summary with their rejection reason.
    """

    source_events = (
        load_synthetic_events() if events is None else events
    )

    bundles: list[FHIRBundle] = []
    exported_by_state: Counter[str] = Counter()
    rejected_by_state: Counter[str] = Counter()
    rejected_events: list[RejectedEventRecord] = []

    for event in source_events:
        state = str(event.get("escalation_state", ""))
        event_id = str(event.get("event_id", ""))

        try:
            bundle = build_fhir_bundle_from_event(event)
        except ValueError as exc:
            rejected_by_state[state] += 1
            rejected_events.append(
                RejectedEventRecord(
                    event_id=event_id,
                    escalation_state=state,
                    reason=str(exc),
                )
            )
            continue

        bundles.append(bundle)
        exported_by_state[state] += 1

    summary = StrictBundleExportSummary(
        total_events=len(source_events),
        exported_count=len(bundles),
        rejected_count=len(rejected_events),
        exported_by_state=dict(sorted(exported_by_state.items())),
        rejected_by_state=dict(sorted(rejected_by_state.items())),
        rejected_events=rejected_events,
    )

    return StrictBundleExportResult(
        bundles=bundles,
        summary=summary,
    )


def serialize_fhir_bundle(bundle: FHIRBundle) -> str:
    """Serialize a FHIRBundle to deterministic, standards-shaped JSON."""

    return (
        json.dumps(
            bundle.model_dump(
                by_alias=True,
                exclude_none=True,
            ),
            indent=2,
        )
        + "\n"
    )


def build_first_valid_sample_bundle(
    events: list[dict] | None = None,
) -> FHIRBundle:
    """Return the first state-consistent Completed FHIR Bundle from the dataset."""

    source_events = (
        load_synthetic_events() if events is None else events
    )

    for event in source_events:
        if str(event.get("escalation_state", "")) != "Completed":
            continue
        return build_fhir_bundle_from_event(event)

    raise ValueError("No state-consistent Completed event found in dataset.")


def write_sample_bundle(
    output_path: Path = SAMPLE_BUNDLE_PATH,
) -> Path:
    """Write the first state-consistent Completed event Bundle to JSON."""

    bundle = build_first_valid_sample_bundle()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        serialize_fhir_bundle(bundle),
        encoding="utf-8",
        newline="\n",
    )
    return output_path
