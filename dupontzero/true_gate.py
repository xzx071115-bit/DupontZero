"""Reopen-level true-connectivity, copper-consistency, and DFM sign-off gate for JLCEDA Pro (.eprj3)."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

from .eda_cli import find_cli, headless_session, invoke_js, private_project_copy, validate_source
from .mate_solver import verify_lock_guard

PENDING_PROTOTYPE_TESTS = [
    "THERMAL_RISE_UNDER_LOAD",
    "ANALOG_NOISE_FLOOR",
    "HIGH_SPEED_EYE_AND_EMI",
    "PHYSICAL_SOLDER_REWORK_CLEARANCE",
]

# Session A: snapshot existing copper pours, rebuild all pours, save to private copy
JS_REBUILD_POURS = r"""
const req = __CLI__.args;
const sleep = ms => new Promise(r => setTimeout(r, ms));
async function waitProject() {
  for (let i = 0; i < 60; i++) {
    await eda.dmt_Project.waitForReady();
    const boards = await eda.dmt_Board.getAllBoardsInfo();
    if (boards && boards.length && boards[0].pcb?.uuid === req.pcb) return boards[0];
    await sleep(300);
  }
  throw Error("Timeout waiting for project PCB: " + req.pcb);
}
async function openDoc(uuid) {
  for (let i = 0; i < 3; i++) {
    const tab = await eda.dmt_EditorControl.openDocument(uuid);
    if (tab && await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000)) return;
    await sleep(400);
  }
  throw Error("Could not open document: " + uuid);
}
async function pourSummary() {
  const out = [];
  for (const b of (await eda.pcb_PrimitivePour.getAll()) || []) {
    const region = await b.getCopperRegion();
    const fills = (region?.getState_PourFills?.() || []).map(f => ({
      fill: f.fill ?? null,
      lineWidth: f.lineWidth ?? null,
      pathLen: (f.path?.getSource?.() || "").length,
    }));
    out.push({ id: b.getState_PrimitiveId(), net: b.getState_Net(), layer: b.getState_Layer(), fillCount: fills.length, fills });
  }
  return out;
}
await waitProject();
await openDoc(req.pcb);
const before = await pourSummary();
const rebuilt = await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
const saved = await eda.pcb_Document.save();
const after = await pourSummary();
return { before, after, rebuiltCount: Array.isArray(rebuilt) ? rebuilt.length : 0, saved: Boolean(saved) };
"""

# Session B: fresh reopen verification (SCH ERC + PCB DRC + paginated ratlines + true pad/via/track/silk geometry)
JS_FULL_AUDIT = r"""
const req = __CLI__.args;
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function waitProject() {
  for (let i = 0; i < 60; i++) {
    await eda.dmt_Project.waitForReady();
    const boards = await eda.dmt_Board.getAllBoardsInfo();
    if (boards && boards.length && boards[0].pcb?.uuid === req.pcb) return boards[0];
    await sleep(300);
  }
  throw Error("Timeout waiting for project PCB: " + req.pcb);
}
async function openDoc(uuid) {
  for (let i = 0; i < 3; i++) {
    const tab = await eda.dmt_EditorControl.openDocument(uuid);
    if (tab && await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000)) return;
    await sleep(400);
  }
  throw Error("Could not open document: " + uuid);
}

await waitProject();

// 1. Schematic strict ERC across all sheets
const schPages = [];
const schErrors = [];
for (const pageUuid of (req.pages || [])) {
  await openDoc(pageUuid);
  const parts = (await eda.sch_PrimitiveComponent.getAll("part")) || [];
  const wires = (await eda.sch_PrimitiveWire.getAll()) || [];
  schPages.push({ uuid: pageUuid, parts: parts.length, wires: wires.length });
}
if (schPages.length > 0 && eda.sch_Document?.waitForAllDocsConsistent) {
  await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 45000 });
}
for (const p of schPages) {
  await openDoc(p.uuid);
  const detail = await eda.sch_Drc.check(true, false, true);
  const strictBool = await eda.sch_Drc.check(true, false, false);
  p.strictPassed = Boolean(strictBool) && (!Array.isArray(detail) || detail.length === 0);
  if (Array.isArray(detail) && detail.length > 0) schErrors.push({ pageUuid: p.uuid, items: detail.slice(0, 30) });
}

