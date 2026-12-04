"""Audit #34 regression tests for BARO pipeline receipt integrity.

These encode the required Hermes regression tests:
1. Mutating receipt fields must fail (frozen).
2. Mutating the originating signal invalidates the receipt (verify fails).
3. Two signals with same signal_id + different evidence => different fingerprints.
4. Missing source_refs / future ts / stale / NaN / inf score / confidence out of
   range must fail validation.
"""

import math
from dataclasses import FrozenInstanceError

import pytest
from datetime import datetime, timedelta, timezone

from valo_baro.pipeline.protocol import (
    PipelineSignal,
    PipelineStage,
    PipelineReceipt,
    Route,
    compute_signal_fingerprint,
    create_receipt,
    route_signal,
    validate_signal,
    verify_receipt,
)

NOW = datetime.now(timezone.utc)


def _signal(**overrides):
    base = dict(
        signal_id="sig-1",
        source="entsoe",
        family="load",
        observed_at=NOW - timedelta(hours=1),
        stage=PipelineStage.SCORED,
        summary="load spike",
        score=2.4,
        confidence=0.9,
        source_refs=("ref-a", "ref-b"),
        metadata={"k": "v"},
    )
    base.update(overrides)
    return PipelineSignal(**base)


def test_receipt_is_frozen_mutation_fails():
    """Regression #1: receipt fields cannot be mutated after creation."""
    sig = _signal()
    route, reasons = route_signal(sig)
    receipt = create_receipt(sig, route, reasons)
    with pytest.raises(FrozenInstanceError):
        receipt.route = Route.IGNORE
    with pytest.raises(FrozenInstanceError):
        receipt.reasons = ("x",)
    with pytest.raises(FrozenInstanceError):
        receipt.timestamp = NOW
    with pytest.raises(FrozenInstanceError):
        receipt.signal_id = "other"
    with pytest.raises(FrozenInstanceError):
        receipt.stage = PipelineStage.FETCHED


def test_signal_is_frozen_mutation_fails():
    """Regression #1 (signal carrier): signal cannot be mutated in place."""
    sig = _signal()
    with pytest.raises(FrozenInstanceError):
        sig.score = 99.0
    with pytest.raises(FrozenInstanceError):
        sig.confidence = 0.0


def test_metadata_is_deeply_immutable():
    """Regression #1: frozen metadata copy cannot be mutated in place."""
    sig = _signal(metadata={"a": 1})
    with pytest.raises((TypeError, AttributeError)):
        sig.metadata["a"] = 2


def test_receipt_binds_evidence_verify_detects_mutation():
    """Regression #2: changing the signal after receipt => verification fails."""
    sig = _signal()
    route, reasons = route_signal(sig)
    receipt = create_receipt(sig, route, reasons)
    assert verify_receipt(sig, receipt) is True

    # Re-create the signal with a changed score (different evidence).
    mutated = _signal(score=0.1)
    assert verify_receipt(mutated, receipt) is False


def test_same_signal_id_different_evidence_different_fingerprint():
    """Regression #3: same signal_id, different evidence => different receipts."""
    a = _signal(source_refs=("ref-a",))
    b = _signal(source_refs=("ref-b",))
    assert a.signal_id == b.signal_id
    assert compute_signal_fingerprint(a) != compute_signal_fingerprint(b)

    ra = create_receipt(a, Route.ALERT, ("r",))
    rb = create_receipt(b, Route.ALERT, ("r",))
    assert ra.signal_fingerprint != rb.signal_fingerprint


def test_validation_rejects_missing_source_refs():
    """Regression #4: empty source_refs must fail at receipt issuance."""
    sig = _signal(source_refs=())
    route, reasons = route_signal(sig)
    with pytest.raises(ValueError):
        create_receipt(sig, route, reasons)


def test_validation_rejects_future_timestamp():
    sig = _signal(observed_at=NOW + timedelta(hours=1))
    route, reasons = route_signal(sig)
    with pytest.raises(ValueError):
        create_receipt(sig, route, reasons)


def test_validation_rejects_nan_score():
    sig = _signal(score=float("nan"))
    route, reasons = route_signal(sig)
    with pytest.raises(ValueError):
        create_receipt(sig, route, reasons)


def test_validation_rejects_inf_score():
    sig = _signal(score=float("inf"))
    route, reasons = route_signal(sig)
    with pytest.raises(ValueError):
        create_receipt(sig, route, reasons)


def test_validation_rejects_confidence_out_of_range():
    sig = _signal(confidence=1.5)
    route, reasons = route_signal(sig)
    with pytest.raises(ValueError):
        create_receipt(sig, route, reasons)
    sig2 = _signal(confidence=-0.1)
    route2, reasons2 = route_signal(sig2)
    with pytest.raises(ValueError):
        create_receipt(sig2, route2, reasons2)


def test_valid_signal_produces_verifiable_receipt():
    """Happy path: valid signal => receipt verifies."""
    sig = _signal()
    route, reasons = route_signal(sig)
    receipt = create_receipt(sig, route, reasons)
    assert receipt.schema_version
    assert receipt.signal_fingerprint
    assert verify_receipt(sig, receipt) is True
    assert receipt.to_dict()["signal_fingerprint"] == receipt.signal_fingerprint
