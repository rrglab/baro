"""Tests for 6-stage BARO pipeline protocol enforcement."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from valo_baro.pipeline.orchestrator import PipelineOrchestrator, PipelineTrace
from valo_baro.pipeline.protocol import PipelineStage, Route


def test_orchestrator_enforces_stage_order():
    """Verify that stages must progress in strict order."""
    orchestrator = PipelineOrchestrator()

    signal_id = "test-001"
    signal = orchestrator.stage_fetched(
        signal_id=signal_id,
        source="ENTSO-E",
        family="load",
        summary="Test signal",
        observed_at=datetime.now(timezone.utc),
    )

    assert signal.stage == PipelineStage.FETCHED

    # Try to skip NORMALIZED → go straight to SCORED should fail
    trace = orchestrator.traces[signal_id]
    with pytest.raises(ValueError, match="Invalid stage transition"):
        trace.add_stage(PipelineStage.SCORED)


def test_orchestrator_complete_pipeline():
    """Verify complete 6-stage flow produces a receipt."""
    orchestrator = PipelineOrchestrator()

    signal_id = "load-jan-2025"
    receipt = orchestrator.process_signal(
        signal_id=signal_id,
        source="ENTSO-E",
        family="load",
        observed_at=datetime(2025, 1, 15, tzinfo=timezone.utc),
        summary="Load deviation from baseline",
        raw_value=2.3,  # Z-score
        source_refs=("entsoe-load-de", "entsoe-load-fr"),
    )

    assert receipt.signal_id == signal_id
    assert receipt.stage == PipelineStage.RECEIPTED
    assert receipt.route == Route.ALERT  # 2.3σ above alert threshold (1.96)

    # Verify trace is complete
    trace = orchestrator.traces[signal_id]
    assert trace.is_valid()
    assert len(trace.stages_completed) == 6
    assert trace.stages_completed == list(PipelineStage)


def test_orchestrator_routes_by_score():
    """Verify routing decisions based on signal score."""
    orchestrator = PipelineOrchestrator()

    # Test IGNORE route (zero score)
    receipt_ignore = orchestrator.process_signal(
        signal_id="low-001",
        source="test",
        family="test",
        observed_at=datetime.now(timezone.utc),
        summary="No movement",
        raw_value=0.0,
        source_refs=("test-src-ignore",),
    )
    assert receipt_ignore.route == Route.IGNORE

    # Test WATCH route (moderate score)
    receipt_watch = orchestrator.process_signal(
        signal_id="mid-001",
        source="test",
        family="test",
        observed_at=datetime.now(timezone.utc),
        summary="Medium score",
        raw_value=1.0,
        source_refs=("test-src-watch",),
    )
    assert receipt_watch.route == Route.WATCH

    # Test ALERT route (high score)
    receipt_alert = orchestrator.process_signal(
        signal_id="high-001",
        source="test",
        family="test",
        observed_at=datetime.now(timezone.utc),
        summary="High score",
        raw_value=2.2,
        source_refs=("test-src-alert",),
    )
    assert receipt_alert.route == Route.ALERT

    # Test ESCALATE route (very high score)
    receipt_escalate = orchestrator.process_signal(
        signal_id="critical-001",
        source="test",
        family="test",
        observed_at=datetime.now(timezone.utc),
        summary="Critical score",
        raw_value=3.0,
        source_refs=("test-src-escalate",),
    )
    assert receipt_escalate.route == Route.ESCALATE


def test_orchestrator_stage_transitions():
    """Verify each stage transition is properly validated."""
    orchestrator = PipelineOrchestrator()
    now = datetime.now(timezone.utc)

    # Stage 1: FETCHED
    signal = orchestrator.stage_fetched(
        signal_id="transition-test",
        source="test",
        family="test",
        summary="Test",
        observed_at=now,
        source_refs=("test-src-transition",),
    )
    assert signal.stage == PipelineStage.FETCHED

    # Stage 2: NORMALIZED
    signal = orchestrator.stage_normalized(signal, "Normalized test")
    assert signal.stage == PipelineStage.NORMALIZED

    # Stage 3: SCORED
    signal = orchestrator.stage_scored(signal, score=1.5, confidence=0.95)
    assert signal.stage == PipelineStage.SCORED
    assert signal.score == 1.5
    assert signal.confidence == 0.95

    # Stage 4: INTERPRETED
    signal = orchestrator.stage_interpreted(signal, "Interpretation")
    assert signal.stage == PipelineStage.INTERPRETED
    assert "interpretation" in signal.metadata

    # Stage 5: ROUTED
    routed_signal, route = orchestrator.stage_routed(signal)
    assert routed_signal.stage == PipelineStage.ROUTED
    assert route in [Route.IGNORE, Route.WATCH, Route.ALERT, Route.ESCALATE]

    # Stage 6: RECEIPTED
    receipt = orchestrator.stage_receipted(routed_signal, route)
    assert receipt.stage == PipelineStage.RECEIPTED

    # Verify trace
    trace = orchestrator.traces["transition-test"]
    assert trace.is_valid()


def test_orchestrator_receipts_collection():
    """Verify all receipts are collected for audit."""
    orchestrator = PipelineOrchestrator()

    for i in range(5):
        orchestrator.process_signal(
            signal_id=f"signal-{i}",
            source="test",
            family="test",
            observed_at=datetime.now(timezone.utc),
            summary=f"Signal {i}",
            raw_value=float(i) * 0.5,
            source_refs=(f"test-src-{i}",),
        )

    assert len(orchestrator.receipts) == 5
    for receipt in orchestrator.receipts:
        assert receipt.stage == PipelineStage.RECEIPTED
