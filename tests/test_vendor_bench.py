"""Unit & mock regression tests for vendor_bench.py (all 4 protocols, <think> stripping, T4 E2E case.json, self-healing, Markdown export)."""
from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from dupontzero.vendor_bench import (
    _extract_json,
    parse_protocol_response,
    render_markdown_leaderboard,
    run_vendor_benchmark,
    validate_e2e_case_json,
)


class TestVendorBench(unittest.TestCase):
    def test_extract_json_handles_think_tags_fences_and_trailing_text(self) -> None:
        raw = (
            "<think>Let me verify 6L planes_only and bottom_plug X-mirror...</think>\n"
            "Here is the corrected config:\n"
            "```json\n"
            '{"layers": 6, "mount": "bottom_plug"}\n'
            "```\n"
            "Hope this helps!"
        )
        parsed = _extract_json(raw)
        self.assertEqual(parsed, {"layers": 6, "mount": "bottom_plug"})

    def test_parse_all_four_vendor_protocols_and_tokens(self) -> None:
        oa = parse_protocol_response(
            "openai_compat",
            {"choices": [{"message": {"content": '{"ok":1}'}}], "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}},
        )
        self.assertEqual((oa["text"], oa["total_tokens"]), ('{"ok":1}', 150))

        ol = parse_protocol_response(
            "ollama",
            {"message": {"content": '{"ok":2}'}, "prompt_eval_count": 80, "eval_count": 40},
        )
        self.assertEqual((ol["text"], ol["total_tokens"]), ('{"ok":2}', 120))

        an = parse_protocol_response(
            "anthropic",
            {"content": [{"type": "thinking", "thinking": "hmm"}, {"type": "text", "text": '{"ok":3}'}], "usage": {"input_tokens": 90, "output_tokens": 30}},
        )
        self.assertEqual((an["text"], an["total_tokens"]), ('{"ok":3}', 120))

        gm = parse_protocol_response(
            "gemini",
            {
                "candidates": [{"content": {"parts": [{"text": "internal", "thought": True}, {"text": '{"ok":4}'}]}}],
                "usageMetadata": {"promptTokenCount": 70, "candidatesTokenCount": 25, "totalTokenCount": 95},
            },
        )
        self.assertEqual((gm["text"], gm["total_tokens"]), ('{"ok":4}', 95))

    def test_t4_e2e_case_json_validator_catches_bad_policy_and_accepts_good(self) -> None:
        good = {
            "case_id": "e2e_test",
            "core_board": "ESP32S3_DevKitC1_44P",
            "layers": 6,
            "multi_page": True,
            "corner_style": "square",
            "corner_radius_mil": 0,
            "pour_policy": "planes_only",
            "silk_style": "adaptive",
            "mount": "bottom_plug",
            "modules": [
                {"ref": "J1", "name": "OLED_096", "type": "I2C", "domain": "3V3", "current_3v3_ma": 25},
                {"ref": "J2", "name": "GPS_UART", "type": "UART", "domain": "3V3", "current_3v3_ma": 35},
                {"ref": "J3", "name": "TB6612_A", "type": "PWM_MOTOR", "domain": "3V3", "current_3v3_ma": 10},
                {"ref": "J4", "name": "BAT_DIV", "type": "ADC", "domain": "3V3", "current_3v3_ma": 2},
            ],
        }
        res_ok = validate_e2e_case_json(good)
        self.assertTrue(res_ok["passed"], res_ok)
        self.assertTrue(res_ok["resolved_profile"]["rf_antenna_cutout"])
        self.assertEqual(res_ok["locked_pins"], 44)

        bad = {**good, "pour_policy": "solid", "corner_style": "round"}
        res_bad = validate_e2e_case_json(bad)
        self.assertFalse(res_bad["passed"])
        self.assertGreaterEqual(len(res_bad["errors"]), 2)

    def test_dry_run_10_vendors_with_self_healing_and_markdown_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_json = Path(tmp) / "results.json"
            out_md = Path(tmp) / "LEADERBOARD.md"
            summary = run_vendor_benchmark(
                Path("benchmarks/vendors.example.json"),
                out_path=out_json,
                md_out_path=out_md,
                dry_run=True,
            )
            self.assertTrue(summary["dry_run"])
            self.assertEqual(summary["tested_count"], 10)
            self.assertEqual(summary["passed_vendor_count"], 10)
            self.assertEqual(summary["task_count"], 4)

            # DeepSeekAI simulates Turn-1 failures that self-heal on Turn 2
            ds = next(r for r in summary["results"] if r["vendor"] == "DeepSeekAI")
            self.assertEqual(ds["metrics"]["first_try_passed"], 2)
            self.assertEqual(ds["metrics"]["final_passed"], 4)
            self.assertEqual(ds["metrics"]["self_healed_count"], 2)
            self.assertEqual(ds["metrics"]["first_try_rate_pct"], 50.0)
            self.assertEqual(ds["metrics"]["final_pass_rate_pct"], 100.0)
            self.assertGreater(ds["metrics"]["total_tokens"], 0)

            md = out_md.read_text("utf-8")
            self.assertIn("T4 端到端出板", md)
            self.assertIn("🔧 自愈", md)
            self.assertIn("DeepSeekAI", md)
            self.assertIn("DRY-RUN", render_markdown_leaderboard(summary))


if __name__ == "__main__":
    unittest.main()
