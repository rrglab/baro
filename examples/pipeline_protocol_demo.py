from datetime import datetime, timezone
from pprint import pprint

from valo_baro.pipeline import PipelineSignal, PipelineStage, create_receipt, route_signal


signal = PipelineSignal(
    signal_id="ted-grid-transformer-001",
    source="ted-eu",
    family="infrastructure-procurement",
    observed_at=datetime.now(timezone.utc),
    stage=PipelineStage.SCORED,
    summary="Transformer procurement signal elevated relative to baseline.",
    score=2.14,
    confidence=0.86,
    source_refs=("ted:notice:demo",),
)

route, reasons = route_signal(signal)
receipt = create_receipt(signal, route, reasons)

pprint(signal)
pprint(receipt.to_dict())
from valo_baro.pipeline.protocol import verify_receipt
assert verify_receipt(signal, receipt)
