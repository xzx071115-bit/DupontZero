"""Core-board 2D/3D mating coordinate solver, keepout generator, and LockGuard geometric fingerprint."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import math
from typing import Any, Iterable, Literal

MountMode = Literal["top_plug", "bottom_plug"]


@dataclass(frozen=True)
class CorePin:
    header: str
    pin: str
    signal: str
    x_mil: float
    y_mil: float
    domain: str = "3V3"  # 5V, 3V3, GND, ANALOG, STRAP, DEBUG


@dataclass(frozen=True)
class CoreBoardSpec:
    name: str
    width_mil: float
    height_mil: float
    usb_edge: Literal["north", "south", "east", "west", "none"]
    usb_overhang_mil: float
    underbody_max_height_mm: float
    pins: tuple[CorePin, ...]
    holes_mil: tuple[tuple[float, float, float], ...] = ()  # (x, y, drill_mil)
    rf_antenna_edge: Literal["north", "south", "east", "west", "none"] = "none"
    rf_antenna_depth_mil: float = 0.0


def _rot2d(x: float, y: float, deg: float) -> tuple[float, float]:
    rad = math.radians(deg % 360)
    c, s = math.cos(rad), math.sin(rad)
    return (x * c - y * s, x * s + y * c)


def solve_mating(
    spec: CoreBoardSpec,
    origin_x_mil: float,
    origin_y_mil: float,
    rotation_deg: float = 0.0,
    mount: MountMode = "top_plug",
) -> dict[str, Any]:
    """
    Transform core-board local coordinates (centered at (0,0), top-view) onto the carrier PCB top-view.
    - top_plug: core board plugs onto carrier Top Layer face-up -> (x, y) preserved before rotation.
    - bottom_plug: core board plugs onto carrier Bottom Layer (or upside-down) -> mirror X -> (-x, y) before rotation!
      Forgetting this X-mirror swaps left/right header rows and causes instant power-to-ground burnout.
    """
    if mount not in ("top_plug", "bottom_plug"):
        raise ValueError(f"Invalid mount mode: {mount}")

    mirror_x = -1.0 if mount == "bottom_plug" else 1.0
    carrier_layer = "BottomLayer" if mount == "bottom_plug" else "TopLayer"

    mated_pins = []
    for p in spec.pins:
        rx, ry = _rot2d(p.x_mil * mirror_x, p.y_mil, rotation_deg)
        mated_pins.append({
            "header": p.header,
            "pin": p.pin,
            "signal": p.signal,
            "domain": p.domain,
            "layer": carrier_layer,
            "x_mil": round(origin_x_mil + rx, 3),
            "y_mil": round(origin_y_mil + ry, 3),
        })

    holes = []
    for hx, hy, drill in spec.holes_mil:
        rx, ry = _rot2d(hx * mirror_x, hy, rotation_deg)
        holes.append({
            "x_mil": round(origin_x_mil + rx, 3),
            "y_mil": round(origin_y_mil + ry, 3),
            "drill_mil": round(drill, 3),
        })

    half_w, half_h = spec.width_mil / 2.0, spec.height_mil / 2.0
    corners = [
        _rot2d(cx * mirror_x, cy, rotation_deg)
        for cx, cy in ((-half_w, -half_h), (half_w, -half_h), (half_w, half_h), (-half_w, half_h))
    ]
    xs = [origin_x_mil + c[0] for c in corners]
    ys = [origin_y_mil + c[1] for c in corners]
    projection_bbox = {
        "min_x_mil": round(min(xs), 3),
        "min_y_mil": round(min(ys), 3),
        "max_x_mil": round(max(xs), 3),
        "max_y_mil": round(max(ys), 3),
        "layer": carrier_layer,
        "max_component_height_mm": spec.underbody_max_height_mm,
    }

    usb_keepout = None
    if spec.usb_edge != "none":
        edge_vec = {"north": (0.0, half_h), "south": (0.0, -half_h), "east": (half_w, 0.0), "west": (-half_w, 0.0)}[spec.usb_edge]
        ux, uy = _rot2d(edge_vec[0] * mirror_x, edge_vec[1], rotation_deg)
        out_x, out_y = _rot2d(
            (1.0 if spec.usb_edge == "east" else -1.0 if spec.usb_edge == "west" else 0.0) * mirror_x,
            (1.0 if spec.usb_edge == "north" else -1.0 if spec.usb_edge == "south" else 0.0),
            rotation_deg,
        )
        cx_u = origin_x_mil + ux + out_x * (spec.usb_overhang_mil / 2.0)
        cy_u = origin_y_mil + uy + out_y * (spec.usb_overhang_mil / 2.0)
        span = max(480.0, spec.usb_overhang_mil)
        usb_keepout = {
            "center_x_mil": round(cx_u, 3),
            "center_y_mil": round(cy_u, 3),
            "min_x_mil": round(cx_u - span / 2.0, 3),
            "min_y_mil": round(cy_u - span / 2.0, 3),
            "max_x_mil": round(cx_u + span / 2.0, 3),
            "max_y_mil": round(cy_u + span / 2.0, 3),
            "reason": "USB cable plug clearance zone (no tall connectors or shrouds allowed)",
        }

    antenna_keepout = None
    if spec.rf_antenna_edge != "none" and spec.rf_antenna_depth_mil > 0:
        a_edge_vec = {"north": (0.0, half_h), "south": (0.0, -half_h), "east": (half_w, 0.0), "west": (-half_w, 0.0)}[spec.rf_antenna_edge]
        ax, ay = _rot2d(a_edge_vec[0] * mirror_x, a_edge_vec[1], rotation_deg)
        aout_x, aout_y = _rot2d(
            (1.0 if spec.rf_antenna_edge == "east" else -1.0 if spec.rf_antenna_edge == "west" else 0.0) * mirror_x,
            (1.0 if spec.rf_antenna_edge == "north" else -1.0 if spec.rf_antenna_edge == "south" else 0.0),
            rotation_deg,
        )
        # Keepout spans inside the RF overhang (clear of pins) outward to board edge
        inward = min(220.0, spec.rf_antenna_depth_mil * 0.85)
        outward = spec.rf_antenna_depth_mil
        if abs(aout_y) >= abs(aout_x):
            y_a = origin_y_mil + ay - aout_y * inward
            y_b = origin_y_mil + ay + aout_y * outward
            antenna_keepout = {
                "edge": spec.rf_antenna_edge,
                "min_x_mil": round(min(xs) - 40.0, 3),
                "max_x_mil": round(max(xs) + 40.0, 3),
                "min_y_mil": round(min(y_a, y_b), 3),
                "max_y_mil": round(max(y_a, y_b), 3),
                "reason": "RF/Wi-Fi/BLE antenna all-layer copper & component keepout zone",
            }
        else:
            x_a = origin_x_mil + ax - aout_x * inward
            x_b = origin_x_mil + ax + aout_x * outward
            antenna_keepout = {
                "edge": spec.rf_antenna_edge,
                "min_x_mil": round(min(x_a, x_b), 3),
                "max_x_mil": round(max(x_a, x_b), 3),
                "min_y_mil": round(min(ys) - 40.0, 3),
                "max_y_mil": round(max(ys) + 40.0, 3),
                "reason": "RF/Wi-Fi/BLE antenna all-layer copper & component keepout zone",
            }

    result = {
        "core_board": spec.name,
        "mount": mount,
        "carrier_layer": carrier_layer,
        "origin_mil": [round(origin_x_mil, 3), round(origin_y_mil, 3)],
        "rotation_deg": round(rotation_deg % 360, 3),
        "pins": mated_pins,
        "holes": holes,
        "projection_keepout": projection_bbox,
        "usb_keepout": usb_keepout,
        "antenna_keepout": antenna_keepout,
    }
    result["lock_guard"] = build_lock_fingerprint(mated_pins, holes)
    return result


def build_lock_fingerprint(pins: Iterable[dict[str, Any]], holes: Iterable[dict[str, Any]] = ()) -> dict[str, Any]:
    norm_pins = sorted(
        (
            {
                "key": f"{p['header']}.{p['pin']}",
                "signal": p["signal"],
                "layer": p.get("layer", "TopLayer"),
                "x_mil": round(float(p["x_mil"]), 3),
                "y_mil": round(float(p["y_mil"]), 3),
            }
            for p in pins
        ),
        key=lambda item: item["key"],
    )
    norm_holes = sorted(
        (
            {
                "x_mil": round(float(h["x_mil"]), 3),
                "y_mil": round(float(h["y_mil"]), 3),
                "drill_mil": round(float(h["drill_mil"]), 3),
            }
            for h in holes
        ),
        key=lambda item: (item["x_mil"], item["y_mil"]),
    )
    canonical = json.dumps({"pins": norm_pins, "holes": norm_holes}, sort_keys=True, separators=(",", ":"))
    return {
        "sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        "locked_pin_count": len(norm_pins),
        "locked_hole_count": len(norm_holes),
        "pins": norm_pins,
        "holes": norm_holes,
    }


def verify_lock_guard(
    baseline_lock: dict[str, Any],
    actual_pins: Iterable[dict[str, Any]],
    tolerance_mil: float = 0.1,
) -> dict[str, Any]:
    """Verify no locked mating pad moved, flipped layer, or swapped net beyond tolerance_mil."""
    expected = {p["key"]: p for p in baseline_lock["pins"]}
    actual_map = {f"{p['header']}.{p['pin']}": p for p in actual_pins}

    violations = []
    max_delta = 0.0
    for key, exp in expected.items():
        act = actual_map.get(key)
        if act is None:
            violations.append({"key": key, "type": "MISSING_LOCKED_PAD", "expected": exp})
            continue
        dx = float(act["x_mil"]) - exp["x_mil"]
        dy = float(act["y_mil"]) - exp["y_mil"]
        delta = math.hypot(dx, dy)
        max_delta = max(max_delta, delta)
        if delta > tolerance_mil:
            violations.append({
                "key": key,
                "type": "COORDINATE_DRIFT",
                "delta_mil": round(delta, 4),
                "expected": [exp["x_mil"], exp["y_mil"]],
                "actual": [round(float(act["x_mil"]), 3), round(float(act["y_mil"]), 3)],
            })
        if act.get("signal") and act["signal"] != exp["signal"]:
            violations.append({"key": key, "type": "NET_MISMATCH_OR_MIRROR_SWAP", "expected": exp["signal"], "actual": act["signal"]})
        if act.get("layer") and act["layer"] != exp["layer"]:
            violations.append({"key": key, "type": "LAYER_FLIP", "expected": exp["layer"], "actual": act["layer"]})

    return {
        "passed": len(violations) == 0,
        "tolerance_mil": tolerance_mil,
        "max_delta_mil": round(max_delta, 4),
        "violation_count": len(violations),
        "violations": violations,
    }


def check_component_interference(
    mated_plan: dict[str, Any],
    placed_parts: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Detect tall parts colliding under core-board body or blocking USB cable insertion corridor."""
    issues = []
    proj = mated_plan["projection_keepout"]
    usb = mated_plan.get("usb_keepout")
    ant = mated_plan.get("antenna_keepout")
    for part in placed_parts:
        x, y = float(part["x_mil"]), float(part["y_mil"])
        h_mm = float(part.get("height_mm", 0.0))
        layer = part.get("layer", proj["layer"])
        if layer == proj["layer"] and proj["min_x_mil"] <= x <= proj["max_x_mil"] and proj["min_y_mil"] <= y <= proj["max_y_mil"]:
            if h_mm > proj["max_component_height_mm"]:
                issues.append({
                    "ref": part["ref"],
                    "type": "UNDERBODY_HEIGHT_COLLISION",
                    "height_mm": h_mm,
                    "limit_mm": proj["max_component_height_mm"],
                    "pos_mil": [x, y],
                })
        if usb and usb["min_x_mil"] <= x <= usb["max_x_mil"] and usb["min_y_mil"] <= y <= usb["max_y_mil"]:
            if h_mm > 2.0:
                issues.append({
                    "ref": part["ref"],
                    "type": "USB_PLUG_CORRIDOR_BLOCKED",
                    "height_mm": h_mm,
                    "pos_mil": [x, y],
                })
        if ant and ant["min_x_mil"] <= x <= ant["max_x_mil"] and ant["min_y_mil"] <= y <= ant["max_y_mil"]:
            issues.append({
                "ref": part["ref"],
                "type": "RF_ANTENNA_KEEPOUT_VIOLATION",
                "height_mm": h_mm,
                "pos_mil": [x, y],
            })
    return issues


