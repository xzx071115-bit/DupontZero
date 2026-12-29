"""Regression unit tests for TrueGate DRC schema parsing, unit calibration, RF keepout, and SilkGuard S1-S4."""
from __future__ import annotations

import unittest

from dupontzero.true_gate import _extract_drc_items, analyze_geometry_dfm


class TestTrueGateDrcSchemaRegression(unittest.TestCase):
    """Ensure future JLCEDA Pro CLI return-schema changes can NEVER cause a silent false-pass."""

    def test_real_jlceda_4_1_128_violations_schema(self) -> None:
        raw = {
            "state": "failed",
            "totalCount": 2,
            "failedItems": 0,
            "violations": [
                {"errorType": "Safe Spacing", "minDistance": 0.0, "clearance": 0.40157, "layerIds": [1]},
                {"errorType": "Safe Spacing", "minDistance": 0.3934, "clearance": 0.6, "layerIds": [2]},
            ],
            "groups": [],
        }
        items = _extract_drc_items(raw)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["minDistance_mil_calibrated"], 0.0)
        self.assertEqual(items[0]["clearance_mil_calibrated"], 4.016)
        self.assertEqual(items[1]["minDistance_mil_calibrated"], 3.934)
        self.assertEqual(items[1]["clearance_mil_calibrated"], 6.0)

    def test_fail_closed_when_state_failed_with_unparsed_structure(self) -> None:
        raw = {"state": "failed", "totalCount": 5, "unknownFutureKey": [{"id": 1}]}
        items = _extract_drc_items(raw)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["errorType"], "DRC_FAILED_UNPARSED")

    def test_passed_state_returns_empty(self) -> None:
        raw = {"state": "passed", "totalCount": 0, "violations": [], "groups": []}
        self.assertEqual(_extract_drc_items(raw), [])

    def test_legacy_groups_and_list_schemas(self) -> None:
        self.assertEqual(len(_extract_drc_items({"list": [{"minDistance": 0.5}]})), 1)
        self.assertEqual(len(_extract_drc_items({"groups": [{"items": [{"minDistance": 0.5}]}]})), 1)

    def test_dfm_silkguard_rf_and_diff_pair(self) -> None:
        dfm = analyze_geometry_dfm(
            pads=[{"ref": "U1", "pin": "1", "net": "3V3", "layer": 1, "x": 100.0, "y": 100.0, "pad": ["RECT", 30, 50], "hole": 0}],
            vias=[
                {"id": "v1", "net": "GND", "x": 200.0, "y": 200.0, "drill": 12.0, "diameter": 20.0},
                {"id": "v2", "net": "3V3", "x": 220.0, "y": 200.0, "drill": 12.0, "diameter": 20.0},
                {"id": "v_rf", "net": "GND", "x": 1800.0, "y": 3200.0, "drill": 12.0, "diameter": 20.0},
            ],
            lines=[
                {"id": "l1", "net": "USB_DP", "layer": 1, "width": 5.0, "x1": 0, "y1": 0, "x2": 100, "y2": 0},
                {"id": "l2", "net": "USB_DM", "layer": 1, "width": 5.5, "x1": 0, "y1": 20, "x2": 100, "y2": 20},
            ],
            strings=[
                {"id": "s1", "text": "U1", "layer": 3, "x": 95.0, "y": 95.0, "fontSize": 38.0, "lineWidth": 7.0, "rotation": 0, "alignMode": 3},
                {"id": "s2", "text": "R1", "layer": 3, "x": 500.0, "y": 500.0, "fontSize": 22.0, "lineWidth": 4.0, "rotation": 0, "alignMode": 3},
                {"id": "s3", "text": "RST", "layer": 3, "x": 700.0, "y": 700.0, "fontSize": 40.0, "lineWidth": 6.0, "rotation": 0, "alignMode": 3},
                {"id": "s4", "text": "SW2", "layer": 3, "x": 710.0, "y": 710.0, "fontSize": 40.0, "lineWidth": 6.0, "rotation": 180, "alignMode": 3},
            ],
            rf_antenna_keepout={"edge": "north", "min_x_mil": 1210.0, "max_x_mil": 2390.0, "min_y_mil": 2940.0, "max_y_mil": 3420.0},
        )
        self.assertEqual(dfm["hole_to_hole_violation_count"], 1)
        self.assertEqual(len(dfm["diff_pair_asymmetry"]), 1)
        self.assertEqual(dfm["rf_keepout_violation_count"], 1)
        self.assertEqual(dfm["silk_over_pad_count"], 1)
        self.assertEqual(dfm["silk_too_small_count"], 1)
        self.assertEqual(dfm["silk_to_silk_overlap_count"], 1)
        self.assertEqual(dfm["silk_inverted_count"], 1)


if __name__ == "__main__":
    unittest.main()
