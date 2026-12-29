"""Cross-project native JLCEDA Pro (.eprj3 / .epcb2) geometry parser and CoreBoardSpec extractor."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from .mate_solver import CoreBoardSpec, CorePin


def _resolve_epcb2(path: Path) -> Path:
    p = path.resolve()
    if p.suffix.lower() == ".epcb2" and p.is_file():
        return p
    if p.suffix.lower() == ".eprj3" and p.is_file():
        epcbs = sorted(p.parent.rglob("*.epcb2"))
        if not epcbs:
            raise FileNotFoundError(f"No .epcb2 found inside project folder: {p.parent}")
        return epcbs[0]
    if p.is_dir():
        epcbs = sorted(p.rglob("*.epcb2"))
        if epcbs:
            return epcbs[0]
    raise FileNotFoundError(f"Expected .eprj3, .epcb2, or project folder, got: {p}")


def _transform_local_pad(lx: float, ly: float, comp_x: float, comp_y: float, angle_deg: float, bottom_layer: bool) -> tuple[float, float]:
    """Convert footprint-local (lx, ly) into board absolute (x, y) matching JLCEDA Pro coordinate convention."""
    mx = -lx if bottom_layer else lx
    rad = math.radians(angle_deg % 360)
    c, s = math.cos(rad), math.sin(rad)
    return (round(comp_x + mx * c - ly * s, 3), round(comp_y + mx * s + ly * c, 3))


def _poly_bbox(path_arr: list[Any]) -> tuple[float, float, float, float] | None:
    nums = [float(v) for v in path_arr if isinstance(v, (int, float))]
    if len(nums) < 4:
        return None
    xs = nums[0::2]
    ys = nums[1::2]
    return (min(xs), min(ys), max(xs), max(ys))


def parse_epcb2_geometry(project_or_epcb2: Path) -> dict[str, Any]:
    """Parse native JLCEDA Pro .epcb2 record stream offline with zero external dependencies."""
    epcb2 = _resolve_epcb2(project_or_epcb2)
    cur_doc_type: str | None = None
    cur_doc_uuid: str | None = None

    fp_pads: dict[str, list[dict[str, Any]]] = {}
    comps: dict[str, dict[str, Any]] = {}
    comp_attrs: dict[str, dict[str, Any]] = {}
    pad_nets: dict[tuple[str, str], str] = {}
    outlines: list[list[Any]] = []
    silk_polys: list[list[Any]] = []
    tracks: list[dict[str, Any]] = []
    vias: list[dict[str, Any]] = []
    pours: list[dict[str, Any]] = []
    holes: list[dict[str, Any]] = []
    silks: list[dict[str, Any]] = []
    layer_states: dict[str, dict[str, Any]] = {}

    for raw_line in epcb2.read_text("utf-8-sig").splitlines():
        if "||" not in raw_line:
            continue
        h_str, b_str = raw_line.split("||", 1)
        if b_str.endswith("|"):
            b_str = b_str[:-1]
        h = json.loads(h_str)
        b = json.loads(b_str) if b_str else None
        rtype = h.get("type")
        rid = h.get("id")

        if rtype == "DOCHEAD" and b:
            cur_doc_type = b.get("docType")
            cur_doc_uuid = b.get("uuid")
            continue

        if cur_doc_type == "FOOTPRINT" and cur_doc_uuid and rtype == "PAD":
            if b:
                fp_pads.setdefault(cur_doc_uuid, []).append({
                    "id": rid,
                    "num": str(b.get("num", "")),
                    "lx": float(b.get("centerX", 0.0)),
                    "ly": float(b.get("centerY", 0.0)),
                    "layerId": b.get("layerId", 12),
                    "defaultPad": b.get("defaultPad") or {},
                    "hole": b.get("hole") or {},
                })
            continue

        if cur_doc_type != "PCB":
            continue

        if rtype == "COMPONENT":
            if b:
                comps[rid] = b
            else:
                comps.pop(rid, None)
        elif rtype == "ATTR" and b:
            pid = b.get("parentId")
            key = b.get("key")
            if pid and key:
                comp_attrs.setdefault(pid, {})[key] = b.get("value")
                if key == "Designator" and b.get("valueVisible") and b.get("x") is not None and b.get("y") is not None:
                    silks.append({
                        "text": str(b.get("value", "")),
                        "layer": b.get("layerId", 3),
                        "x": float(b["x"]),
                        "y": float(b["y"]),
                        "fontSize": float(b.get("fontSize") or 40),
                    })
        elif rtype == "PAD_NET" and b:
            try:
                key_arr = json.loads(rid) if isinstance(rid, str) and rid.startswith("[") else None
                if isinstance(key_arr, list) and len(key_arr) >= 3:
                    pad_nets[(str(key_arr[1]), str(key_arr[2]))] = str(b.get("padNet") or "")
            except ValueError:
                pass
        elif rtype == "POLY" and b and b.get("layerId") == 11 and b.get("path"):
            outlines.append(b["path"])
        elif rtype == "POLY" and b and b.get("layerId") == 3 and b.get("path"):
            silk_polys.append(b["path"])
        elif rtype == "LINE" and b:
            tracks.append({
                "id": rid,
                "net": b.get("netName", ""),
                "layer": b.get("layerId", 1),
                "x1": float(b.get("startX", 0.0)),
                "y1": float(b.get("startY", 0.0)),
                "x2": float(b.get("endX", 0.0)),
                "y2": float(b.get("endY", 0.0)),
                "width": float(b.get("width", 8.0)),
            })
        elif rtype == "VIA" and b:
            vias.append({
                "id": rid,
                "net": b.get("netName", ""),
                "x": float(b.get("centerX", 0.0)),
                "y": float(b.get("centerY", 0.0)),
                "drill": float(b.get("holeDiameter", 12.0)),
                "diameter": float(b.get("diameter", 20.0)),
            })
        elif rtype == "POUR" and b:
            pours.append({
                "id": rid,
                "net": b.get("netName", ""),
                "layer": b.get("layerId", 1),
                "name": b.get("pourName", ""),
                "path": b.get("path") or [],
            })
        elif rtype == "PAD" and b:
            # Free-standing PCB pads (e.g. M3 mounting holes!)
            h_info = b.get("hole") or {}
            dia = float(h_info.get("width") or 0.0)
            if dia > 0:
                holes.append({
                    "id": rid,
                    "x": float(b.get("centerX", 0.0)),
                    "y": float(b.get("centerY", 0.0)),
                    "drill_mil": round(dia, 3),
                    "plated": bool(b.get("plated", False)),
                })
        elif rtype == "STRING" and b:
            silks.append({
                "text": str(b.get("text", "")),
                "layer": b.get("layerId", 3),
                "x": float(b.get("x", 0.0)),
                "y": float(b.get("y", 0.0)),
                "fontSize": float(b.get("fontSize") or 40),
                "rotation": float(b.get("rotation") or 0.0),
            })
        elif rtype == "LAYER" and b and rid:
            layer_states[str(rid)] = b

    # Reconstruct absolute component pads
    parsed_comps = []
    for cid, c in comps.items():
        attrs = comp_attrs.get(cid, {})
        ref = str(attrs.get("Designator") or cid[:8])
        fp_uuid = attrs.get("Footprint")
        cx, cy = float(c.get("x", 0.0)), float(c.get("y", 0.0))
        ang = float(c.get("angle", 0.0))
        layer = int(c.get("layerId", 1))
        bottom = layer == 2
        dev_raw = (c.get("attrs") or {}).get("DeviceName", "")
        dev_name = dev_raw
        if isinstance(dev_raw, str) and dev_raw.startswith("{"):
            try:
                dev_name = json.loads(dev_raw).get("name", dev_raw)
            except ValueError:
                pass
        pads = []
        for fp_p in fp_pads.get(fp_uuid, []):
            ax, ay = _transform_local_pad(fp_p["lx"], fp_p["ly"], cx, cy, ang, bottom)
            net = pad_nets.get((cid, fp_p["num"]), "")
            dp = fp_p["defaultPad"]
            pads.append({
                "pin": fp_p["num"],
                "net": net,
                "x_mil": ax,
                "y_mil": ay,
                "layer": fp_p["layerId"],
                "w_mil": float(dp.get("width") or 40.0),
                "h_mil": float(dp.get("height") or 40.0),
                "drill_mil": float((fp_p["hole"] or {}).get("width") or 0.0),
            })
        parsed_comps.append({
            "id": cid,
            "ref": ref,
            "device": dev_name,
            "layer": layer,
            "x_mil": round(cx, 3),
            "y_mil": round(cy, 3),
            "angle": ang,
            "pads": pads,
        })

    bbox = None
    for path_arr in outlines:
        b = _poly_bbox(path_arr)
        if b:
            bbox = b if bbox is None else (min(bbox[0], b[0]), min(bbox[1], b[1]), max(bbox[2], b[2]), max(bbox[3], b[3]))

    enabled_copper_layers = [
        b for b in layer_states.values()
        if b.get("use") and str(b.get("layerType", "")).upper() in ("TOP", "BOTTOM", "SIGNAL", "PLANE")
    ]
    used_layer_ids = sorted({
        int(t["layer"]) for t in tracks
    } | {
        int(p["layer"]) for p in pours
    } | {
        int(b["layerId"]) for b in enabled_copper_layers if b.get("layerId") is not None
    })

    return {
        "epcb2": str(epcb2),
        "board_bbox_mil": list(bbox) if bbox else None,
        "outlines": outlines,
        "silk_polys": silk_polys,
        "components": parsed_comps,
        "tracks": tracks,
        "vias": vias,
        "pours": pours,
        "holes": holes,
        "silks": silks,
        "layer_phys_count": max(len(enabled_copper_layers), len(used_layer_ids), 2),
        "copper_layer_ids": used_layer_ids or [1, 2],
    }


def extract_core_board_spec(
    project_or_epcb2: Path,
    header_refs: list[str] | None = None,
    min_header_pins: int = 8,
    name: str | None = None,
) -> CoreBoardSpec:
    """Extract a reusable CoreBoardSpec directly from any external JLCEDA Pro .eprj3 / .epcb2 core-board project."""
    geom = parse_epcb2_geometry(project_or_epcb2)
    comps = geom["components"]

    if header_refs:
        wanted = set(header_refs)
        headers = [c for c in comps if c["ref"] in wanted]
    else:
        headers = []
        for c in comps:
            pads = c["pads"]
            if len(pads) < min_header_pins:
                continue
            tag = f"{c['ref']} {c['device']}".upper()
            if "USB" in tag or "TYPE-C" in tag:
                continue
            tht_ratio = sum(1 for p in pads if p["drill_mil"] > 0) / len(pads)
            if tht_ratio >= 0.75:
                headers.append(c)
    if not headers:
        raise ValueError(f"No multi-pin mating headers (>= {min_header_pins} pins) found in {geom['epcb2']}")

    all_hdr_pads = [p for h in headers for p in h["pads"]]
    if geom["board_bbox_mil"]:
        bx0, by0, bx1, by1 = geom["board_bbox_mil"]
    else:
        xs = [p["x_mil"] for p in all_hdr_pads]
        ys = [p["y_mil"] for p in all_hdr_pads]
        bx0, by0, bx1, by1 = min(xs) - 150.0, min(ys) - 150.0, max(xs) + 150.0, max(ys) + 150.0

    # Center coordinates around the header mating center so carrier alignment is exact
    cx = (min(p["x_mil"] for p in all_hdr_pads) + max(p["x_mil"] for p in all_hdr_pads)) / 2.0
    cy = (min(p["y_mil"] for p in all_hdr_pads) + max(p["y_mil"] for p in all_hdr_pads)) / 2.0

    core_pins: list[CorePin] = []
    for h in sorted(headers, key=lambda item: item["ref"]):
        for p in sorted(
            h["pads"],
            key=lambda item: (0, int(item["pin"]), "") if str(item["pin"]).isdigit() else (1, 0, str(item["pin"])),
        ):
            sig = p["net"] or f"NC_{h['ref']}_{p['pin']}"
            dom = "GND" if sig.upper() == "GND" else "5V" if sig.upper() in ("5V", "VBUS") else "3V3"
            core_pins.append(CorePin(
                header=h["ref"],
                pin=str(p["pin"]),
                signal=sig,
                x_mil=round(p["x_mil"] - cx, 1),
                y_mil=round(p["y_mil"] - cy, 1),
                domain=dom,
            ))

    # Detect USB edge from any USB/TYPE-C component on the core board
    usb_edge = "none"
    for c in comps:
        tag = f"{c['ref']} {c['device']}".upper()
        if "USB" in tag or "TYPE-C" in tag:
            dists = {
                "north": abs(by1 - c["y_mil"]),
                "south": abs(c["y_mil"] - by0),
                "east": abs(bx1 - c["x_mil"]),
                "west": abs(c["x_mil"] - bx0),
            }
            usb_edge = min(dists, key=dists.get)
            break

    rel_holes = tuple(
        (round(h["x"] - cx, 3), round(h["y"] - cy, 3), h["drill_mil"])
        for h in geom["holes"]
        if h["drill_mil"] >= 80.0
    )

    spec_name = name or Path(geom["epcb2"]).parent.parent.name
    return CoreBoardSpec(
        name=spec_name,
        width_mil=round(bx1 - bx0, 3),
        height_mil=round(by1 - by0, 3),
        usb_edge=usb_edge,  # type: ignore[arg-type]
        usb_overhang_mil=320.0 if usb_edge != "none" else 0.0,
        underbody_max_height_mm=6.5,
        pins=tuple(core_pins),
        holes_mil=rel_holes,
    )


def compute_layout_metrics(geom: dict[str, Any], close_parallel_gap_mil: float = 24.0) -> dict[str, Any]:
    """Compute real quantitative PCB SI/layout quality metrics directly from native .epcb2 geometry."""
    MIL_TO_MM = 0.0254
    bbox = geom.get("board_bbox_mil") or [0.0, 0.0, 0.0, 0.0]
    bw_mm = round((bbox[2] - bbox[0]) * MIL_TO_MM, 2)
    bh_mm = round((bbox[3] - bbox[1]) * MIL_TO_MM, 2)
    area_mm2 = round(bw_mm * bh_mm, 1)

    tracks = geom.get("tracks", [])
    total_len_mil = 0.0
    tracks_by_layer: dict[str, int] = {}
    short_chamfers = 0
    right_angles = 0

    # Group tracks by (layer, net) to inspect corner geometry & compute total length
    by_ln: dict[tuple[int, str], list[dict[str, Any]]] = {}
    by_layer_segs: dict[int, list[dict[str, Any]]] = {}
    for t in tracks:
        dx = float(t["x2"]) - float(t["x1"])
        dy = float(t["y2"]) - float(t["y1"])
        seg_len = math.hypot(dx, dy)
        total_len_mil += seg_len
        lkey = f"L{t['layer']}"
        tracks_by_layer[lkey] = tracks_by_layer.get(lkey, 0) + 1
        rec = {**t, "dx": dx, "dy": dy, "len": seg_len}
        by_ln.setdefault((int(t["layer"]), str(t["net"])), []).append(rec)
        by_layer_segs.setdefault(int(t["layer"]), []).append(rec)
        # Diagonal short chamfer (< 8 mil)
        if abs(dx) > 0.5 and abs(dy) > 0.5 and seg_len < 8.0:
            short_chamfers += 1

    # Detect sharp 90-degree corners between connected same-net/same-layer segments
    for segs in by_ln.values():
        for i in range(len(segs)):
            a = segs[i]
            if a["len"] < 1.0:
                continue
            for j in range(i + 1, len(segs)):
                b = segs[j]
                if b["len"] < 1.0:
                    continue
                shared = (
                    (math.hypot(a["x2"] - b["x1"], a["y2"] - b["y1"]) < 0.8)
                    or (math.hypot(a["x1"] - b["x2"], a["y1"] - b["y2"]) < 0.8)
                    or (math.hypot(a["x2"] - b["x2"], a["y2"] - b["y2"]) < 0.8)
                    or (math.hypot(a["x1"] - b["x1"], a["y1"] - b["y1"]) < 0.8)
                )
                if not shared:
                    continue
                dot = abs((a["dx"] * b["dx"] + a["dy"] * b["dy"]) / (a["len"] * b["len"]))
                if dot < 0.08:  # ~90 degree corner!
                    right_angles += 1

    # Compute close parallel crosstalk length (different nets, same layer, parallel axis, spacing < 3W = 24 mil)
    close_parallel_mil = 0.0
    for segs in by_layer_segs.values():
        h_segs = [s for s in segs if abs(s["dy"]) < 0.5 and s["len"] >= 10.0]
        v_segs = [s for s in segs if abs(s["dx"]) < 0.5 and s["len"] >= 10.0]
        for i in range(len(h_segs)):
            a = h_segs[i]
            ax0, ax1 = min(a["x1"], a["x2"]), max(a["x1"], a["x2"])
            for j in range(i + 1, len(h_segs)):
                b = h_segs[j]
                if a["net"] == b["net"]:
                    continue
                if abs(a["y1"] - b["y1"]) < close_parallel_gap_mil:
                    bx0, bx1 = min(b["x1"], b["x2"]), max(b["x1"], b["x2"])
                    ov = min(ax1, bx1) - max(ax0, bx0)
                    if ov > 0:
                        close_parallel_mil += ov
        for i in range(len(v_segs)):
            a = v_segs[i]
            ay0, ay1 = min(a["y1"], a["y2"]), max(a["y1"], a["y2"])
            for j in range(i + 1, len(v_segs)):
                b = v_segs[j]
                if a["net"] == b["net"]:
                    continue
                if abs(a["x1"] - b["x1"]) < close_parallel_gap_mil:
                    by0, by1 = min(b["y1"], b["y2"]), max(b["y1"], b["y2"])
                    ov = min(ay1, by1) - max(ay0, by0)
                    if ov > 0:
                        close_parallel_mil += ov

    # Average decoupling capacitor distance to nearest peripheral power pad
    comps = geom.get("components", [])
    dec_dists_mil: list[float] = []
    hdr_pwr_pads = [
        p for c in comps if c["ref"].startswith("J")
        for p in c.get("pads", []) if str(p.get("net", "")).upper() in ("3V3", "5V")
    ]
    for c in comps:
        if c["ref"].startswith("C_DEC") and hdr_pwr_pads:
            dmin = min(math.hypot(c["x_mil"] - p["x_mil"], c["y_mil"] - p["y_mil"]) for p in hdr_pwr_pads)
            dec_dists_mil.append(dmin)

    return {
        "board_width_mm": bw_mm,
        "board_height_mm": bh_mm,
        "board_area_mm2": area_mm2,
        "fits_jlc_100x100_free": bw_mm <= 100.0 and bh_mm <= 100.0,
        "copper_layers": max(2, int(geom.get("layer_phys_count") or 2)),
        "tracks_by_layer": tracks_by_layer,
        "total_trace_length_mm": round(total_len_mil * MIL_TO_MM, 2),
        "via_count": len(geom.get("vias", [])),
        "right_angle_corners": right_angles,
        "short_chamfers": short_chamfers,
        "close_parallel_crosstalk_mm": round(close_parallel_mil * MIL_TO_MM, 2),
        "avg_decoupling_dist_mm": round((sum(dec_dists_mil) / len(dec_dists_mil)) * MIL_TO_MM, 2) if dec_dists_mil else 0.0,
    }
