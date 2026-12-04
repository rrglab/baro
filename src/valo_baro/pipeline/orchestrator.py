"""BARO Agent Pipeline Orchestrator.

Enforces the 6-stage pipeline protocol:
FETCHED → NORMALIZED → SCORED → INTERPRETED → ROUTED → RECEIPTED

All data transformations flow through this orchestrator to ensure
deterministic stage progression and audit trail generation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import functools
from pathlib import Path
from typing import Any, Callable

from valo_baro.pipeline.protocol import (
    PipelineReceipt,
    PipelineSignal,
    PipelineStage,
    Route,
    create_receipt,
    route_signal,
    validate_transition,
)
from valo_baro.telemetry import PipelineTracer


def _traced(stage: str) -> Callable:
    """Decorator: emit an OTel span per pipeline stage when tracing is enabled."""

    def decorator(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapper(self: "PipelineOrchestrator", *args: Any, **kwargs: Any) -> Any:
            if self._tracer is None or not self._tracer.enabled:
                return fn(self, *args, **kwargs)
            with self._tracer.span(stage, {"pipeline.stage": stage}):
                return fn(self, *args, **kwargs)

        return wrapper

    return decorator


@dataclass
class PipelineTrace:
    """Audit trail of a signal's journey through the 6-stage pipeline."""

    signal_id: str
    source: str
    family: str
    observed_at: datetime
    stages_completed: list[PipelineStage] = field(default_factory=list)
    receipts: list[PipelineReceipt] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def add_stage(self, stage: PipelineStage) -> None:
        """Record completion of a pipeline stage."""
        if self.stages_completed:
            current = self.stages_completed[-1]
            if not validate_transition(current, stage):
                raise ValueError(
                    f"Invalid stage transition: {current} → {stage}"
                )
        self.stages_completed.append(stage)

    def add_receipt(self, receipt: PipelineReceipt) -> None:
        """Record a generated receipt."""
        self.receipts.append(receipt)

    def add_error(self, error: str) -> None:
        """Record a processing error."""
        self.errors.append(error)

    def is_valid(self) -> bool:
        """Check if all 6 stages were completed."""
        return len(self.stages_completed) == 6


