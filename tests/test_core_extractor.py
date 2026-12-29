"""Unit tests for offline .epcb2 geometry parsing, layout SI metrics, and external .eprj3 core extraction."""
from __future__ import annotations

from pathlib import Path
import unittest

from dupontzero.core_extractor import compute_layout_metrics, extract_core_board_spec, parse_epcb2_geometry
from dupontzero.mate_solver import solve_mating, verify_lock_guard


class TestCoreExtractorAndMetrics(unittest.TestCase):
    def test_external_eprj3_offline_extraction_and_metrics(self) -> None:
        ext_eprj = Path("examples/external_stm32_core_40p/external_stm32_core_40p.eprj3")
        self.assertTrue(ext_eprj.is_file(), f"Missing fixture: {ext_eprj}")

        geom = parse_epcb2_geometry(ext_eprj)
        self.assertEqual(geom["layer_phys_count"], 4)
        self.assertEqual(geom["copper_layer_ids"], [1, 2, 15, 16])

        metrics = compute_layout_metrics(geom)
        self.assertTrue(metrics["fits_jlc_100x100_free"])
        self.assertEqual(metrics["copper_layers"], 4)
        self.assertEqual(metrics["close_parallel_crosstalk_mm"], 0.0)

        spec = extract_core_board_spec(ext_eprj)
        self.assertEqual(len(spec.pins), 40)
        mated = solve_mating(spec, 1600.0, 1600.0, 0.0, mount="bottom_plug")
        lg = verify_lock_guard(mated["lock_guard"], mated["pins"])
        self.assertTrue(lg["passed"])
        self.assertEqual(lg["max_delta_mil"], 0.0)

    def test_heterogeneous_30p_900mil_external_eprj3_with_usbc(self) -> None:
        """Prove arbitrary non-40P/non-600mil external geometry extraction & Type-C filtering (30P 2x15P, 900 mil)."""
        ext_30p = Path("examples/external_esp32_30p_900mil/external_esp32_30p_900mil.eprj3")
        self.assertTrue(ext_30p.is_file(), f"Missing 30P fixture: {ext_30p}")

        spec = extract_core_board_spec(ext_30p)
        self.assertEqual(len(spec.pins), 30)
        self.assertEqual(sorted({p.header for p in spec.pins}), ["J_L15", "J_R15"])
        xs = sorted({round(p.x_mil, 1) for p in spec.pins})
        self.assertEqual(xs, [-450.0, 450.0])  # 900.0 mil row spacing!
        self.assertEqual(spec.usb_edge, "south")
        self.assertIn("EN", {p.signal for p in spec.pins})
        self.assertIn("3V3", {p.signal for p in spec.pins})

        mated = solve_mating(spec, 1600.0, 1600.0, 0.0, mount="bottom_plug")
        lg = verify_lock_guard(mated["lock_guard"], mated["pins"])
        self.assertTrue(lg["passed"])
        self.assertEqual(lg["max_delta_mil"], 0.0)
        self.assertIsNotNone(mated["usb_keepout"])


if __name__ == "__main__":
    unittest.main()