// 1b. Export native JLCEDA schematic netlist (.enet) for SCH<->PCB cross-check
let schEnet = "";
try {
  schEnet = (await eda.sch_Netlist?.getNetlist?.("JLCEDA")) || "";
} catch {}

// 2. Open PCB in this clean reopened session
await openDoc(req.pcb);
let pcbEnet = "";
try {
  pcbEnet = (await eda.pcb_Net?.getNetlist?.("JLCEDA")) || "";
} catch {}

// 2a. Reopened copper pours
const pours = [];
for (const b of (await eda.pcb_PrimitivePour.getAll()) || []) {
  const region = await b.getCopperRegion();
  const fills = (region?.getState_PourFills?.() || []).map(f => ({
    fill: f.fill ?? null,
    lineWidth: f.lineWidth ?? null,
    pathLen: (f.path?.getSource?.() || "").length,
  }));
  pours.push({ id: b.getState_PrimitiveId(), net: b.getState_Net(), layer: b.getState_Layer(), fillCount: fills.length, fills });
}

// 2b. Detailed native PCB DRC + strict boolean check (double-lock so schema drift can NEVER false-pass!)
const drcRaw = await eda.pcb_Drc.checkDetailed({ includeGroups: true });
const drcStrictBool = await eda.pcb_Drc.check(true, false, false);

// 2c. Complete Ratline protocol: start engine -> poll active -> wait -> paginate cursor
const ratStart = await eda.pcb_Document.startCalculatingRatline();
let ratStatus = await eda.pcb_Document.getCalculatingRatlineStatus();
for (let i = 0; ratStatus !== "active" && i < 40; i++) {
  await sleep(250);
  ratStatus = await eda.pcb_Document.getCalculatingRatlineStatus();
}
if (ratStatus !== "active") throw Error("Ratline engine failed to activate: " + ratStatus + " (start=" + ratStart + ")");
await sleep(1500);
const ratlines = [];
let cursor = undefined;
const seenCursors = new Set();
do {
  const batch = await eda.pcb_Document.getRatlines({ cursor, limit: 500 });
  if (batch?.items) ratlines.push(...batch.items);
  cursor = batch?.hasMore ? batch.nextCursor : undefined;
  if (batch?.hasMore && (!cursor || seenCursors.has(cursor))) throw Error("Invalid ratline cursor loop");
  if (cursor) seenCursors.add(cursor);
} while (cursor);

// 2d. True component & pad geometry via getState_Pad() (NEVER getState_Width())
const comps = [];
const allPads = [];
for (const c of (await eda.pcb_PrimitiveComponent.getAll()) || []) {
  const cid = c.getState_PrimitiveId();
  const ref = c.getState_Designator();
  const layer = c.getState_Layer();
  const pins = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(cid)) || [];
  const padList = pins.map(p => {
    const padGeom = p.getState_Pad ? p.getState_Pad() : null;
    const holeGeom = p.getState_Hole ? p.getState_Hole() : null;
    const item = {
      ref,
      pin: p.getState_PadNumber(),
      net: p.getState_Net(),
      layer: p.getState_Layer(),
      x: p.getState_X(),
      y: p.getState_Y(),
      rot: p.getState_Rotation(),
      pad: padGeom,
      hole: holeGeom,
    };
    allPads.push(item);
    return item;
  });
  const supplierId = c.getState_SupplierId ? c.getState_SupplierId() : null;
  comps.push({ id: cid, ref, supplierId, layer, x: c.getState_X(), y: c.getState_Y(), rot: c.getState_Rotation(), padCount: padList.length });
}

// 2e. Vias & tracks (for hole-to-hole clearance and diff-pair width symmetry check)
const vias = ((await eda.pcb_PrimitiveVia.getAll()) || []).map(v => ({
  id: v.getState_PrimitiveId(),
  net: v.getState_Net(),
  x: v.getState_X(),
  y: v.getState_Y(),
  drill: v.getState_HoleDiameter(),
  diameter: v.getState_Diameter(),
}));

const lines = ((await eda.pcb_PrimitiveLine.getAll()) || []).map(l => ({
  id: l.getState_PrimitiveId(),
  net: l.getState_Net(),
  layer: l.getState_Layer(),
  width: l.getState_LineWidth(),
  x1: l.getState_StartX ? l.getState_StartX() : null,
  y1: l.getState_StartY ? l.getState_StartY() : null,
  x2: l.getState_EndX ? l.getState_EndX() : null,
  y2: l.getState_EndY ? l.getState_EndY() : null,
}));