class PipelineOrchestrator:
    """Enforces deterministic 6-stage BARO pipeline protocol."""

    def __init__(self, tracer: PipelineTracer | None = None):
        self.traces: dict[str, PipelineTrace] = {}
        self.receipts: list[PipelineReceipt] = []
        self._tracer = tracer if tracer is not None else PipelineTracer(None)

    @_traced("STAGE_FETCHED")
    def stage_fetched(
        self,
        signal_id: str,
        source: str,
        family: str,
        summary: str,
        observed_at: datetime,
        source_refs: tuple[str, ...] = (),
        metadata: dict[str, Any] | None = None,
    ) -> PipelineSignal:
        """Stage 1: Create a signal from fetched raw data."""
        trace = PipelineTrace(
            signal_id=signal_id,
            source=source,
            family=family,
            observed_at=observed_at,
        )
        trace.add_stage(PipelineStage.FETCHED)
        self.traces[signal_id] = trace

        signal = PipelineSignal(
            signal_id=signal_id,
            source=source,
            family=family,
            observed_at=observed_at,
            stage=PipelineStage.FETCHED,
            summary=summary,
            source_refs=source_refs,
            metadata=metadata or {},
        )
        return signal

    @_traced("STAGE_NORMALIZED")
    def stage_normalized(
        self,
        signal: PipelineSignal,
        normalized_summary: str,
    ) -> PipelineSignal:
        """Stage 2: Normalize the signal to standard schema."""
        trace = self.traces[signal.signal_id]
        trace.add_stage(PipelineStage.NORMALIZED)

        return PipelineSignal(
            signal_id=signal.signal_id,
            source=signal.source,
            family=signal.family,
            observed_at=signal.observed_at,
            stage=PipelineStage.NORMALIZED,
            summary=normalized_summary,
            source_refs=signal.source_refs,
            confidence=signal.confidence,
            metadata=signal.metadata,
        )

    @_traced("STAGE_SCORED")
    def stage_scored(
        self,
        signal: PipelineSignal,
        score: float | None,
        confidence: float = 1.0,
    ) -> PipelineSignal:
        """Stage 3: Score the signal using SPI red-flag model."""
        trace = self.traces[signal.signal_id]
        trace.add_stage(PipelineStage.SCORED)

        return PipelineSignal(
            signal_id=signal.signal_id,
            source=signal.source,
            family=signal.family,
            observed_at=signal.observed_at,
            stage=PipelineStage.SCORED,
            summary=signal.summary,
            score=score,
            confidence=confidence,
            source_refs=signal.source_refs,
            metadata=signal.metadata,
        )

    @_traced("STAGE_INTERPRETED")
    def stage_interpreted(
        self,
        signal: PipelineSignal,
        interpretation: str,
    ) -> PipelineSignal:
        """Stage 4: Interpret the scored signal for context."""
        trace = self.traces[signal.signal_id]
        trace.add_stage(PipelineStage.INTERPRETED)

        metadata = signal.metadata.copy()
        metadata["interpretation"] = interpretation
        return PipelineSignal(
            signal_id=signal.signal_id,
            source=signal.source,
            family=signal.family,
            observed_at=signal.observed_at,
            stage=PipelineStage.INTERPRETED,
            summary=signal.summary,
            score=signal.score,
            confidence=signal.confidence,
            source_refs=signal.source_refs,
            metadata=metadata,
        )

    @_traced("STAGE_ROUTED")
    def stage_routed(
        self,
        signal: PipelineSignal,
        alert_threshold: float = 1.96,
        escalate_threshold: float = 2.5,
        min_confidence: float = 0.5,
    ) -> tuple[PipelineSignal, Route]:
        """Stage 5: Route the signal to an attention level."""
        trace = self.traces[signal.signal_id]
        trace.add_stage(PipelineStage.ROUTED)

        route, reasons = route_signal(
            signal,
            alert_threshold=alert_threshold,
            escalate_threshold=escalate_threshold,
            min_confidence=min_confidence,
        )

        routed_signal = PipelineSignal(
            signal_id=signal.signal_id,
            source=signal.source,
            family=signal.family,
            observed_at=signal.observed_at,
            stage=PipelineStage.ROUTED,
            summary=f"[{route}] {signal.summary}",
            score=signal.score,
            confidence=signal.confidence,
            source_refs=signal.source_refs,
            metadata={**signal.metadata, "route": route.value, "reasons": reasons},
        )

        return routed_signal, route

    @_traced("STAGE_RECEIPTED")
    def stage_receipted(
        self,
        signal: PipelineSignal,
        route: Route,
    ) -> PipelineReceipt:
        """Stage 6: Create an immutable receipt for audit trail."""
        trace = self.traces[signal.signal_id]
        trace.add_stage(PipelineStage.RECEIPTED)

        reasons = tuple(signal.metadata.get("reasons", []))
        receipt = create_receipt(
            signal,
            route,
            reasons,
            now=datetime.now(timezone.utc),
        )

        trace.add_receipt(receipt)
        self.receipts.append(receipt)

        return receipt

    @_traced("PROCESS_SIGNAL")
    def process_signal(
        self,
        signal_id: str,
        source: str,
        family: str,
        observed_at: datetime,
        summary: str,
        raw_value: float,
        source_refs: tuple[str, ...] = (),
    ) -> PipelineReceipt:
        """Process a signal through all 6 stages.

        This is the happy path: FETCHED → NORMALIZED → SCORED → INTERPRETED → ROUTED → RECEIPTED.
        """
        # Stage 1: FETCHED
        signal = self.stage_fetched(
            signal_id=signal_id,
            source=source,
            family=family,
            summary=summary,
            observed_at=observed_at,
            source_refs=source_refs,
        )

        # Stage 2: NORMALIZED (value passes through as-is in MVP)
        signal = self.stage_normalized(signal, summary)

        # Stage 3: SCORED (use raw value as z-score approximation)
        signal = self.stage_scored(signal, score=raw_value, confidence=1.0)

        # Stage 4: INTERPRETED
        interpretation = f"Pressure level: {raw_value:.2f}σ from baseline"
        signal = self.stage_interpreted(signal, interpretation)

        # Stage 5: ROUTED
        routed_signal, route = self.stage_routed(signal)

        # Stage 6: RECEIPTED
        receipt = self.stage_receipted(routed_signal, route)

        return receipt

    def get_trace(self, signal_id: str) -> PipelineTrace | None:
        """Retrieve audit trace for a signal."""
        return self.traces.get(signal_id)

    def save_receipts(self, output_path: Path) -> None:
        """Save all receipts to a file for audit."""
        output_path.parent.mkdir(parents=True, exist_ok=True)
        import json

        receipts_data = [r.to_dict() for r in self.receipts]
        with open(output_path, "w") as f:
            json.dump(receipts_data, f, indent=2, default=str)
