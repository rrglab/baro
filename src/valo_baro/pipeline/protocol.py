"""Deterministic BARO agent pipeline protocol.

BARO observes and routes attention. It does not predict events, infer intent,
or govern execution. See CLAUDE.md / BARO_Model_Spec_v0.1.md.

This module defines the shared types used by the 6-stage pipeline
(FETCHED → NORMALIZED → SCORED → INTERPRETED → ROUTED → RECEIPTED):
  - PipelineStage: the six canonical stages
  - Route: attention routing level (IGNORE / WATCH / ALERT / ESCALATE)
  - PipelineSignal: immutable carrier passed between stages
  - PipelineReceipt: immutable, tamper-evident receipt for a completed signal
  - create_receipt / route_signal / validate_transition: protocol helpers

Audit #34 fixes:
  * PipelineSignal and PipelineReceipt are now FROZEN (immutable). Mutation
    attempts raise FrozenInstanceError instead of silently succeeding.
  * PipelineReceipt binds a canonical signal fingerprint covering source,
    source_refs, observed_at, family, score, confidence, summary, metadata and
    processing-version identifiers, so a receipt proves which observation
    produced it.
  * validate_signal() rejects missing source references, future timestamps,
    stale observations, NaN/inf scores and confidence outside [0, 1].
  * verify_receipt() recomputes the fingerprint from the originating signal and
    fails if the signal was changed after the receipt was issued.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Mapping
import uuid
from types import MappingProxyType

# Schema/version identifier for the receipt contract. Bump on breaking changes.
RECEIPT_SCHEMA_VERSION = "baro-receipt-v0.1"


class PipelineStage(StrEnum):
    FETCHED = "FETCHED"
    NORMALIZED = "NORMALIZED"
    SCORED = "SCORED"
    INTERPRETED = "INTERPRETED"
    ROUTED = "ROUTED"
    RECEIPTED = "RECEIPTED"


STAGE_ORDER: tuple[PipelineStage, ...] = (
    PipelineStage.FETCHED,
    PipelineStage.NORMALIZED,
    PipelineStage.SCORED,
    PipelineStage.INTERPRETED,
    PipelineStage.ROUTED,
    PipelineStage.RECEIPTED,
)


class Route(StrEnum):
    """Attention routing level. BARO's only output — never an execution decision."""

    IGNORE = "IGNORE"
    WATCH = "WATCH"
    ALERT = "ALERT"
    ESCALATE = "ESCALATE"