// 2f. Silkscreen strings (for SilkGuard S1-S4: readability, pad clearance, silk-to-silk collision, orientation)
const strings = ((await eda.pcb_PrimitiveString?.getAll?.()) || []).map(s => ({
  id: s.getState_PrimitiveId(),
  text: s.getState_Text ? s.getState_Text() : "",
  layer: s.getState_Layer ? s.getState_Layer() : null,
  x: s.getState_X ? s.getState_X() : 0,
  y: s.getState_Y ? s.getState_Y() : 0,
  fontSize: s.getState_FontSize ? s.getState_FontSize() : 40,
  lineWidth: s.getState_LineWidth ? s.getState_LineWidth() : 6,
  rotation: s.getState_Rotation ? s.getState_Rotation() : 0,
  alignMode: s.getState_AlignMode ? s.getState_AlignMode() : 3,
}));

return {
  schPages,
  schErrors,
  schEnetLen: schEnet.length,
  pcbEnetLen: pcbEnet.length,
  pours,
  drcRaw,
  drcStrictBool: Boolean(drcStrictBool),
  ratlineCount: ratlines.length,
  ratlinesSample: ratlines.slice(0, 20),
  components: comps,
  pads: allPads,
  vias,
  lines,
  strings,
};
"""


def _extract_pad_wh_mil(pad_geom: Any) -> tuple[float, float]:
    """Parse getState_Pad() -> [shape, w, h, ...] safely without touching undefined getState_Width()."""
    if isinstance(pad_geom, (list, tuple)) and len(pad_geom) >= 3:
        try:
            w = float(pad_geom[1])
            h = float(pad_geom[2])
            if w > 0 and h > 0:
                return (w, h)
        except (TypeError, ValueError):
            pass
    return (24.0, 24.0)


def _extract_hole_dia_mil(hole_geom: Any) -> float:
    if isinstance(hole_geom, (int, float)) and hole_geom > 0:
        return float(hole_geom)
    if isinstance(hole_geom, (list, tuple)) and len(hole_geom) >= 2:
        try:
            return float(hole_geom[1])
        except (TypeError, ValueError):
            return 0.0
    return 0.0


def _silk_bbox(s: dict[str, Any]) -> tuple[float, float, float, float]:
    """Compute conservative bounding box (x0, y0, x1, y1) for a silkscreen string (handling alignMode=3 LEFT_BOTTOM)."""
    txt = str(s.get("text") or "")
    fsize = float(s.get("fontSize") or 40.0)
    sw = max(20.0, len(txt) * fsize * 0.58)
    sh = max(20.0, fsize * 0.95)
    sx, sy = float(s.get("x") or 0.0), float(s.get("y") or 0.0)
    rot = int(round(float(s.get("rotation") or 0.0))) % 360
    if rot in (90, 270):
        sw, sh = sh, sw
    align = s.get("alignMode", 3)
    if align == 3:  # LEFT_BOTTOM (JLCEDA default for PCB_PrimitiveString.create)
        return (sx, sy, sx + sw, sy + sh)
    return (sx - sw / 2.0, sy - sh / 2.0, sx + sw / 2.0, sy + sh / 2.0)


def _boxes_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float], margin: float = 0.0) -> bool:
    return not (a[2] + margin <= b[0] or b[2] + margin <= a[0] or a[3] + margin <= b[1] or b[3] + margin <= a[1])


def analyze_geometry_dfm(
    pads: list[dict[str, Any]],
    vias: list[dict[str, Any]],
    lines: list[dict[str, Any]],
    strings: list[dict[str, Any]],
    min_hole_edge_mil: float = 11.8,
    min_silk_font_mil: float = 35.0,
    min_silk_stroke_mil: float = 5.5,
    rf_antenna_keepout: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministic DFM & SilkGuard checks: hole clearance, diff-pair symmetry, silk readability/pad/silk-to-silk/orientation."""
    # 1. Collect all physical drills (vias + THT/NPTH pads)
    drills: list[dict[str, Any]] = []
    for v in vias:
        if v.get("drill", 0) and float(v["drill"]) > 0:
            drills.append({"kind": "VIA", "id": v["id"], "net": v.get("net"), "x": float(v["x"]), "y": float(v["y"]), "dia": float(v["drill"])})
    for p in pads:
        d = _extract_hole_dia_mil(p.get("hole"))
        if d > 0:
            drills.append({"kind": "PAD_HOLE", "id": f"{p.get('ref')}.{p.get('pin')}", "net": p.get("net"), "x": float(p["x"]), "y": float(p["y"]), "dia": d})

    # ponytail: O(n^2) drill pair scan; fine for boards <2000 drills, switch to spatial grid if >5000 drills
    hole_violations = []
    for i in range(len(drills)):
        a = drills[i]
        for j in range(i + 1, len(drills)):
            b = drills[j]
            center_dist = math.hypot(a["x"] - b["x"], a["y"] - b["y"])
            edge_dist = center_dist - (a["dia"] + b["dia"]) / 2.0
            if edge_dist < min_hole_edge_mil:
                hole_violations.append({
                    "a": a["id"],
                    "b": b["id"],
                    "edge_mil": round(edge_dist, 3),
                    "limit_mil": min_hole_edge_mil,
                })

    # 2. Differential-pair trace width consistency audit (catches shrinking USB_DP without USB_DM!)
    widths_by_net: dict[str, set[float]] = {}
    for ln in lines:
        net = (ln.get("net") or "").upper()
        if net and ln.get("width") is not None:
            widths_by_net.setdefault(net, set()).add(round(float(ln["width"]), 3))

    diff_asymmetry = []
    checked_pairs: set[tuple[str, str]] = set()
    for net in widths_by_net:
        partner = None
        if net.endswith("_DP"):
            partner = net[:-3] + "_DM"
        elif net.endswith("_P") and not net.endswith("_DP"):
            partner = net[:-2] + "_N"
        elif net.endswith("+"):
            partner = net[:-1] + "-"
        if partner and partner in widths_by_net:
            pair = tuple(sorted((net, partner)))
            if pair not in checked_pairs:
                checked_pairs.add(pair)
                w1, w2 = sorted(widths_by_net[pair[0]]), sorted(widths_by_net[pair[1]])
                if w1 != w2:
                    diff_asymmetry.append({
                        "pair": list(pair),
                        "widths_a_mil": w1,
                        "widths_b_mil": w2,
                        "detail": "Differential pair trace widths diverge (never shrink one leg alone to squeak past DRC)",
                    })

    # 3. SilkGuard S1-S4 (calibrated directly against real fabricated JLCPCB purple board!)
    silk_entries: list[tuple[dict[str, Any], tuple[float, float, float, float]]] = []
    silk_overlaps = []
    silk_too_small = []
    silk_inverted = []

    for s in strings:
        slayer = s.get("layer")
        if slayer not in (3, 4):
            continue
        txt = str(s.get("text") or "").strip()
        if not txt:
            continue
        fsize = float(s.get("fontSize") or 40.0)
        lwidth = float(s.get("lineWidth") or 6.0)
        rot = int(round(float(s.get("rotation") or 0.0))) % 360

        # S1: Minimum legible font size & stroke width for real silkscreen printing
        if fsize < min_silk_font_mil or lwidth < min_silk_stroke_mil:
            silk_too_small.append({
                "text": txt,
                "string_id": s.get("id"),
                "fontSize_mil": fsize,
                "lineWidth_mil": lwidth,
                "min_required": [min_silk_font_mil, min_silk_stroke_mil],
            })

        # S4: No upside-down 180° silkscreen text
        if rot == 180:
            silk_inverted.append({"text": txt, "string_id": s.get("id"), "rotation": rot})

        sbox = _silk_bbox(s)
        silk_entries.append((s, sbox))

        # S2: Silkscreen-over-pad / solder-mask clearance (>= 6 mil)
        target_pad_layers = {1, 12} if slayer == 3 else {2, 12}
        for p in pads:
            if p.get("layer") not in target_pad_layers:
                continue
            pw, ph = _extract_pad_wh_mil(p.get("pad"))
            px, py = float(p["x"]), float(p["y"])
            pbox = (px - pw / 2.0, py - ph / 2.0, px + pw / 2.0, py + ph / 2.0)
            if _boxes_overlap(sbox, pbox, margin=6.0):
                silk_overlaps.append({
                    "text": txt,
                    "string_id": s.get("id"),
                    "pad": f"{p.get('ref')}.{p.get('pin')}",
                    "layer": slayer,
                })
                break

    # S3: Silk-to-silk text collision check (>= 6 mil clear separation, prevents RST/SW2 & LED1/USB1 merging!)
    silk_collisions = []
    for i in range(len(silk_entries)):
        sa, ba = silk_entries[i]
        for j in range(i + 1, len(silk_entries)):
            sb, bb = silk_entries[j]
            if sa.get("layer") != sb.get("layer"):
                continue
            if _boxes_overlap(ba, bb, margin=6.0):
                silk_collisions.append({
                    "a": str(sa.get("text")),
                    "b": str(sb.get("text")),
                    "layer": sa.get("layer"),
                })

    # 4. RF / Wi-Fi / BLE antenna all-layer keepout intrusion audit (0 pads / 0 vias / 0 tracks allowed!)
    rf_violations: list[dict[str, Any]] = []
    if rf_antenna_keepout:
        rx0 = float(rf_antenna_keepout["min_x_mil"])
        rx1 = float(rf_antenna_keepout["max_x_mil"])
        edge = str(rf_antenna_keepout.get("edge") or "")
        ry0 = float("-inf") if edge == "south" else float(rf_antenna_keepout["min_y_mil"])
        ry1 = float("inf") if edge == "north" else float(rf_antenna_keepout["max_y_mil"])

        def _in_rf(px: float, py: float) -> bool:
            return rx0 <= px <= rx1 and ry0 <= py <= ry1

        for v in vias:
            if _in_rf(float(v["x"]), float(v["y"])):
                rf_violations.append({"kind": "VIA", "id": v.get("id"), "net": v.get("net"), "pos": [v["x"], v["y"]]})
        for p in pads:
            if _in_rf(float(p["x"]), float(p["y"])):
                rf_violations.append({"kind": "PAD", "id": f"{p.get('ref')}.{p.get('pin')}", "net": p.get("net"), "pos": [p["x"], p["y"]]})
        for ln in lines:
            if ln.get("x1") is not None and ln.get("x2") is not None:
                x1, y1, x2, y2 = float(ln["x1"]), float(ln["y1"]), float(ln["x2"]), float(ln["y2"])
                if _in_rf(x1, y1) or _in_rf(x2, y2) or _in_rf((x1 + x2) / 2.0, (y1 + y2) / 2.0):
                    rf_violations.append({"kind": "TRACK", "id": ln.get("id"), "net": ln.get("net"), "layer": ln.get("layer")})

    return {
        "drill_count": len(drills),
        "hole_to_hole_violations": hole_violations[:50],
        "hole_to_hole_violation_count": len(hole_violations),
        "diff_pair_asymmetry": diff_asymmetry,
        "rf_keepout_violation_count": len(rf_violations),
        "rf_keepout_violations": rf_violations[:30],
        "silk_count": len(silk_entries),
        "silk_over_pad_count": len(silk_overlaps),
        "silk_over_pad_items": silk_overlaps[:50],
        "silk_too_small_count": len(silk_too_small),
        "silk_too_small_items": silk_too_small[:30],
        "silk_to_silk_overlap_count": len(silk_collisions),
        "silk_to_silk_overlap_items": silk_collisions[:30],
        "silk_inverted_count": len(silk_inverted),
    }


