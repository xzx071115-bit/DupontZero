"""Native JLCEDA Pro fabrication exporter (Gerber.zip + PickAndPlace CPL + Official BOM) & RS-274X/Excellon cross-auditor."""
from __future__ import annotations

import base64
import csv
import io
import math
from pathlib import Path
import re
from typing import Any
import zipfile

from .core_extractor import parse_epcb2_geometry
from .eda_cli import find_cli, headless_session, invoke_js

MIL_TO_MM = 0.0254

JS_EXPORT_FAB = r"""
const cfg = __CLI__.args;
const sleep = ms => new Promise(r => setTimeout(r, ms));
async function fileToB64(f) {
  if (!f) return null;
  const ab = await f.arrayBuffer();
  const bytes = new Uint8Array(ab);
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) {
    bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  }
  return { name: f.name || "", type: f.type || "", size: bytes.length, b64: btoa(bin) };
}
for (let i = 0; i < 60; i++) {
  await eda.dmt_Project.waitForReady();
  const info = await eda.dmt_Project.getCurrentProjectInfo();
  if (info?.friendlyName) break;
  await sleep(300);
}
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
if (!pcbs.length) throw Error("No PCB document in project");
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000);
await sleep(400);
const tag = cfg.prefix || "board";
const gerber = await fileToB64(await eda.pcb_ManufactureData.getGerberFile(`Gerber_${tag}`));
const cpl = await fileToB64(await eda.pcb_ManufactureData.getPickAndPlaceFile(`PickAndPlace_${tag}`, "csv", "mm"));
const bom = await fileToB64(await eda.pcb_ManufactureData.getBomFile(`BOM_JLC_${tag}`, "csv"));
return { gerber, cpl, bom };
"""