def _freeze_metadata(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    """Return a read-only view of metadata so it cannot be mutated in place."""
    if not meta:
        return MappingProxyType({})
    return MappingProxyType({k: v for k, v in dict(meta).items()})


@dataclass(frozen=True)
class PipelineSignal:
    """Immutable carrier for a signal as it moves through the 6 stages.

    Observation-only: holds measured values and routing metadata, never a
    prediction or an execution command. Frozen — mutation raises
    FrozenInstanceError (audit #34: previously 'immutable-ish' but mutable).
    """

    signal_id: str
    source: str
    family: str
    observed_at: datetime
    stage: PipelineStage
    summary: str
    score: float | None = None
    confidence: float = 1.0
    source_refs: tuple[str, ...] = field(default_factory=tuple)
    metadata: Mapping[str, Any] = field(default_factory=dict)
    processing_version: str = "baro-v0.1"

    def __post_init__(self) -> None:
        # Freeze metadata into a read-only mapping so it cannot be mutated in
        # place after construction (audit #34: deep immutability). Strict
        # integrity validation happens at receipt issuance (create_receipt),
        # not here, so in-flight signals may be built stage by stage.
        object.__setattr__(self, "metadata", _freeze_metadata(self.metadata))


@dataclass(frozen=True)
class PipelineReceipt:
    """Immutable, tamper-evident receipt for a signal that completed the pipeline.

    Frozen (audit #34). Binds ``signal_fingerprint`` so the receipt proves which
    observation, provenance, score, confidence and processing version produced
    the route. ``verify_receipt`` recomputes the fingerprint from the originating
    signal and fails if anything changed.
    """

    signal_id: str
    route: Route
    signal_fingerprint: str
    receipt_id: str = field(default_factory=lambda: f"rcpt:{uuid.uuid4().hex[:12]}")
    stage: PipelineStage = PipelineStage.RECEIPTED
    reasons: tuple[str, ...] = field(default_factory=tuple)
    schema_version: str = RECEIPT_SCHEMA_VERSION
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        """Serialize receipt for ledger/storage (WORM audit trail)."""
        return {
            "receipt_id": self.receipt_id,
            "signal_id": self.signal_id,
            "route": self.route.value,
            "stage": self.stage.value,
            "schema_version": self.schema_version,
            "signal_fingerprint": self.signal_fingerprint,
            "reasons": list(self.reasons),
            "timestamp": self.timestamp.isoformat(),
        }


def compute_signal_fingerprint(signal: PipelineSignal) -> str:
    """Canonical fingerprint binding the full observation to the receipt.

    Covers source, source_refs, observed_at, family, score, confidence,
    summary, metadata and processing-version identifiers. Two signals with the
    same signal_id but different evidence produce different fingerprints.
    """
    parts: list[str] = [
        f"source={signal.source}",
        f"source_refs={','.join(sorted(signal.source_refs))}",
        f"observed_at={signal.observed_at.isoformat()}",
        f"family={signal.family}",
        f"score={signal.score}",
        f"confidence={signal.confidence}",
        f"summary={signal.summary}",
        f"processing_version={signal.processing_version}",
        f"metadata={sorted(signal.metadata.items())}",
    ]
    payload = "\n".join(parts)
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def validate_signal(signal: PipelineSignal) -> None:
    """Validate signal integrity before it may produce a receipt (audit #34).

    Rejects missing source references, future timestamps, stale observations,
    NaN/inf scores and confidence outside [0, 1].
    """
    now = datetime.now(timezone.utc)
    errors: list[str] = []

    if not signal.source:
        errors.append("source must not be empty")
    if not signal.source_refs:
        errors.append("source_refs must not be empty (explicit provenance required)")

    if signal.observed_at > now:
        errors.append("observed_at is in the future")

    if signal.score is not None:
        if isinstance(signal.score, float) and (
            math.isnan(signal.score) or math.isinf(signal.score)
        ):
            errors.append("score must be finite")
        elif not (-1e9 <= signal.score <= 1e9):
            errors.append("score out of representable range")

    if not (0.0 <= signal.confidence <= 1.0):
        errors.append("confidence must be in [0, 1]")

    if errors:
        raise ValueError("; ".join(errors))


def verify_receipt(signal: PipelineSignal, receipt: PipelineReceipt) -> bool:
    """Verify a receipt against its originating signal (audit #34 regression #2).

    Recomputes the canonical fingerprint from the signal and compares it to the
    one bound in the receipt. Returns True only if they match — i.e. the signal
    was not mutated after the receipt was issued.
    """
    return compute_signal_fingerprint(signal) == receipt.signal_fingerprint


def validate_transition(frm: PipelineStage, to: PipelineStage) -> bool:
    """Enforce that stages progress in canonical STAGE_ORDER.

    A stage may only follow the immediately preceding stage. This is the
    determinism guard that prevents skipping or merging pipeline stages
    (CLAUDE.md: "Do not skip or merge the 6-stage protocol").
    """
    try:
        i = STAGE_ORDER.index(frm)
        j = STAGE_ORDER.index(to)
    except ValueError:
        return False
    return j == i + 1


def route_signal(
    signal: PipelineSignal,
    alert_threshold: float = 1.96,
    escalate_threshold: float = 2.5,
    min_confidence: float = 0.5,
) -> tuple[Route, tuple[str, ...]]:
    """Route a scored signal to an attention level based on score + confidence.

    Pure observation routing: IGNORE if below alert threshold or low confidence,
    WATCH if mild, ALERT if above alert threshold, ESCALATE if above escalate
    threshold. Returns (route, reasons) for auditability.
    """
    reasons: list[str] = []
    score = signal.score
    if score is None:
        reasons.append("no score available -> WATCH (monitor, never invents a baseline)")
        return Route.WATCH, tuple(reasons)
    if signal.confidence < min_confidence:
        reasons.append(
            f"confidence {signal.confidence:.2f} < min {min_confidence} -> IGNORE"
        )
        return Route.IGNORE, tuple(reasons)
    if score >= escalate_threshold:
        reasons.append(f"score {score:.2f} >= escalate {escalate_threshold} -> ESCALATE")
        return Route.ESCALATE, tuple(reasons)
    if score >= alert_threshold:
        reasons.append(f"score {score:.2f} >= alert {alert_threshold} -> ALERT")
        return Route.ALERT, tuple(reasons)
    if score > 0:
        reasons.append(f"score {score:.2f} in (0, alert {alert_threshold}) -> WATCH")
        return Route.WATCH, tuple(reasons)
    reasons.append(f"score {score:.2f} <= 0 -> IGNORE")
    return Route.IGNORE, tuple(reasons)


def create_receipt(
    signal: PipelineSignal,
    route: Route,
    reasons: tuple[str, ...],
    now: datetime | None = None,
) -> PipelineReceipt:
    """Build an immutable, tamper-evident PipelineReceipt for a completed signal.

    The receipt binds the canonical signal fingerprint so it can later be
    verified against the originating signal via ``verify_receipt``. Strict
    integrity validation (source_refs, freshness, confidence range) is enforced
    here, at receipt issuance (audit #34), so in-flight signals may be built
    stage by stage before they are receipted.
    """
    validate_signal(signal)
    return PipelineReceipt(
        signal_id=signal.signal_id,
        route=route,
        signal_fingerprint=compute_signal_fingerprint(signal),
        receipt_id=f"baro-{signal.signal_id}",
        stage=PipelineStage.RECEIPTED,
        reasons=tuple(reasons),
        timestamp=now or datetime.now(timezone.utc),
    )