def _extract_drc_items(drc_raw: Any) -> list[dict[str, Any]]:
    """Flatten JLCEDA pcb_Drc.checkDetailed output (real 'violations' schema + legacy fallbacks) and calibrate 10-mil -> mil."""
    raw_items: list[dict[str, Any]] = []
    if isinstance(drc_raw, list):
        raw_items = drc_raw
    elif isinstance(drc_raw, dict):
        if isinstance(drc_raw.get("violations"), list):
            raw_items = drc_raw["violations"]
        elif isinstance(drc_raw.get("list"), list):
            raw_items = drc_raw["list"]
        elif isinstance(drc_raw.get("items"), list):
            raw_items = drc_raw["items"]
        elif isinstance(drc_raw.get("groups"), list):
            for grp in drc_raw["groups"]:
                if isinstance(grp, dict):
                    for key in ("violations", "items", "list"):
                        if isinstance(grp.get(key), list):
                            raw_items.extend(grp[key])
                            break
        # Fail-closed guard: if EDA reported failed state or non-zero totalCount with empty list, still surface an error!
        if not raw_items and (drc_raw.get("state") == "failed" or int(drc_raw.get("totalCount") or 0) > 0):
            raw_items = [{"errorType": "DRC_FAILED_UNPARSED", "state": drc_raw.get("state"), "totalCount": drc_raw.get("totalCount")}]
    calibrated = []
    for it in raw_items:
        if not isinstance(it, dict):
            continue
        copy = dict(it)
        if isinstance(it.get("minDistance"), (int, float)):
            copy["minDistance_mil_calibrated"] = round(float(it["minDistance"]) * 10.0, 3)
        if isinstance(it.get("clearance"), (int, float)):
            copy["clearance_mil_calibrated"] = round(float(it["clearance"]) * 10.0, 3)
        calibrated.append(copy)
    return calibrated


