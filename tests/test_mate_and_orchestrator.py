"""Unit tests for MateSolver X-mirror, LockGuard drift detection, BOMGuard B1-B5, and adaptive BoardProfile."""
from __future__ import annotations

import unittest

from dupontzero.carrier_builder import resolve_design_profile
from dupontzero.mate_solver import (
    builtin_esp32s3_devkitc1,
    builtin_stm32f103c8t6_bluepill,
    check_component_interference,
    solve_mating,
    verify_lock_guard,
)
from dupontzero.pin_orchestrator import audit_bom_reliability, orchestrate_modules, stm32f103c8t6_profile


class TestMateOrchestratorAndProfile(unittest.TestCase):
    def test_bottom_plug_x_mirror_and_drift_trigger(self) -> None:
        spec = builtin_stm32f103c8t6_bluepill()
        top = solve_mating(spec, 1600.0, 1600.0, 0.0, mount="top_plug")
        bot = solve_mating(spec, 1600.0, 1600.0, 0.0, mount="bottom_plug")

        # Bottom plug MUST mirror H_LEFT across X = 1600
        top_l1 = next(p for p in top["pins"] if p["header"] == "H_LEFT" and p["pin"] == "1")
        bot_l1 = next(p for p in bot["pins"] if p["header"] == "H_LEFT" and p["pin"] == "1")
        self.assertAlmostEqual(top_l1["x_mil"] + bot_l1["x_mil"], 3200.0, places=3)
        self.assertAlmostEqual(top_l1["y_mil"], bot_l1["y_mil"], places=3)

        # Un-mirrored top pins checked against bottom LockGuard MUST fail with 80 violations
        bad = verify_lock_guard(bot["lock_guard"], top["pins"])
        self.assertFalse(bad["passed"])
        self.assertEqual(bad["violation_count"], 80)

        # +0.15 mil drift > 0.1 mil tolerance MUST be caught
        drifted = [dict(p) for p in top["pins"]]
        drifted[0]["x_mil"] += 0.15
        drift_res = verify_lock_guard(top["lock_guard"], drifted)
        self.assertFalse(drift_res["passed"])
        self.assertGreater(drift_res["max_delta_mil"], 0.1)

    def test_adaptive_design_profile_2l_vs_4l_6l_8l_and_square_vcut(self) -> None:
        spec_stm = builtin_stm32f103c8t6_bluepill()
        mated_stm = solve_mating(spec_stm, 1600.0, 1600.0, 0.0, mount="top_plug")
        p2 = resolve_design_profile({"layers": 2}, spec_stm, mated_stm)
        self.assertEqual(p2["pour_policy"], "solid")  # 2L needs solid outer GND return

        p4 = resolve_design_profile({"layers": 4}, spec_stm, mated_stm)
        self.assertEqual(p4["pour_policy"], "planes_only")  # >=4L avoids outer dead-copper/soldermask loading

        p8_vcut = resolve_design_profile({"layers": 8, "corner_style": "square", "silk_style": "minimal"}, spec_stm, mated_stm)
        self.assertEqual(p8_vcut["copper_layers"], 8)
        self.assertEqual(p8_vcut["corner_style"], "square")
        self.assertEqual(p8_vcut["corner_radius_mil"], 0.0)
        self.assertEqual(p8_vcut["silk_style"], "minimal")
        self.assertEqual(p8_vcut["pour_policy"], "planes_only")

        spec_esp = builtin_esp32s3_devkitc1()
        mated_esp = solve_mating(spec_esp, 1800.0, 1800.0, 0.0, mount="top_plug")
        p6 = resolve_design_profile({"layers": 6}, spec_esp, mated_esp)
        self.assertTrue(p6["rf_antenna_cutout"])
        self.assertEqual(p6["pour_policy"], "planes_only")

    def test_bom_guard_and_interference(self) -> None:
        spec_esp = builtin_esp32s3_devkitc1()
        mated = solve_mating(spec_esp, 1800.0, 1800.0, 0.0, mount="top_plug")
        issues = check_component_interference(mated, [{"ref": "U_RF_BAD", "x_mil": 1800.0, "y_mil": 3100.0, "height_mm": 2.0, "layer": "TopLayer"}])
        self.assertTrue(any(i["type"] == "RF_ANTENNA_KEEPOUT_VIOLATION" for i in issues))

        bom_bad = audit_bom_reliability([
            {"role": "Bad Cap", "kind": "CAP", "tier": "JLC_BASIC", "dielectric": "Y5V", "rated_v": 4.0, "operating_v": 3.3},
        ])
        self.assertFalse(bom_bad["passed"])
        codes = {e["code"] for e in bom_bad["errors"]}
        self.assertIn("CAP_VOLTAGE_DERATING_VIOLATION", codes)
        self.assertIn("POOR_CAP_DIELECTRIC", codes)

        orch = orchestrate_modules(stm32f103c8t6_profile(), [{"ref": "J1", "name": "OLED", "type": "I2C", "domain": "3V3"}])
        self.assertTrue(orch["audit"]["passed"] and orch["bom_guard"]["passed"])


if __name__ == "__main__":
    unittest.main()