def _decode_jlc_tsv_to_utf8_csv(raw: bytes) -> tuple[str, list[dict[str, str]]]:
    """Decode JLCEDA UTF-16LE/UTF-8 tab-separated export into clean UTF-8 CSV text & parsed rows."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        txt = raw.decode("utf-16", errors="replace")
    else:
        txt = raw.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(txt), delimiter="\t")
    fields = [f.strip() for f in (reader.fieldnames or []) if f is not None]
    rows: list[dict[str, str]] = []
    out_buf = io.StringIO()
    writer = csv.writer(out_buf)
    if fields:
        writer.writerow(fields)
    for row in reader:
        clean = {k.strip(): (v or "").strip() for k, v in row.items() if k is not None}
        if any(clean.values()):
            rows.append(clean)
            if fields:
                writer.writerow([clean.get(f, "") for f in fields])
    return out_buf.getvalue(), rows


def _parse_rs274x_coords_mm(gerber_text: str, ops: tuple[str, ...] = ("D03",), include_region_centroids: bool = False) -> list[tuple[float, float]]:
    """Parse absolute RS-274X coordinates in mm for requested D-code operations, plus optional G36/G37 region centroids."""
    decimals = 5
    scale_unit = 1.0  # mm
    m_fs = re.search(r"%FS[LT][AI]X\d(\d)Y\d(\d)\*%", gerber_text)
    if m_fs:
        decimals = int(m_fs.group(1))
    if "%MOIN*%" in gerber_text:
        scale_unit = 25.4
    div = float(10 ** decimals)

    cur_x: float | None = None
    cur_y: float | None = None
    pts: list[tuple[float, float]] = []
    in_region = False
    region_pts: list[tuple[float, float]] = []
    x_pat = re.compile(r"X([+-]?\d+)")
    y_pat = re.compile(r"Y([+-]?\d+)")
    d_pat = re.compile(r"(D0[123])\*")

    for ln in gerber_text.splitlines():
        s = ln.strip()
        if not s or s.startswith(("G04", "%", "M")):
            continue
        if s.startswith("G36*"):
            in_region = True
            region_pts = []
            continue
        if s.startswith("G37*"):
            if in_region and include_region_centroids and region_pts:
                xs = [p[0] for p in region_pts]
                ys = [p[1] for p in region_pts]
                pts.append(((min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0))
            in_region = False
            region_pts = []
            continue
        mx = x_pat.search(s)
        my = y_pat.search(s)
        md = d_pat.search(s)
        if mx is not None:
            cur_x = int(mx.group(1)) / div * scale_unit
        if my is not None:
            cur_y = int(my.group(1)) / div * scale_unit
        if md and cur_x is not None and cur_y is not None:
            op = md.group(1)
            if in_region:
                region_pts.append((cur_x, cur_y))
            if op in ops:
                pts.append((cur_x, cur_y))
    return pts


def _count_excellon_hits(drl_text: str) -> int:
    """Count physical drill coordinate hits in an Excellon .DRL file."""
    hits = 0
    in_body = False
    for ln in drl_text.splitlines():
        s = ln.strip()
        if s == "%":
            in_body = True
            continue
        if not in_body or not s or s.startswith((";", "T", "G", "M")):
            continue
        if "X" in s and "Y" in s:
            hits += 1
    return hits


def verify_fabrication_package(
    gerber_zip: Path,
    epcb2_geom: dict[str, Any],
    cpl_rows: list[dict[str, str]] | None = None,
    bom_rows: list[dict[str, str]] | None = None,
    expected_copper_layers: int | None = None,
    pad_match_tol_mm: float = 0.45,
) -> dict[str, Any]:
    """
    Go beyond native EDA DRC: cross-check exported Gerber/Excellon/CPL/BOM files against .epcb2 ground truth.
    Catches fatal manufacturing bugs native DRC misses (tented/covered pads in GTS/GBS, missing stencil paste in GTP,
    drill count drift in DRL, missing inner layers, or oversized GKO outline).
    """
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    with zipfile.ZipFile(gerber_zip, "r") as zf:
        names = zf.namelist()
        by_ext: dict[str, str] = {}
        for n in names:
            ext = Path(n).suffix.upper()
            if ext and ext != ".DRL":
                by_ext[ext] = n

        # 1. Layer completeness check (supports 2/4/6/8+ layers!)
        layers_n = expected_copper_layers or max(2, int(epcb2_geom.get("layer_phys_count") or 2))
        required_exts = [".GTL", ".GBL", ".GTS", ".GBS", ".GTO", ".GKO"]
        for inner_idx in range(1, max(0, layers_n - 2) + 1):
            required_exts.append(f".G{inner_idx}")
        missing_layers = [ext for ext in required_exts if ext not in by_ext]
        for ext in missing_layers:
            errors.append({"code": "MISSING_GERBER_LAYER", "layer_ext": ext})

        # 2. Board outline dimensions directly from GKO
        gko_w_mm = gko_h_mm = 0.0
        fits_jlc_100 = False
        if ".GKO" in by_ext:
            gko_pts = _parse_rs274x_coords_mm(zf.read(by_ext[".GKO"]).decode("utf-8", "replace"), ops=("D01", "D02"))
            if gko_pts:
                xs = [p[0] for p in gko_pts]
                ys = [p[1] for p in gko_pts]
                gko_w_mm = round(max(xs) - min(xs), 3)
                gko_h_mm = round(max(ys) - min(ys), 3)
                fits_jlc_100 = (gko_w_mm <= 100.0 and gko_h_mm <= 100.0)

        # 3. Soldermask opening cross-check (GTS / GBS vs ALL .epcb2 pads -> catches PAD_TENTED_NO_MASK_OPENING!)
        gts_pts = _parse_rs274x_coords_mm(zf.read(by_ext[".GTS"]).decode("utf-8", "replace"), ("D03", "D01"), include_region_centroids=True) if ".GTS" in by_ext else []
        gbs_pts = _parse_rs274x_coords_mm(zf.read(by_ext[".GBS"]).decode("utf-8", "replace"), ("D03", "D01"), include_region_centroids=True) if ".GBS" in by_ext else []
        gtp_pts = _parse_rs274x_coords_mm(zf.read(by_ext[".GTP"]).decode("utf-8", "replace"), ("D03", "D01"), include_region_centroids=True) if ".GTP" in by_ext else []
        gbp_pts = _parse_rs274x_coords_mm(zf.read(by_ext[".GBP"]).decode("utf-8", "replace"), ("D03", "D01"), include_region_centroids=True) if ".GBP" in by_ext else []

        def _has_near(pts: list[tuple[float, float]], tx: float, ty: float) -> bool:
            return any(math.hypot(px - tx, py - ty) <= pad_match_tol_mm for px, py in pts)

        total_pads = 0
        mask_checks_total = 0
        tented_pads: list[dict[str, Any]] = []
        total_smd_pads = 0
        missing_paste_pads: list[dict[str, Any]] = []

        for comp in epcb2_geom.get("components", []):
            ref = comp["ref"]
            for p in comp.get("pads", []):
                total_pads += 1
                px_mm = float(p["x_mil"]) * MIL_TO_MM
                py_mm = float(p["y_mil"]) * MIL_TO_MM
                layer = int(p.get("layer", 1))
                is_smd = float(p.get("drill_mil", 0.0)) <= 0.0
                if layer in (1, 12):
                    mask_checks_total += 1
                    if not _has_near(gts_pts, px_mm, py_mm):
                        tented_pads.append({"pad": f"{ref}.{p['pin']}", "side": "TOP", "pos_mm": [round(px_mm, 3), round(py_mm, 3)]})
                if layer in (2, 12):
                    mask_checks_total += 1
                    if not _has_near(gbs_pts, px_mm, py_mm):
                        tented_pads.append({"pad": f"{ref}.{p['pin']}", "side": "BOTTOM", "pos_mm": [round(px_mm, 3), round(py_mm, 3)]})
                if is_smd:
                    total_smd_pads += 1
                    if layer == 1 and not _has_near(gtp_pts, px_mm, py_mm):
                        missing_paste_pads.append({"pad": f"{ref}.{p['pin']}", "side": "TOP"})
                    elif layer == 2 and not _has_near(gbp_pts, px_mm, py_mm):
                        missing_paste_pads.append({"pad": f"{ref}.{p['pin']}", "side": "BOTTOM"})

        for tp in tented_pads:
            errors.append({"code": "PAD_TENTED_NO_MASK_OPENING", **tp})
        for mp in missing_paste_pads:
            errors.append({"code": "SMD_PAD_MISSING_PASTE_STENCIL", **mp})

        # 4. Excellon drill count verification (PTH_Through already includes vias + THT pads; NPTH_Through has M3 holes)
        pth_hits = sum(_count_excellon_hits(zf.read(n).decode("utf-8", "replace")) for n in names if n.upper().endswith("PTH_THROUGH.DRL") and "NPTH" not in n.upper())
        npth_hits = sum(_count_excellon_hits(zf.read(n).decode("utf-8", "replace")) for n in names if "NPTH" in n.upper() and n.upper().endswith(".DRL"))
        via_hits = sum(_count_excellon_hits(zf.read(n).decode("utf-8", "replace")) for n in names if "VIA" in n.upper() and n.upper().endswith(".DRL"))
        drl_total = pth_hits + npth_hits

        epcb_tht = sum(1 for c in epcb2_geom.get("components", []) for p in c.get("pads", []) if float(p.get("drill_mil", 0.0)) > 0)
        epcb_vias = len(epcb2_geom.get("vias", []))
        epcb_npth = len(epcb2_geom.get("holes", []))
        epcb_total_drills = epcb_tht + epcb_vias + epcb_npth
        if drl_total != epcb_total_drills:
            warnings.append({
                "code": "DRILL_COUNT_DELTA",
                "gerber_drl_total": drl_total,
                "epcb2_total": epcb_total_drills,
            })

    # 5. CPL & Official BOM completeness check
    epcb_refs = {c["ref"] for c in epcb2_geom.get("components", []) if c.get("ref")}
    cpl_missing: list[str] = []
    if cpl_rows is not None:
        cpl_refs = {r.get("Designator", "").strip() for r in cpl_rows}
        cpl_missing = sorted(epcb_refs - cpl_refs)
        if cpl_missing:
            errors.append({"code": "CPL_MISSING_DESIGNATORS", "refs": cpl_missing})
    bom_missing: list[str] = []
    if bom_rows is not None:
        bom_refs: set[str] = set()
        for r in bom_rows:
            for token in re.split(r"[,\s]+", r.get("Designator", "")):
                if token.strip():
                    bom_refs.add(token.strip())
        bom_missing = sorted(epcb_refs - bom_refs)
        if bom_missing:
            errors.append({"code": "OFFICIAL_BOM_MISSING_DESIGNATORS", "refs": bom_missing})

    mask_open_rate = round((mask_checks_total - len(tented_pads)) / mask_checks_total * 100.0, 2) if mask_checks_total else 100.0
    paste_open_rate = round((total_smd_pads - len(missing_paste_pads)) / total_smd_pads * 100.0, 2) if total_smd_pads else 100.0

    return {
        "passed": len(errors) == 0,
        "copper_layers_verified": layers_n,
        "gerber_file_count": len(names),
        "missing_layers": missing_layers,
        "gko_size_mm": [gko_w_mm, gko_h_mm],
        "fits_jlc_100x100_free": fits_jlc_100,
        "pad_count": total_pads,
        "mask_side_checks": mask_checks_total,
        "tented_pad_count": len(tented_pads),
        "soldermask_opening_pct": mask_open_rate,
        "smd_pad_count": total_smd_pads,
        "missing_paste_count": len(missing_paste_pads),
        "paste_stencil_pct": paste_open_rate,
        "drills": {"gerber_pth": pth_hits, "gerber_npth": npth_hits, "gerber_vias": via_hits, "epcb2_total": epcb_total_drills},
        "cpl_component_count": len(cpl_rows) if cpl_rows is not None else 0,
        "bom_line_count": len(bom_rows) if bom_rows is not None else 0,
        "errors": errors,
        "warnings": warnings,
    }


def export_and_verify_fab(
    project_eprj3: Path,
    out_dir: Path,
    prefix: str | None = None,
    expected_copper_layers: int | None = None,
    eda_exe: str | None = None,
) -> dict[str, Any]:
    """Export real Gerber.zip + PickAndPlace.csv + official BOM_JLC.csv via JLCEDA Pro and cross-verify against .epcb2."""
    src = project_eprj3.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    tag = prefix or src.stem
    exe = find_cli(eda_exe)

    with headless_session(exe, src) as sid:
        res = invoke_js(exe, sid, JS_EXPORT_FAB, {"prefix": tag}, timeout_sec=120)

    gerber_path = out_dir / f"Gerber_{tag}.zip"
    cpl_path = out_dir / f"PickAndPlace_{tag}.csv"
    bom_path = out_dir / f"BOM_JLC_{tag}.csv"

    if not res.get("gerber") or not res["gerber"].get("b64"):
        raise RuntimeError("JLCEDA Pro failed to return Gerber zip payload")
    gerber_path.write_bytes(base64.b64decode(res["gerber"]["b64"]))

    cpl_rows: list[dict[str, str]] | None = None
    if res.get("cpl") and res["cpl"].get("b64"):
        cpl_csv, cpl_rows = _decode_jlc_tsv_to_utf8_csv(base64.b64decode(res["cpl"]["b64"]))
        cpl_path.write_text(cpl_csv, encoding="utf-8-sig")

    bom_rows: list[dict[str, str]] | None = None
    if res.get("bom") and res["bom"].get("b64"):
        bom_csv, bom_rows = _decode_jlc_tsv_to_utf8_csv(base64.b64decode(res["bom"]["b64"]))
        bom_path.write_text(bom_csv, encoding="utf-8-sig")

    geom = parse_epcb2_geometry(src)
    audit = verify_fabrication_package(
        gerber_path,
        geom,
        cpl_rows=cpl_rows,
        bom_rows=bom_rows,
        expected_copper_layers=expected_copper_layers,
    )
    return {
        "gerber_zip": str(gerber_path),
        "pick_and_place_csv": str(cpl_path),
        "official_bom_csv": str(bom_path),
        "fab_audit": audit,
    }


def run_selftest() -> dict[str, Any]:
    """Offline selftest: verify RS-274X parser catches a tented SMD pad covered by soldermask + missing paste."""
    import tempfile

    fake_geom = {
        "layer_phys_count": 4,
        "components": [
            {
                "ref": "R29",
                "pads": [
                    {"pin": "1", "x_mil": 1000.0, "y_mil": 1000.0, "layer": 1, "drill_mil": 0.0},
                    {"pin": "2", "x_mil": 1060.0, "y_mil": 1000.0, "layer": 1, "drill_mil": 0.0},
                ],
            }
        ],
        "vias": [{"x": 500.0, "y": 500.0}],
        "holes": [],
    }
    # Pad 1 (25.4 mm, 25.4 mm) has GTS+GTP opening; Pad 2 (26.924 mm, 25.4 mm) is intentionally TENTED (missing in GTS & GTP)!
    hdr = "%FSLAX45Y45*%\n%MOMM*%\n%ADD10C,1.0*%\nD10*\n"
    gts = hdr + "X2540000Y2540000D03*\nM02*\n"
    gtp = hdr + "X2540000Y2540000D03*\nM02*\n"
    gko = hdr + "X0Y0D02*\nX5000000Y0D01*\nX5000000Y4000000D01*\nX0Y4000000D01*\nX0Y0D01*\nM02*\n"
    drl = "M48\nMETRIC\nT01C0.30480\n%\nT01\nX12.7Y12.7\nM30\n"

    with tempfile.TemporaryDirectory() as tmp:
        zpath = Path(tmp) / "test_gerber.zip"
        with zipfile.ZipFile(zpath, "w") as zf:
            for name, content in [
                ("Gerber_TopLayer.GTL", hdr + "M02*\n"),
                ("Gerber_BottomLayer.GBL", hdr + "M02*\n"),
                ("Gerber_InnerLayer1.G1", hdr + "M02*\n"),
                ("Gerber_InnerLayer2.G2", hdr + "M02*\n"),
                ("Gerber_TopSilkscreenLayer.GTO", hdr + "M02*\n"),
                ("Gerber_TopSolderMaskLayer.GTS", gts),
                ("Gerber_BottomSolderMaskLayer.GBS", hdr + "M02*\n"),
                ("Gerber_TopPasteMaskLayer.GTP", gtp),
                ("Gerber_BoardOutlineLayer.GKO", gko),
                ("Drill_PTH_Through.DRL", drl),
            ]:
                zf.writestr(name, content)
        res = verify_fabrication_package(
            zpath,
            fake_geom,
            cpl_rows=[{"Designator": "R29"}],
            bom_rows=[{"Designator": "R29"}],
            expected_copper_layers=4,
        )
    codes = {e["code"] for e in res["errors"]}
    assert not res["passed"]
    assert "PAD_TENTED_NO_MASK_OPENING" in codes and "SMD_PAD_MISSING_PASTE_STENCIL" in codes, res
    assert res["gko_size_mm"] == [50.0, 40.0] and res["fits_jlc_100x100_free"]
    return {
        "selftest": "PASSED",
        "caught_fab_codes": sorted(codes),
        "caught_tented_pad": res["errors"][0]["pad"],
        "parsed_gko_mm": res["gko_size_mm"],
    }