def _hash_project_files(project_eprj3: Path) -> dict[str, str]:
    root = project_eprj3.parent
    hashes = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.suffix.lower() in (".eprj3", ".esch2", ".epcb2", ".ecfg"):
            rel = p.relative_to(root).as_posix()
            hashes[rel] = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
    return hashes


def run_true_gate(
    project_eprj3: Path,
    lock_guard_baseline: dict[str, Any] | None = None,
    expected_bom_lcsc: dict[str, int] | None = None,
    rf_antenna_keepout: dict[str, Any] | None = None,
    eda_exe: str | None = None,
    work_dir: Path | None = None,
) -> dict[str, Any]:
    """Execute full two-session reopen true-connectivity & DFM sign-off gate on a private copy of project_eprj3."""
    exe = find_cli(eda_exe)
    src = project_eprj3.resolve()
    index = json.loads(src.read_text("utf-8-sig"))
    pcb_uuid = next(iter(index["profile"]["pcbs"]))
    pages = list(index["profile"].get("sheets", []))

    # 1. Native source format validation on all .esch2/.epcb2 files
    format_results = {}
    for doc in sorted(src.parent.rglob("*")):
        if doc.is_file() and doc.suffix.lower() in (".esch2", ".epcb2"):
            rel = doc.relative_to(src.parent).as_posix()
            try:
                val = validate_source(exe, doc, lenient=True)
                ok = bool(val.get("ok")) if isinstance(val, dict) else True
                summary = val.get("summary") if isinstance(val, dict) else val
                format_results[rel] = {"ok": ok, "summary": summary}
            except Exception as exc:
                format_results[rel] = {"ok": False, "error": str(exc)}

    # 2. Private copy -> Session A (rebuild + save) -> Session B (independent fresh reopen audit)
    with private_project_copy(src, parent_dir=work_dir) as copy_eprj3:
        with headless_session(exe, copy_eprj3) as sid_a:
            rebuild_res = invoke_js(exe, sid_a, JS_REBUILD_POURS, {"pcb": pcb_uuid}, timeout_sec=180)
        with headless_session(exe, copy_eprj3) as sid_b:
            audit_res = invoke_js(exe, sid_b, JS_FULL_AUDIT, {"pcb": pcb_uuid, "pages": pages}, timeout_sec=240)

    # 3. Compare Session A post-rebuild pours vs Session B freshly reopened pours
    reopen_copper_consistent = rebuild_res["after"] == audit_res["pours"]
    drc_raw = audit_res["drcRaw"]
    drc_items = _extract_drc_items(drc_raw)
    drc_strict_bool = bool(audit_res.get("drcStrictBool", False))
    drc_reported_total = int(drc_raw.get("totalCount") or 0) if isinstance(drc_raw, dict) else len(drc_items)
    drc_total_count = max(len(drc_items), drc_reported_total)
    drc_passed = drc_strict_bool and drc_total_count == 0 and (not isinstance(drc_raw, dict) or drc_raw.get("state") != "failed")
    dfm = analyze_geometry_dfm(
        audit_res["pads"],
        audit_res["vias"],
        audit_res["lines"],
        audit_res["strings"],
        rf_antenna_keepout=rf_antenna_keepout,
    )

    lock_result = None
    if lock_guard_baseline is not None:
        comp_layer_by_ref = {c["ref"]: c.get("layer", 1) for c in audit_res["components"]}
        mapped_pads = [
            {
                "header": p["ref"],
                "pin": str(p["pin"]),
                "signal": p["net"] or "",
                "layer": "BottomLayer" if (p["layer"] == 2 or comp_layer_by_ref.get(p["ref"]) == 2) else "TopLayer",
                "x_mil": p["x"],
                "y_mil": p["y"],
            }
            for p in audit_res["pads"]
        ]
        lock_result = verify_lock_guard(lock_guard_baseline, mapped_pads)

    # Reconcile actual physical PCB LCSC C-numbers against expected BOM (100% BOM-to-PCB parity!)
    actual_lcsc_counts: dict[str, int] = {}
    for comp in audit_res["components"]:
        sid = comp.get("supplierId")
        if sid:
            actual_lcsc_counts[sid] = actual_lcsc_counts.get(sid, 0) + 1
    bom_parity = None
    bom_ok = True
    if expected_bom_lcsc is not None:
        mismatches = []
        for code, exp_qty in sorted(expected_bom_lcsc.items()):
            act_qty = actual_lcsc_counts.get(code, 0)
            if act_qty != exp_qty:
                mismatches.append({"lcsc": code, "expected_qty": exp_qty, "actual_pcb_qty": act_qty})
        bom_ok = len(mismatches) == 0
        bom_parity = {"passed": bom_ok, "expected": expected_bom_lcsc, "actual_pcb": actual_lcsc_counts, "mismatches": mismatches}

    sch_passed = all(p.get("strictPassed", False) for p in audit_res["schPages"])
    format_passed = all(v["ok"] for v in format_results.values())
    gate_passed = (
        format_passed
        and sch_passed
        and bom_ok
        and reopen_copper_consistent
        and len(audit_res["pours"]) >= 1
        and audit_res["ratlineCount"] == 0
        and drc_passed
        and dfm["hole_to_hole_violation_count"] == 0
        and len(dfm["diff_pair_asymmetry"]) == 0
        and dfm["rf_keepout_violation_count"] == 0
        and dfm["silk_over_pad_count"] == 0
        and dfm["silk_too_small_count"] == 0
        and dfm["silk_to_silk_overlap_count"] == 0
        and dfm["silk_inverted_count"] == 0
        and (lock_result is None or lock_result["passed"])
    )

    return {
        "gate_passed": gate_passed,
        "project": index.get("name"),
        "source_hashes": _hash_project_files(src),
        "software_verified_checks": {
            "format_validate_passed": format_passed,
            "format_details": format_results,
            "schematic_erc_passed": sch_passed,
            "schematic_pages": audit_res["schPages"],
            "schematic_errors": audit_res["schErrors"],
            "netlist_bytes": {"sch_enet": audit_res.get("schEnetLen", 0), "pcb_enet": audit_res.get("pcbEnetLen", 0)},
            "bom_to_pcb_parity": bom_parity,
            "reopen_copper_consistent": reopen_copper_consistent,
            "pour_count": len(audit_res["pours"]),
            "ratline_count_paginated": audit_res["ratlineCount"],
            "ratlines_sample": audit_res["ratlinesSample"],
            "pcb_drc_strict_passed": drc_strict_bool,
            "pcb_drc_state": drc_raw.get("state") if isinstance(drc_raw, dict) else ("passed" if drc_total_count == 0 else "failed"),
            "pcb_drc_count": drc_total_count,
            "pcb_drc_sample": drc_items[:15],
            "dfm_geometry": dfm,
            "lock_guard": lock_result,
        },
        "pending_prototype_tests": PENDING_PROTOTYPE_TESTS,
    }