def builtin_stm32f103c8t6_bluepill() -> CoreBoardSpec:
    """Standard 40-pin STM32F103C8T6 core board: two 1x20 headers spaced 600 mil apart, 100 mil pitch, USB North."""
    left_Row = [
        ("VBAT", "3V3"), ("PC13", "3V3"), ("PC14", "3V3"), ("PC15", "3V3"), ("PA0", "ANALOG"),
        ("PA1", "ANALOG"), ("PA2", "3V3"), ("PA3", "3V3"), ("PA4", "3V3"), ("PA5", "3V3"),
        ("PA6", "3V3"), ("PA7", "3V3"), ("PB0", "ANALOG"), ("PB1", "ANALOG"), ("PB10", "3V3"),
        ("PB11", "3V3"), ("NRST", "DEBUG"), ("3V3", "3V3"), ("GND", "GND"), ("GND", "GND"),
    ]
    right_Row = [
        ("5V", "5V"), ("GND", "GND"), ("3V3", "3V3"), ("PB12", "3V3"), ("PB13", "3V3"),
        ("PB14", "3V3"), ("PB15", "3V3"), ("PA8", "3V3"), ("PA9", "3V3"), ("PA10", "3V3"),
        ("PA11", "3V3"), ("PA12", "3V3"), ("PA15", "3V3"), ("PB3", "DEBUG"), ("PB4", "DEBUG"),
        ("PB5", "3V3"), ("PB6", "3V3"), ("PB7", "3V3"), ("PB8", "3V3"), ("PB9", "3V3"),
    ]
    pins: list[CorePin] = []
    for idx, (sig, dom) in enumerate(left_Row, start=1):
        y = 950.0 - (idx - 1) * 100.0
        pins.append(CorePin("H_LEFT", str(idx), sig, -300.0, y, dom))
    for idx, (sig, dom) in enumerate(right_Row, start=1):
        y = 950.0 - (idx - 1) * 100.0
        pins.append(CorePin("H_RIGHT", str(idx), sig, 300.0, y, dom))
    return CoreBoardSpec(
        name="STM32F103C8T6_Core_40P",
        width_mil=900.0,
        height_mil=2100.0,
        usb_edge="north",
        usb_overhang_mil=320.0,
        underbody_max_height_mm=6.5,
        pins=tuple(pins),
    )


