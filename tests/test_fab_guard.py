"""Unit tests for FabGuard RS-274X Gerber/Excellon parser, G36/G37 stencil regions, and 2-8L layer completeness."""
from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
import zipfile

from dupontzero.fab_exporter import (
    _count_excellon_hits,
    _decode_jlc_tsv_to_utf8_csv,
    _parse_rs274x_coords_mm,
    verify_fabrication_package,
)


class TestFabGuard(unittest.TestCase):
    def test_rs274x_g01_prefix_and_g36_region_centroid(self) -> None:
        gerber = "\n".join([
            "%FSLAX45Y45*%",
            "%MOMM*%",
            "G54D11*",
            "G01X832002Y2057400D03*",
            "G36*",
            "G01X800000Y1600000D02*",
            "G01X880000Y1600000D01*",
            "G01X880000Y1700000D01*",
            "G01X800000Y1700000D01*",
            "G01X800000Y1600000D01*",
            "G37*",
            "M02*",
        ])
        pts = _parse_rs274x_coords_mm(gerber, ops=("D03",), include_region_centroids=True)
        self.assertEqual(len(pts), 2)
        self.assertAlmostEqual(pts[0][0], 8.32002, places=4)
        self.assertAlmostEqual(pts[0][1], 20.574, places=4)
        self.assertAlmostEqual(pts[1][0], 8.4, places=4)
        self.assertAlmostEqual(pts[1][1], 16.5, places=4)

    def test_excellon_non_double_counting_and_8layer_completeness(self) -> None:
        hdr = "%FSLAX45Y45*%\n%MOMM*%\n%ADD10C,1.0*%\nD10*\n"
        gts = hdr + "G01X2540000Y2540000D03*\nM02*\n"
        gtp = hdr + "G01X2540000Y2540000D03*\nM02*\n"
        gko = hdr + "G01X0Y0D02*\nG01X6500000Y0D01*\nG01X6500000Y7500000D01*\nG01X0Y7500000D01*\nG01X0Y0D01*\nM02*\n"
        pth_drl = "M48\nMETRIC\nT01C0.30480\n%\nT01\nX10.0Y10.0\nM30\n"
        via_drl = "M48\nMETRIC\nT01C0.30480\n%\nT01\nX10.0Y10.0\nM30\n"
        npth_drl = "M48\nMETRIC\nT01C3.20040\n%\nT01\nX5.0Y5.0\nM30\n"

        geom = {
            "layer_phys_count": 8,
            "components": [{"ref": "R1", "pads": [{"pin": "1", "x_mil": 1000.0, "y_mil": 1000.0, "layer": 1, "drill_mil": 0.0}]}],
            "vias": [{"x": 393.7, "y": 393.7}],
            "holes": [{"x": 196.8, "y": 196.8, "drill_mil": 126.0}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            zpath = Path(tmp) / "gerber_8l.zip"
            with zipfile.ZipFile(zpath, "w") as zf:
                for fn, txt in [
                    ("Gerber_TopLayer.GTL", hdr + "M02*\n"),
                    ("Gerber_BottomLayer.GBL", hdr + "M02*\n"),
                    ("Gerber_InnerLayer1.G1", hdr + "M02*\n"),
                    ("Gerber_InnerLayer2.G2", hdr + "M02*\n"),
                    ("Gerber_InnerLayer3.G3", hdr + "M02*\n"),
                    ("Gerber_InnerLayer4.G4", hdr + "M02*\n"),
                    ("Gerber_InnerLayer5.G5", hdr + "M02*\n"),
                    ("Gerber_InnerLayer6.G6", hdr + "M02*\n"),
                    ("Gerber_TopSilkscreenLayer.GTO", hdr + "M02*\n"),
                    ("Gerber_TopSolderMaskLayer.GTS", gts),
                    ("Gerber_BottomSolderMaskLayer.GBS", hdr + "M02*\n"),
                    ("Gerber_TopPasteMaskLayer.GTP", gtp),
                    ("Gerber_BoardOutlineLayer.GKO", gko),
                    ("Drill_PTH_Through.DRL", pth_drl),
                    ("Drill_PTH_Through_Via.DRL", via_drl),
                    ("Drill_NPTH_Through.DRL", npth_drl),
                ]:
                    zf.writestr(fn, txt)
            audit = verify_fabrication_package(
                zpath,
                geom,
                cpl_rows=[{"Designator": "R1"}],
                bom_rows=[{"Designator": "R1"}],
                expected_copper_layers=8,
            )
        self.assertTrue(audit["passed"], audit)
        self.assertEqual(audit["copper_layers_verified"], 8)
        self.assertEqual(audit["missing_layers"], [])
        self.assertEqual(audit["soldermask_opening_pct"], 100.0)
        self.assertEqual(audit["paste_stencil_pct"], 100.0)
        self.assertEqual(audit["drills"]["gerber_pth"] + audit["drills"]["gerber_npth"], 2)
        self.assertEqual(audit["warnings"], [])

    def test_utf16le_jlc_tsv_decoder(self) -> None:
        raw = "Designator\tMid X\tMid Y\nR1\t10.5mm\t20.2mm\n".encode("utf-16")
        csv_text, rows = _decode_jlc_tsv_to_utf8_csv(raw)
        self.assertIn("Designator,Mid X,Mid Y", csv_text)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["Designator"], "R1")
        self.assertEqual(_count_excellon_hits("M48\n%\nT01\nX1.0Y2.0\nX3.0Y4.0\nM30\n"), 2)


if __name__ == "__main__":
    unittest.main()
