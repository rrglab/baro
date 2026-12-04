"""BARO pre-action observation: measured state against a versioned baseline.

This is evidence, not a proposed-action classification or authorization.
The external source and baseline still need independent verification.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum
from math import isfinite
from typing import Mapping, Sequence


class NormalityStatus(str, Enum):
    NORMAL = "NORMAL"
    DEVIATION = "DEVIATION"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


@dataclass(frozen=True)
class NormalityObservationV1:
    observation_id: str
    subject_ref: str
    metric_ref: str
    baseline_ref: str
    baseline_version: str
    observed_at: datetime
    observed_value: float | None
    baseline_low: float | None
    baseline_high: float | None
    status: NormalityStatus
    evidence_refs: tuple[str, ...]
    missing_fields: tuple[str, ...]
    unhealthy_sources: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": "baro.normality_observation.v1",
            "observation_id": self.observation_id,
            "subject_ref": self.subject_ref,
            "metric_ref": self.metric_ref,
            "baseline_ref": self.baseline_ref,
            "baseline_version": self.baseline_version,
            "observed_at": self.observed_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "observed_value": self.observed_value,
            "baseline_low": self.baseline_low,
            "baseline_high": self.baseline_high,
            "status": self.status.value,
            "evidence_refs": list(self.evidence_refs),
            "missing_fields": list(self.missing_fields),
            "unhealthy_sources": list(self.unhealthy_sources),
        }


def observe_normality(
    *, observation_id: str, subject_ref: str, metric_ref: str,
    baseline_ref: str, baseline_version: str, observed_at: datetime,
    observed_value: float | None, baseline_low: float | None,
    baseline_high: float | None, evidence_refs: Sequence[str] = (),
    source_health: Sequence[Mapping[str, str]] = (),
    required_sources: Sequence[str] = (),
) -> NormalityObservationV1:
    """Classify an *observed* value, never a hypothetical proposed action."""
    if any(not isinstance(v, str) or not v.strip() for v in (
        observation_id, subject_ref, metric_ref, baseline_ref, baseline_version,
    )):
        raise ValueError("nonempty observation and baseline identities are required")
    if not isinstance(observed_at, datetime) or observed_at.tzinfo is None or observed_at.utcoffset() is None:
        raise ValueError("observed_at must be timezone-aware")
    for value in (observed_value, baseline_low, baseline_high):
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value)):
            raise ValueError("normality values must be finite numbers")
    if baseline_low is not None and baseline_high is not None and baseline_low > baseline_high:
        raise ValueError("invalid baseline interval")

    missing = tuple(name for name, value in (
        ("observed_value", observed_value), ("baseline_low", baseline_low),
        ("baseline_high", baseline_high),
    ) if value is None)
    refs = tuple(sorted(set(ref for ref in evidence_refs if isinstance(ref, str) and ref.strip())))
    if not refs:
        missing = (*missing, "evidence_refs")
    health = {
        item.get("source_id", ""): str(item.get("status", "UNKNOWN")).upper()
        for item in source_health
    }
    unhealthy = tuple(sorted({source for source in required_sources if health.get(source) not in ("HEALTHY", "OK")}))
    if missing or unhealthy:
        status = NormalityStatus.INSUFFICIENT_EVIDENCE
    elif baseline_low <= observed_value <= baseline_high:
        status = NormalityStatus.NORMAL
    else:
        status = NormalityStatus.DEVIATION
    return NormalityObservationV1(
        observation_id, subject_ref, metric_ref, baseline_ref, baseline_version,
        observed_at, observed_value, baseline_low, baseline_high, status,
        refs, missing, unhealthy,
    )