def builtin_esp32s3_devkitc1() -> CoreBoardSpec:
    """Standard 44-pin ESP32-S3-DevKitC-1 core board: two 1x22 headers spaced 1000 mil apart, 100 mil pitch, USB South."""
    left_row = [
        ("3V3", "3V3"), ("3V3", "3V3"), ("EN", "DEBUG"), ("GPIO4", "3V3"), ("GPIO5", "3V3"),
        ("GPIO6", "3V3"), ("GPIO7", "3V3"), ("GPIO15", "3V3"), ("GPIO16", "3V3"), ("GPIO17", "3V3"),
        ("GPIO18", "3V3"), ("GPIO8", "3V3"), ("GPIO3", "STRAP"), ("GPIO46", "STRAP"), ("GPIO9", "3V3"),
        ("GPIO10", "3V3"), ("GPIO11", "3V3"), ("GPIO12", "3V3"), ("GPIO13", "3V3"), ("GPIO14", "3V3"),
        ("5V", "5V"), ("GND", "GND"),
    ]
    right_row = [
        ("GND", "GND"), ("GPIO43", "DEBUG"), ("GPIO44", "DEBUG"), ("GPIO1", "ANALOG"), ("GPIO2", "ANALOG"),
        ("GPIO42", "3V3"), ("GPIO41", "3V3"), ("GPIO40", "3V3"), ("GPIO39", "3V3"), ("GPIO38", "3V3"),
        ("GPIO37", "STRAP"), ("GPIO36", "STRAP"), ("GPIO35", "STRAP"), ("GPIO0", "STRAP"), ("GPIO45", "STRAP"),
        ("GPIO48", "3V3"), ("GPIO47", "3V3"), ("GPIO21", "3V3"), ("GPIO20", "DEBUG"), ("GPIO19", "DEBUG"),
        ("GND", "GND"), ("GND", "GND"),
    ]
    pins: list[CorePin] = []
    for idx, (sig, dom) in enumerate(left_row, start=1):
        y = 1050.0 - (idx - 1) * 100.0
        pins.append(CorePin("H_LEFT", str(idx), sig, -500.0, y, dom))
    for idx, (sig, dom) in enumerate(right_row, start=1):
        y = 1050.0 - (idx - 1) * 100.0
        pins.append(CorePin("H_RIGHT", str(idx), sig, 500.0, y, dom))
    return CoreBoardSpec(
        name="ESP32S3_DevKitC1_44P",
        width_mil=1100.0,
        height_mil=2720.0,
        usb_edge="south",
        usb_overhang_mil=350.0,
        underbody_max_height_mm=6.5,
        pins=tuple(pins),
        rf_antenna_edge="north",
        rf_antenna_depth_mil=260.0,
    )


