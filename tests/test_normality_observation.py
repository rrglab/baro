"""Evidence-only BARO normality contract tests."""
from datetime import datetime, timezone
import unittest

from valo_baro.normality_observation import NormalityStatus, observe_normality


def sample(**override):
    values = dict(observation_id="baro:1", subject_ref="device:7",
                  metric_ref="temperature", baseline_ref="baseline:7",
                  baseline_version="v4", observed_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
                  observed_value=-18, baseline_low=-22, baseline_high=-16,
                  evidence_refs=("source:temp:1",),
                  source_health=({"source_id":"thermometer", "status":"HEALTHY"},),
                  required_sources=("thermometer",))
    values.update(override)
    return observe_normality(**values)


class NormalityObservationTests(unittest.TestCase):
    def test_normal_and_source_bound(self):
        report = sample()
        self.assertEqual(report.status, NormalityStatus.NORMAL)
        self.assertEqual(report.to_dict()["baseline_version"], "v4")
        self.assertNotIn("decision", report.to_dict())

    def test_deviation_is_not_execution_refusal(self):
        self.assertEqual(sample(observed_value=-25).status, NormalityStatus.DEVIATION)

    def test_insufficient_evidence(self):
        for changes in (dict(evidence_refs=()), dict(observed_value=None),
                        dict(source_health=()),
                        dict(source_health=({"source_id":"thermometer", "status":"DOWN"},))):
            with self.subTest(changes=changes):
                self.assertEqual(sample(**changes).status, NormalityStatus.INSUFFICIENT_EVIDENCE)

    def test_invalid_values_rejected(self):
        for changes in (dict(baseline_low=-10,baseline_high=-20),
                        dict(observed_at=datetime(2026,11,1)),
                        dict(observed_value=float("nan"))):
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    sample(**changes)


if __name__ == "__main__":
    unittest.main()