def run_selftest() -> dict[str, Any]:
    """Offline self-test of unit calibration, hole clearance, diff-pair symmetry, and real-board SilkGuard S1-S4."""
    # Inject: 2 vias 8 mil edge-to-edge (<11.8), asymmetric USB_DP/USB_DM widths (5.0 vs 5.5),
    # silk overlapping pad (U1), blurry 24-mil silk (R1), colliding RST/SW2 texts, and 180-deg upside-down text!
    dfm = analyze_geometry_dfm(
        pads=[{"ref": "U1", "pin": "1", "net": "3V3", "layer": 1, "x": 100.0, "y": 100.0, "pad": ["RECT", 30, 50], "hole": 0}],
        vias=[
            {"id": "v1", "net": "GND", "x": 200.0, "y": 200.0, "drill": 12.0, "diameter": 20.0},
            {"id": "v2", "net": "3V3", "x": 220.0, "y": 200.0, "drill": 12.0, "diameter": 20.0},
            {"id": "v_rf", "net": "GND", "x": 1800.0, "y": 3505.0, "drill": 12.0, "diameter": 20.0},
        ],
        lines=[
            {"id": "l1", "net": "USB_DP", "layer": 1, "width": 5.0, "x1": 0, "y1": 0, "x2": 10, "y2": 0},
            {"id": "l2", "net": "USB_DM", "layer": 1, "width": 5.5, "x1": 0, "y1": 20, "x2": 10, "y2": 20},
        ],
        strings=[
            {"id": "s1", "text": "U1", "layer": 3, "x": 95.0, "y": 95.0, "fontSize": 40.0, "lineWidth": 6.0, "rotation": 0, "alignMode": 3},
            {"id": "s2", "text": "R1", "layer": 3, "x": 500.0, "y": 500.0, "fontSize": 24.0, "lineWidth": 4.0, "rotation": 0, "alignMode": 3},
            {"id": "s3", "text": "RST", "layer": 3, "x": 700.0, "y": 700.0, "fontSize": 40.0, "lineWidth": 6.0, "rotation": 0, "alignMode": 3},
            {"id": "s4", "text": "SW2", "layer": 3, "x": 710.0, "y": 710.0, "fontSize": 40.0, "lineWidth": 6.0, "rotation": 180, "alignMode": 3},
        ],
        rf_antenna_keepout={"edge": "north", "min_x_mil": 1210.0, "max_x_mil": 2390.0, "min_y_mil": 2940.0, "max_y_mil": 3420.0},
    )
    assert dfm["hole_to_hole_violation_count"] == 1 and dfm["hole_to_hole_violations"][0]["edge_mil"] == 8.0
    assert len(dfm["diff_pair_asymmetry"]) == 1
    assert dfm["rf_keepout_violation_count"] == 1 and dfm["rf_keepout_violations"][0]["id"] == "v_rf"
    assert dfm["silk_over_pad_count"] == 1 and dfm["silk_over_pad_items"][0]["text"] == "U1"
    assert dfm["silk_too_small_count"] == 1 and dfm["silk_too_small_items"][0]["text"] == "R1"
    assert dfm["silk_to_silk_overlap_count"] == 1
    assert dfm["silk_inverted_count"] == 1

    # Verify real JLCEDA Pro checkDetailed({state, totalCount, violations}) schema AND fail-closed guard!
    cal = _extract_drc_items({"state": "failed", "totalCount": 1, "violations": [{"minDistance": 0.3934, "clearance": 0.40157, "errorType": "Safe Spacing"}]})
    assert len(cal) == 1 and cal[0]["minDistance_mil_calibrated"] == 3.934 and cal[0]["clearance_mil_calibrated"] == 4.016
    fail_closed = _extract_drc_items({"state": "failed", "totalCount": 3, "violations": []})
    assert len(fail_closed) == 1 and fail_closed[0]["errorType"] == "DRC_FAILED_UNPARSED"

    return {
        "selftest": "PASSED",
        "caught_hole_edge_mil": dfm["hole_to_hole_violations"][0]["edge_mil"],
        "caught_diff_asymmetry": dfm["diff_pair_asymmetry"][0]["pair"],
        "caught_rf_keepout_intruder": dfm["rf_keepout_violations"][0]["id"],
        "caught_silk_defects": {
            "over_pad": dfm["silk_over_pad_items"][0]["text"],
            "too_small_blurry": dfm["silk_too_small_items"][0]["text"],
            "text_collision_pair": [dfm["silk_to_silk_overlap_items"][0]["a"], dfm["silk_to_silk_overlap_items"][0]["b"]],
            "inverted_180_count": dfm["silk_inverted_count"],
        },
        "unit_calibration_10mil_to_mil": [cal[0]["minDistance_mil_calibrated"], cal[0]["clearance_mil_calibrated"]],
    }