def run_selftest() -> dict[str, Any]:
    spec = builtin_stm32f103c8t6_bluepill()
    top = solve_mating(spec, origin_x_mil=1200.0, origin_y_mil=1100.0, rotation_deg=0.0, mount="top_plug")
    bot = solve_mating(spec, origin_x_mil=1200.0, origin_y_mil=1100.0, rotation_deg=0.0, mount="bottom_plug")

    # 1. Exact 600.0 mil row spacing preserved in both top and bottom plug modes
    top_l1 = next(p for p in top["pins"] if p["header"] == "H_LEFT" and p["pin"] == "1")
    top_r1 = next(p for p in top["pins"] if p["header"] == "H_RIGHT" and p["pin"] == "1")
    bot_l1 = next(p for p in bot["pins"] if p["header"] == "H_LEFT" and p["pin"] == "1")
    bot_r1 = next(p for p in bot["pins"] if p["header"] == "H_RIGHT" and p["pin"] == "1")
    assert math.isclose(top_r1["x_mil"] - top_l1["x_mil"], 600.0, abs_tol=1e-6)
    assert math.isclose(bot_l1["x_mil"] - bot_r1["x_mil"], 600.0, abs_tol=1e-6), "Bottom plug must mirror X!"

    # 2. Exact 0.00 mil pass on unmodified pins
    clean_check = verify_lock_guard(top["lock_guard"], top["pins"])
    assert clean_check["passed"] and clean_check["max_delta_mil"] == 0.0

    # 3. Catch an un-mirrored bottom plug mistake (left/right rows reversed -> burned 5V/VBAT!)
    wrong_mirror = verify_lock_guard(bot["lock_guard"], top["pins"])
    assert not wrong_mirror["passed"] and wrong_mirror["violation_count"] >= 40

    # 4. Catch an AI auto-router nudging one locked socket pin by 5 mil
    drifted = [dict(p) for p in top["pins"]]
    drifted[0]["x_mil"] += 5.0
    drift_check = verify_lock_guard(top["lock_guard"], drifted)
    assert not drift_check["passed"] and drift_check["violations"][0]["type"] == "COORDINATE_DRIFT"

    # 5. Catch mechanical USB blocking & tall electrolytic cap under core board
    collisions = check_component_interference(
        top,
        [
            {"ref": "EC1", "x_mil": 1200.0, "y_mil": 1100.0, "height_mm": 10.5, "layer": "TopLayer"},
            {"ref": "J_PWR", "x_mil": 1200.0, "y_mil": 2310.0, "height_mm": 8.0, "layer": "TopLayer"},
        ],
    )
    assert {c["type"] for c in collisions} == {"UNDERBODY_HEIGHT_COLLISION", "USB_PLUG_CORRIDOR_BLOCKED"}

    # 6. Catch RF antenna keepout violation on ESP32-S3 wireless core board
    esp = builtin_esp32s3_devkitc1()
    esp_mated = solve_mating(esp, origin_x_mil=1800.0, origin_y_mil=1800.0, rotation_deg=0.0, mount="top_plug")
    rf_hits = check_component_interference(
        esp_mated,
        [{"ref": "L_BUCK", "x_mil": 1800.0, "y_mil": 3180.0, "height_mm": 3.0, "layer": "TopLayer"}],
    )
    assert any(c["type"] == "RF_ANTENNA_KEEPOUT_VIOLATION" for c in rf_hits), f"Expected RF keepout hit, got {rf_hits}"

    return {
        "selftest": "PASSED",
        "core_board": spec.name,
        "locked_pins": top["lock_guard"]["locked_pin_count"],
        "fingerprint": top["lock_guard"]["sha256"][:16],
        "caught_mirror_error_count": wrong_mirror["violation_count"],
        "caught_collisions": [c["type"] for c in collisions] + [c["type"] for c in rf_hits],
    }
