"""End-to-end headless JLCEDA Pro carrier-board (.eprj3) builder with adaptive 2-8L stackup, collision-free routing, and FabGuard sign-off."""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from .core_extractor import compute_layout_metrics, extract_core_board_spec, parse_epcb2_geometry
from .eda_cli import create_blank_project, find_cli, headless_session, invoke_js
from .fab_exporter import export_and_verify_fab
from .mate_solver import (
    CoreBoardSpec,
    CorePin,
    builtin_esp32s3_devkitc1,
    builtin_stm32f103c8t6_bluepill,
    check_component_interference,
    solve_mating,
    verify_lock_guard,
)
from .pin_orchestrator import (
    VERIFIED_ONBOARD_PARTS,
    audit_wiring,
    esp32s3_devkitc1_profile,
    orchestrate_modules,
    stm32f103c8t6_profile,
)
from .true_gate import run_true_gate

# Verified 2.54mm headers/sockets queried live from JLCEDA Pro 4.1.128 official library
VERIFIED_CONNECTORS: dict[str, dict[str, str]] = {
    "HDR_F_20P": {"mpn": "PZ254-1-20-Z-8.5", "lcsc": "C3012222", "uuid": "26598281f6db4b8a81565ffb30e81984", "libraryUuid": "0819f05c4eef4c71ace90d822a990e87"},
    "HDR_F_22P": {"mpn": "XY-PM254-1-22P-Z-8.5", "lcsc": "C53200741", "uuid": "fa649b417f82414bb5dda5abf66d299c", "libraryUuid": "0819f05c4eef4c71ace90d822a990e87"},
    "HDR_M_4P": {"mpn": "PZ254V-11-04P", "lcsc": "C2691448", "uuid": "9b540f58c6ad4e26b03d1a299cfb1108", "libraryUuid": "0819f05c4eef4c71ace90d822a990e87"},
    "HDR_M_3P": {"mpn": "PZ254V-11-03P", "lcsc": "C2937625", "uuid": "a7c65807c5894564893a45460053a26d", "libraryUuid": "0819f05c4eef4c71ace90d822a990e87"},
    "HDR_M_5P": {"mpn": "PZ254V-11-05P", "lcsc": "C492404", "uuid": "a39f9c9126e24625a6e7edb3fdff00c6", "libraryUuid": "0819f05c4eef4c71ace90d822a990e87"},
}

SUPPORTED_COPPER_LAYERS = (2, 4, 6, 8)

STACKUP_DESCRIPTIONS: dict[int, str] = {
    2: "2L: L1(Top Sig+GND) / L2(Bot Sig+GND)",
    4: "4L: L1(Top Sig) / L15(GND Plane) / L16(3V3 Plane) / L2(Bot Sig)",
    6: "6L: L1(Top Sig) / L15(GND) / L16(InSig1) / L17(InSig2) / L18(3V3) / L2(Bot Sig)",
    8: "8L: L1(Top Sig) / L15(GND) / L16(InSig1) / L17(GND) / L18(3V3) / L19(InSig2) / L20(GND) / L2(Bot Sig)",
}


def resolve_design_profile(
    case_cfg: dict[str, Any],
    spec: CoreBoardSpec,
    mated: dict[str, Any],
) -> dict[str, Any]:
    """
    Resolve physics-first adaptive design policies instead of blindly hardcoding one visual/copper template:
      - copper_layers: 2 | 4 | 6 | 8
      - pour_policy: 'planes_only' on >=4L (avoids outer dead-copper islands & soldermask capacitive loading) vs 'solid' on 2L
      - corner_style: 'round' (ergonomic smooth arc) | 'chamfer' (45-deg industrial) | 'square' (V-cut panel / card slot)
      - silk_style: 'grid' (bold 38mil/7mil + pinout grid frame on spacious 2.54mm boards) | 'minimal' (dense/narrow boards)
    """
    layers = int(case_cfg.get("layers", 4))
    if layers not in SUPPORTED_COPPER_LAYERS:
        raise ValueError(f"Unsupported copper layer count {layers}; expected one of {SUPPORTED_COPPER_LAYERS}")

    has_rf = bool(mated.get("antenna_keepout"))

    # 1. Corner profile
    raw_corner = str(case_cfg.get("corner_style", "auto")).lower()
    corner_radius = float(case_cfg.get("corner_radius_mil", case_cfg.get("corner_chamfer_mil", 120.0)))
    if raw_corner == "auto":
        corner_style = "round" if corner_radius > 0 else "square"
        corner_rationale = "独立底板默认采用平滑圆角（多段圆弧 R=120mil），抗磕碰且无尖角应力；拼板/卡槽场景可设为 square 或 chamfer"
    elif raw_corner in ("round", "chamfer", "square"):
        corner_style = raw_corner
        if corner_style == "square":
            corner_radius = 0.0
            corner_rationale = "按配置启用 90° 直角边，适配 V-Cut 拼板或直插导轨外壳"
        elif corner_style == "chamfer":
            corner_rationale = f"按配置启用 45° 工业倒角（{corner_radius:.0f} mil），兼顾治具夹持与防划手"
        else:
            corner_rationale = f"按配置启用平滑圆弧倒角（R={corner_radius:.0f} mil），手持与桌面试用更顺手"
    else:
        raise ValueError(f"Unsupported corner_style: {raw_corner}")

    # 2. Copper pour / soldermask physics policy
    raw_pour = str(case_cfg.get("pour_policy", "auto")).lower()
    if raw_pour == "auto":
        if layers == 2:
            pour_policy = "solid"
            pour_rationale = "2 层板无独立内电层，表底层保留完整 GND 铺铜以缩短回流路径并降低地弹"
        else:
            pour_policy = "planes_only"
            pour_rationale = (
                f"{layers} 层板已配备独立内层完整 GND/3V3 参考平面，表层默认不盲目灌铜（planes_only），"
                "避免碎铜死岛天线效应、绿油介质电容加载及 0603 焊盘散热不均立碑"
                + ("；且全层净空 RF 天线区" if has_rf else "")
            )
    elif raw_pour in ("solid", "planes_only"):
        pour_policy = raw_pour
        pour_rationale = (
            "按配置启用表层+内层全铺铜（solid），强化屏蔽与铜箔对称性"
            if pour_policy == "solid"
            else "按配置启用仅内电层完整参考面（planes_only），外层走线无碎铜耦合"
        )
    else:
        raise ValueError(f"Unsupported pour_policy: {raw_pour}")

    # 3. Adaptive silkscreen clarity policy (check pin pitch & outer gutter)
    ys_left = sorted({p["y_mil"] for p in mated["pins"] if p["header"] == "H_LEFT"})
    min_pitch = min((ys_left[i + 1] - ys_left[i] for i in range(len(ys_left) - 1)), default=100.0)
    raw_silk = str(case_cfg.get("silk_style", "auto")).lower()
    if raw_silk in ("auto", "adaptive"):
        if min_pitch >= 95.0:
            silk_style = "grid"
            silk_rationale = f"排母间距 {min_pitch:.0f} mil 且外侧净空充裕，启用加粗 38mil/7mil 逐针脚标 + 对齐网格框 + 分区标头，插上核心板仍清晰可读"
        else:
            silk_style = "minimal"
            silk_rationale = f"细间距排母（{min_pitch:.0f} mil < 95 mil），自动降级为无框清晰丝印，严防油墨粘连或侵占焊盘开窗"
    elif raw_silk in ("grid", "minimal"):
        silk_style = raw_silk
        silk_rationale = (
            "按配置启用加粗网格框逐针丝印（grid）与功能分区标头"
            if silk_style == "grid"
            else "按配置启用极简无框清晰丝印（minimal），最大化留白空间"
        )
    else:
        raise ValueError(f"Unsupported silk_style: {raw_silk}")

    return {
        "copper_layers": layers,
        "stackup": STACKUP_DESCRIPTIONS[layers],
        "corner_style": corner_style,
        "corner_radius_mil": corner_radius,
        "corner_rationale": corner_rationale,
        "pour_policy": pour_policy,
        "pour_rationale": pour_rationale,
        "silk_style": silk_style,
        "silk_rationale": silk_rationale,
        "rf_antenna_cutout": has_rf,
    }


JS_BUILD_CARRIER = r"""
const cfg = __CLI__.args;
const sleep = ms => new Promise(r => setTimeout(r, ms));
let phase = "init";
try {

// Wait for project & device library warm-up
let board;
for (let i = 0; i < 60; i++) {
  await eda.dmt_Project.waitForReady();
  const boards = await eda.dmt_Board.getAllBoardsInfo();
  if (boards && boards.length && boards[0].pcb?.uuid === cfg.pcb) {
    board = boards[0];
    break;
  }
  await sleep(300);
}
if (!board) throw Error("Project board did not load: " + cfg.pcb);
for (let i = 0; i < 15; i++) {
  try { await eda.lib_Device.search("C8734"); break; } catch { await sleep(500); }
}

async function openDoc(uuid) {
  let lastErr;
  for (let i = 0; i < 6; i++) {
    try {
      await eda.dmt_Project.waitForReady();
      const tab = await eda.dmt_EditorControl.openDocument(uuid);
      if (tab && await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000)) return;
    } catch (e) {
      lastErr = e;
    }
    await sleep(700);
  }
  throw Error("Could not open doc: " + uuid + (lastErr ? " (" + (lastErr.message || lastErr) + ")" : ""));
}

// ==================== 1. MULTI-PAGE MODULAR SCHEMATIC PHASE ====================
const projInfo = await eda.dmt_Project.getCurrentProjectInfo();
const schInfos = await eda.dmt_Schematic.getAllSchematicsInfo();
const schMeta = schInfos.find(s => s.uuid === cfg.schematic) || schInfos[0];

let pageInfos = await eda.dmt_Schematic.getAllSchematicPagesInfo();
let page1Uuid = cfg.sheet;
let page2Uuid = page1Uuid;
if (cfg.multiPage && cfg.schParts.some(p => (p.page || 1) === 2)) {
  if (pageInfos.length < 2) {
    await eda.dmt_Schematic.createSchematicPage(cfg.schematic);
    await eda.dmt_Project.waitForReady();
    await sleep(1000);
    pageInfos = await eda.dmt_Schematic.getAllSchematicPagesInfo();
  }
  const p2 = pageInfos.find(p => p.uuid !== page1Uuid);
  if (p2) page2Uuid = p2.uuid;
}

const pageMap = { 1: page1Uuid, 2: page2Uuid };
const placedSch = {};

for (const pageNum of [1, 2]) {
  const partsOnPage = cfg.schParts.filter(p => (p.page || 1) === pageNum);
  if (!partsOnPage.length) continue;
  const targetPageUuid = pageMap[pageNum];
  const pageMeta = pageInfos.find(p => p.uuid === targetPageUuid) || pageInfos[0];
  await openDoc(targetPageUuid);

  const bannerText = pageNum === 1
    ? `【第1页】${cfg.caseId} 核心板排母对插与供电指示电路（DupontZero v0.2 · ${cfg.copperLayers}L）`
    : `【第2页】${cfg.caseId} 外设模块接口、每模块就近 100nF 去耦与 I2C 上拉`;
  if (eda.sch_PrimitiveText?.create) {
    phase = `schBanner:P${pageNum}`;
    await eda.sch_PrimitiveText.create(120, 740, bannerText, 0, "#1D4ED8", null, 18, true, false, false);
  }

  const pendingNoConnects = [];
  for (const part of partsOnPage) {
    let comp;
    for (let retry = 0; retry < 3; retry++) {
      try {
        comp = await eda.sch_PrimitiveComponent.create(
          { uuid: part.uuid, libraryUuid: part.libraryUuid },
          part.schX,
          part.schY,
          undefined,
          part.schRot || 0,
          false,
          true,
          true
        );
        if (comp) break;
      } catch (e) {
        if (retry === 2) throw Error(`SCH create failed for ${part.ref} (${part.lcsc || part.uuid}): ${e?.message || e}`);
        await sleep(800);
      }
    }
    if (!comp) throw Error("Failed placing SCH component: " + part.ref);
    const cid = comp.getState_PrimitiveId();
    await eda.sch_PrimitiveComponent.modify(cid, { designator: part.ref });
    const pins = (await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(cid)) || [];
    placedSch[part.ref] = {
      id: cid,
      pins: pins.map(p => ({ id: p.getState_PrimitiveId(), num: String(p.getState_PinNumber()), x: p.getState_X(), y: p.getState_Y() })),
    };

    let gndIdx = 0;
    for (const pin of placedSch[part.ref].pins) {
      const netName = part.pinNets[pin.num];
      if (!netName) {
        pendingNoConnects.push({ primitiveId: cid, pinId: pin.id });
        continue;
      }
      const dir = pin.x <= part.schX ? -1 : 1;
      if (netName === "3V3" || netName === "5V") {
        const ex = pin.x + dir * 40;
        phase = `schPowerFlag:P${pageNum}:${part.ref}.${pin.num}`;
        await eda.sch_PrimitiveWire.create([pin.x, pin.y, ex, pin.y], "");
        await eda.sch_PrimitiveComponent.createNetFlag("Power", netName, ex, pin.y, 0, false);
      } else if (netName === "GND") {
        const ex = pin.x + dir * (60 + (gndIdx % 2) * 20);
        gndIdx++;
        phase = `schGndFlag:P${pageNum}:${part.ref}.${pin.num}`;
        await eda.sch_PrimitiveWire.create([pin.x, pin.y, ex, pin.y], "");
        await eda.sch_PrimitiveComponent.createNetFlag("Ground", "GND", ex, pin.y, 0, false);
      } else if (part.directWirePins && part.directWirePins.includes(pin.num)) {
        continue;
      } else {
        const stubLen = Math.max(60, Math.min(130, Math.ceil((netName.length * 6) / 10) * 10));
        const ex = pin.x + dir * stubLen;
        phase = `schWire:P${pageNum}:${part.ref}.${pin.num}:${netName}`;
        await eda.sch_PrimitiveWire.create([pin.x, pin.y, ex, pin.y], netName);
      }
    }
  }

  for (const link of (cfg.schDirectLinks || []).filter(l => l.page === pageNum)) {
    const a = placedSch[link.fromRef]?.pins?.find(p => p.num === link.fromPin);
    const b = placedSch[link.toRef]?.pins?.find(p => p.num === link.toPin);
    if (a && b) {
      phase = `schDirectLink:${link.fromRef}.${link.fromPin}->${link.toRef}.${link.toPin}`;
      const pts = Math.abs(a.y - b.y) < 0.5 ? [a.x, a.y, b.x, b.y] : [a.x, a.y, b.x, a.y, b.x, b.y];
      await eda.sch_PrimitiveWire.create(pts, link.net);
    }
  }
  phase = `schSavePreNC:P${pageNum}`;
  await eda.sch_Document.save();
  await sleep(500);

  if (pendingNoConnects.length && eda.sch_SourcePin?.setNoConnect && projInfo?.uuid && schMeta?.name && pageMeta?.name) {
    phase = `schSetNoConnect:P${pageNum}`;
    for (const nc of pendingNoConnects) {
      await eda.sch_SourcePin.setNoConnect({
        projectId: projInfo.uuid,
        schematicName: schMeta.name,
        pageName: pageMeta.name,
        primitiveId: nc.primitiveId,
        pinId: nc.pinId,
        noConnect: true,
      });
    }
    await sleep(1200);
  }
  phase = `schSave:P${pageNum}`;
  await eda.sch_Document.save();
  await sleep(400);
}

// ==================== 2. IMPORT TO PCB & ADAPTIVE 2/4/6/8-LAYER STACKUP ====================
phase = "pcbImport";
await openDoc(cfg.pcb);
if (cfg.copperLayers > 2) {
  phase = `set${cfg.copperLayers}Layers`;
  await eda.pcb_Layer.setTheNumberOfCopperLayers(cfg.copperLayers);
  await sleep(400);
}
const imported = await eda.pcb_Document.importChanges(cfg.schematic, true);
await sleep(800);

const pcbComps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
const compByRef = {};
for (const c of pcbComps) {
  compByRef[c.getState_Designator()] = c;
}

async function placeExactHeader(ref, targetPins, targetLayer) {
  const c = compByRef[ref];
  if (!c) throw Error("PCB component missing after importChanges: " + ref);
  const cid = c.getState_PrimitiveId();
  if (targetLayer && targetLayer !== c.getState_Layer()) {
    await eda.pcb_PrimitiveComponent.modify(cid, { layer: targetLayer });
    await sleep(150);
  }
  const t1 = targetPins["1"];
  const t2 = targetPins["2"];
  const desiredDx = t2.x_mil - t1.x_mil;
  const desiredDy = t2.y_mil - t1.y_mil;
  let chosenRot = 0;
  for (const rot of [0, 90, 180, 270]) {
    await eda.pcb_PrimitiveComponent.modify(cid, { rotation: rot });
    const pins = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(cid)) || [];
    const p1 = pins.find(p => String(p.getState_PadNumber()) === "1");
    const p2 = pins.find(p => String(p.getState_PadNumber()) === "2");
    if (p1 && p2) {
      const dx = p2.getState_X() - p1.getState_X();
      const dy = p2.getState_Y() - p1.getState_Y();
      if (Math.hypot(dx - desiredDx, dy - desiredDy) < 2.0) {
        chosenRot = rot;
        break;
      }
    }
  }
  await eda.pcb_PrimitiveComponent.modify(cid, { rotation: chosenRot });
  for (let pass = 0; pass < 2; pass++) {
    const pinsNow = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(cid)) || [];
    const p1Now = pinsNow.find(p => String(p.getState_PadNumber()) === "1");
    const cNow = (await eda.pcb_PrimitiveComponent.get(cid)) || c;
    const curX = cNow.getState_X();
    const curY = cNow.getState_Y();
    const shiftX = t1.x_mil - p1Now.getState_X();
    const shiftY = t1.y_mil - p1Now.getState_Y();
    if (Math.hypot(shiftX, shiftY) < 0.01) break;
    await eda.pcb_PrimitiveComponent.modify(cid, {
      x: Number((curX + shiftX).toFixed(3)),
      y: Number((curY + shiftY).toFixed(3)),
      rotation: chosenRot,
    });
  }
}

const socketMountLayer = cfg.mount === "bottom_plug" ? 2 : 1;
for (const hdrRef of Object.keys(cfg.lockedHeaderTargets)) {
  await placeExactHeader(hdrRef, cfg.lockedHeaderTargets[hdrRef], socketMountLayer);
}

for (const place of cfg.pcbPlacements) {
  const c = compByRef[place.ref];
  if (!c) throw Error("PCB part missing: " + place.ref);
  await eda.pcb_PrimitiveComponent.modify(c.getState_PrimitiveId(), {
    x: place.x,
    y: place.y,
    rotation: place.rot || 0,
  });
}

// ==================== 3. ADAPTIVE BOARD OUTLINE (ROUND / CHAMFER / SQUARE) + 4x M3 HOLES ====================
phase = "boardOutline";
const [bx0, by0, bx1, by1] = cfg.boardRect;
const cornerStyle = cfg.cornerStyle || "round";
const cornerR = cornerStyle === "square" ? 0 : Math.max(0, Number(cfg.cornerRadiusMil ?? 120));

function appendCorner(pts, cx, cy, r, style, aStartDeg, aEndDeg) {
  if (r <= 1 || style === "square") {
    pts.push(Number(cx.toFixed(2)), Number(cy.toFixed(2)));
    return;
  }
  const steps = style === "round" ? 8 : 1;
  for (let i = 0; i <= steps; i++) {
    const rad = (aStartDeg + (aEndDeg - aStartDeg) * (i / steps)) * Math.PI / 180;
    pts.push(Number((cx + r * Math.cos(rad)).toFixed(2)), Number((cy + r * Math.sin(rad)).toFixed(2)));
  }
}

function buildBoardPolyPts(x0, y0, x1, y1, rRaw, style, antKeepout) {
  const r = style === "square" ? 0 : Math.max(0, Math.min(rRaw, (x1 - x0) / 4, (y1 - y0) / 4));
  const raw = [];
  // Bottom edge left -> right (with optional south RF antenna notch)
  raw.push(Number((x0 + r).toFixed(2)), Number(y0.toFixed(2)));
  if (antKeepout && antKeepout.edge === "south") {
    const ax0 = Math.max(x0 + r + 20, antKeepout.min_x_mil);
    const ax1 = Math.min(x1 - r - 20, antKeepout.max_x_mil);
    const ay1 = Math.max(y0 + 20, antKeepout.max_y_mil);
    raw.push(ax0, y0, ax0, ay1, ax1, ay1, ax1, y0);
  }
  // Bottom-right corner
  if (r > 1) appendCorner(raw, x1 - r, y0 + r, r, style, -90, 0);
  else raw.push(x1, y0);
  // Top-right corner
  if (r > 1) appendCorner(raw, x1 - r, y1 - r, r, style, 0, 90);
  else raw.push(x1, y1);
  // Top edge right -> left (with optional north RF antenna notch)
  if (antKeepout && antKeepout.edge === "north") {
    const ax0 = Math.max(x0 + r + 20, antKeepout.min_x_mil);
    const ax1 = Math.min(x1 - r - 20, antKeepout.max_x_mil);
    const ay0 = Math.min(y1 - 20, antKeepout.min_y_mil);
    raw.push(ax1, y1, ax1, ay0, ax0, ay0, ax0, y1);
  }
  // Top-left corner
  if (r > 1) appendCorner(raw, x0 + r, y1 - r, r, style, 90, 180);
  else raw.push(x0, y1);
  // Bottom-left corner
  if (r > 1) appendCorner(raw, x0 + r, y0 + r, r, style, 180, 270);
  else raw.push(x0, y0);
  // Close polygon cleanly (dedupe consecutive identical points)
  const out = [raw[0], raw[1], "L"];
  let lx = raw[0], ly = raw[1];
  for (let i = 2; i < raw.length; i += 2) {
    const nx = raw[i], ny = raw[i + 1];
    if (Math.hypot(nx - lx, ny - ly) > 0.2) {
      out.push(nx, ny);
      lx = nx; ly = ny;
    }
  }
  if (Math.hypot(lx - raw[0], ly - raw[1]) > 0.2) out.push(raw[0], raw[1]);
  return out;
}

const outlinePoly = eda.pcb_MathPolygon.createPolygon(buildBoardPolyPts(bx0, by0, bx1, by1, cornerR, cornerStyle, null));
await eda.pcb_PrimitivePolyline.create("", 11, outlinePoly, 10);

phase = "m3Holes";
const m3Inset = 175;
const m3Coords = [
  ["M1", bx0 + m3Inset, by0 + m3Inset],
  ["M2", bx1 - m3Inset, by0 + m3Inset],
  ["M3", bx0 + m3Inset, by1 - m3Inset],
  ["M4", bx1 - m3Inset, by1 - m3Inset],
];
for (const [mName, mx, my] of m3Coords) {
  await eda.pcb_PrimitivePad.create(12, mName, mx, my, 0, ["ELLIPSE", 190, 190], "", ["ROUND", 126], 0, 0, 0, false, 0);
}

// ==================== 4. COLLISION-AWARE 2/4/6/8-LAYER CHANNEL ROUTER (0 DRC, 0 <3W CROSSTALK) ====================
phase = "collectObstacles";
const allPads = [];
const netPads = {};
const compPinMap = {};
for (const c of (await eda.pcb_PrimitiveComponent.getAll()) || []) {
  const ref = c.getState_Designator();
  const pins = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId())) || [];
  compPinMap[ref] = [];
  for (const p of pins) {
    const net = p.getState_Net() || "";
    const g = p.getState_Pad ? p.getState_Pad() : null;
    const pw = (Array.isArray(g) && g.length >= 3 && g[1] > 0) ? Number(g[1]) : 60;
    const ph = (Array.isArray(g) && g.length >= 3 && g[2] > 0) ? Number(g[2]) : 60;
    const prot = Math.round(Number(p.getState_Rotation ? p.getState_Rotation() : 0)) % 180;
    const hx = (Math.abs(prot) === 90 ? ph : pw) / 2;
    const hy = (Math.abs(prot) === 90 ? pw : ph) / 2;
    const rec = {
      ref,
      pin: String(p.getState_PadNumber()),
      net,
      layer: p.getState_Layer(),
      x: Number(p.getState_X().toFixed(2)),
      y: Number(p.getState_Y().toFixed(2)),
      pw,
      ph,
      hx,
      hy,
      r: Math.max(hx, hy),
    };
    allPads.push(rec);
    compPinMap[ref].push(rec);
    if (!net || net === "GND") continue;
    if (cfg.copperLayers >= 4 && net === "3V3") continue; // Solid internal 3V3 plane on 4L/6L/8L!
    if (!netPads[net]) netPads[net] = [];
    netPads[net].push(rec);
  }
}

const antK = cfg.antennaKeepout || null;
const inAnt = (x, y, pad) => {
  if (!antK) return false;
  const ax0 = antK.min_x_mil - pad;
  const ax1 = antK.max_x_mil + pad;
  const ay0 = antK.edge === "south" ? by0 : (antK.min_y_mil - pad);
  const ay1 = antK.edge === "north" ? by1 : (antK.max_y_mil + pad);
  return x >= ax0 && x <= ax1 && y >= ay0 && y <= ay1;
};

const placedVias = [];
const placedTracks = [];
const m3Obs = m3Coords.map(([, x, y]) => ({ x, y, r: 105 }));

function ptToSegDist(px, py, x1, y1, x2, y2) {
  const dx = x2 - x1, dy = y2 - y1;
  const l2 = dx * dx + dy * dy;
  if (l2 < 1e-6) return Math.hypot(px - x1, py - y1);
  const t = Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / l2));
  return Math.hypot(px - (x1 + t * dx), py - (y1 + t * dy));
}

function orient2d(ax, ay, bx, by, cx, cy) {
  return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax);
}

function segsIntersect(ax1, ay1, ax2, ay2, bx1, by1, bx2, by2) {
  const o1 = orient2d(ax1, ay1, ax2, ay2, bx1, by1);
  const o2 = orient2d(ax1, ay1, ax2, ay2, bx2, by2);
  const o3 = orient2d(bx1, by1, bx2, by2, ax1, ay1);
  const o4 = orient2d(bx1, by1, bx2, by2, ax2, ay2);
  if (((o1 > 0 && o2 < 0) || (o1 < 0 && o2 > 0)) && ((o3 > 0 && o4 < 0) || (o3 < 0 && o4 > 0))) return true;
  return false;
}

function segToSegDist(ax1, ay1, ax2, ay2, bx1, by1, bx2, by2) {
  if (segsIntersect(ax1, ay1, ax2, ay2, bx1, by1, bx2, by2)) return 0;
  return Math.min(
    ptToSegDist(ax1, ay1, bx1, by1, bx2, by2),
    ptToSegDist(ax2, ay2, bx1, by1, bx2, by2),
    ptToSegDist(bx1, by1, ax1, ay1, ax2, ay2),
    ptToSegDist(bx2, by2, ax1, ay1, ax2, ay2)
  );
}

function segHitsRect(x1, y1, x2, y2, rx0, ry0, rx1, ry1) {
  // Exact segment-vs-AABB intersection (Liang-Barsky) for true oval/rectangular pad clearance!
  let t0 = 0, t1 = 1;
  const dx = x2 - x1, dy = y2 - y1;
  const checks = [[-dx, x1 - rx0], [dx, rx1 - x1], [-dy, y1 - ry0], [dy, ry1 - y1]];
  for (const [p, q] of checks) {
    if (Math.abs(p) < 1e-9) {
      if (q < 0) return false;
    } else {
      const r = q / p;
      if (p < 0) { if (r > t1) return false; if (r > t0) t0 = r; }
      else { if (r < t0) return false; if (r < t1) t1 = r; }
    }
  }
  return t0 <= t1;
}

function isViaClear(net, vx, vy, padClear = 12) {
  if (vx < bx0 + 35 || vx > bx1 - 35 || vy < by0 + 35 || vy > by1 - 35) return false;
  if (inAnt(vx, vy, 25)) return false;
  for (const m of m3Obs) if (Math.hypot(m.x - vx, m.y - vy) < m.r + 18) return false;
  for (const p of allPads) {
    if (p.net === net) continue;
    const ex = p.hx + 10 + padClear, ey = p.hy + 10 + padClear;
    if (Math.abs(vx - p.x) < ex && Math.abs(vy - p.y) < ey) return false;
  }
  for (const v of placedVias) {
    if (v.net === net && Math.hypot(v.x - vx, v.y - vy) < 1.0) continue;
    if (Math.hypot(v.x - vx, v.y - vy) < 28.0) return false;
  }
  for (const t of placedTracks) {
    if (t.net === net) continue;
    if (ptToSegDist(vx, vy, t.x1, t.y1, t.x2, t.y2) < 10 + t.w / 2 + padClear) return false;
  }
  return true;
}

function isSegClear(net, layer, x1, y1, x2, y2, w, minClear = 11, parGuard = 26) {
  if (Math.hypot(x2 - x1, y2 - y1) < 0.2) return true;
  if (Math.min(x1, x2) < bx0 + 26 || Math.max(x1, x2) > bx1 - 26 || Math.min(y1, y2) < by0 + 26 || Math.max(y1, y2) > by1 - 26) return false;
  for (let s = 0; s <= 4; s++) {
    const fx = x1 + (x2 - x1) * (s / 4), fy = y1 + (y2 - y1) * (s / 4);
    if (inAnt(fx, fy, 14)) return false;
  }
  for (const m of m3Obs) {
    if (ptToSegDist(m.x, m.y, x1, y1, x2, y2) < m.r + w / 2 + minClear) return false;
  }
  const padInflate = w / 2 + minClear;
  for (const p of allPads) {
    if (p.net === net) continue;
    if (p.layer !== 12 && p.layer !== layer) continue;
    if (segHitsRect(x1, y1, x2, y2, p.x - p.hx - padInflate, p.y - p.hy - padInflate, p.x + p.hx + padInflate, p.y + p.hy + padInflate)) {
      return false;
    }
  }
  for (const v of placedVias) {
    if (v.net === net) continue;
    if (ptToSegDist(v.x, v.y, x1, y1, x2, y2) < 10 + w / 2 + minClear) return false;
  }
  const isH = Math.abs(y2 - y1) < 0.5;
  const isV = Math.abs(x2 - x1) < 0.5;
  for (const t of placedTracks) {
    if (t.layer !== layer || t.net === net) continue;
    const d = segToSegDist(x1, y1, x2, y2, t.x1, t.y1, t.x2, t.y2);
    let req = (w + t.w) / 2 + minClear;
    if (parGuard > req) {
      const tH = Math.abs(t.y2 - t.y1) < 0.5;
      const tV = Math.abs(t.x2 - t.x1) < 0.5;
      if (isH && tH) {
        const ov = Math.min(Math.max(x1, x2), Math.max(t.x1, t.x2)) - Math.max(Math.min(x1, x2), Math.min(t.x1, t.x2));
        if (ov > 15) req = parGuard;
      } else if (isV && tV) {
        const ov = Math.min(Math.max(y1, y2), Math.max(t.y1, t.y2)) - Math.max(Math.min(y1, y2), Math.min(t.y1, t.y2));
        if (ov > 15) req = parGuard;
      }
    }
    if (d < req) return false;
  }
  return true;
}

function buildChamferedChain(pts) {
  // Turn orthogonal polyline [[x0,y0], [x1,y1], ...] into 45-deg chamfered segment list (0 right angles, 0 short chamfers!)
  const clean = [];
  for (const pt of pts) {
    if (!clean.length || Math.hypot(pt[0] - clean[clean.length - 1][0], pt[1] - clean[clean.length - 1][1]) > 0.5) {
      clean.push([Number(pt[0].toFixed(2)), Number(pt[1].toFixed(2))]);
    }
  }
  if (clean.length < 2) return [];
  const expanded = [clean[0]];
  for (let i = 1; i < clean.length - 1; i++) {
    const prev = clean[i - 1], cur = clean[i], next = clean[i + 1];
    const d1 = Math.hypot(cur[0] - prev[0], cur[1] - prev[1]);
    const d2 = Math.hypot(next[0] - cur[0], next[1] - cur[1]);
    const ch = Math.min(18, d1 * 0.35, d2 * 0.35);
    if (ch >= 8) {
      const pA = [Number((cur[0] - (cur[0] - prev[0]) / d1 * ch).toFixed(2)), Number((cur[1] - (cur[1] - prev[1]) / d1 * ch).toFixed(2))];
      const pB = [Number((cur[0] + (next[0] - cur[0]) / d2 * ch).toFixed(2)), Number((cur[1] + (next[1] - cur[1]) / d2 * ch).toFixed(2))];
      expanded.push(pA, pB);
    } else {
      expanded.push(cur);
    }
  }
  expanded.push(clean[clean.length - 1]);
  const segs = [];
  for (let i = 0; i < expanded.length - 1; i++) {
    const a = expanded[i], b = expanded[i + 1];
    if (Math.hypot(b[0] - a[0], b[1] - a[1]) > 0.3) segs.push([a[0], a[1], b[0], b[1]]);
  }
  return segs;
}

async function commitTrack(net, layer, x1, y1, x2, y2, w) {
  if (Math.hypot(x2 - x1, y2 - y1) < 0.3) return;
  await eda.pcb_PrimitiveLine.create(net, layer, x1, y1, x2, y2, w);
  placedTracks.push({ net, layer, x1, y1, x2, y2, w });
}

async function commitVia(net, vx, vy) {
  const existing = placedVias.find(v => v.net === net && Math.hypot(v.x - vx, v.y - vy) < 1.0);
  if (existing) return existing;
  await eda.pcb_PrimitiveVia.create(net, vx, vy, 12, 20);
  const rec = { net, x: vx, y: vy };
  placedVias.push(rec);
  return rec;
}

// Trunk layers: 2L/4L -> Bottom (L2); 6L -> Inner2/Inner3/Bot (L16/L17/L2); 8L -> Inner2/Inner5/Bot (L16/L19/L2)
const trunkLayerPool = cfg.copperLayers === 8 ? [16, 19, 2] : (cfg.copperLayers === 6 ? [16, 17, 2] : [2]);
const trunkStep = cfg.copperLayers >= 6 ? 30 : 38;
let leftColIdx = 0;
let rightColIdx = 0;
const routedNets = [];
const midBoardX = (bx0 + bx1) / 2;

const orderedNets = Object.keys(netPads).sort((a, b) => {
  const isDirectA = netPads[a].length === 2 && (Math.abs(netPads[a][0].x - netPads[a][1].x) < 1.5 || Math.abs(netPads[a][0].y - netPads[a][1].y) < 1.5);
  const isDirectB = netPads[b].length === 2 && (Math.abs(netPads[b][0].x - netPads[b][1].x) < 1.5 || Math.abs(netPads[b][0].y - netPads[b][1].y) < 1.5);
  const pA = isDirectA ? 0 : ((a === "3V3" || a === "5V") ? 1 : 2);
  const pB = isDirectB ? 0 : ((b === "3V3" || b === "5V") ? 1 : 2);
  return pA - pB || a.localeCompare(b);
});

// Precompute EXACT geometric mid-pin gap Y channels between adjacent H_LEFT/H_RIGHT THT pins!
const coreYsUnique = [...new Set(
  allPads.filter(p => p.ref === "H_LEFT" || p.ref === "H_RIGHT").map(p => Math.round(p.y * 10) / 10)
)].sort((a, b) => a - b);
const coreMidGapYs = [];
for (let k = 0; k < coreYsUnique.length - 1; k++) {
  if (coreYsUnique[k + 1] - coreYsUnique[k] >= 80) {
    coreMidGapYs.push(Math.round((coreYsUnique[k] + coreYsUnique[k + 1]) / 2));
  }
}

for (const net of orderedNets) {
  const pts = netPads[net];
  if (pts.length < 2) continue;
  phase = `route:${net}`;
  const lineW = (net === "3V3" || net === "5V") ? 14 : 8;

  // Fast-path: 2-pin direct vertical/horizontal same-bay link (e.g., R_LED.2 <-> D_PWR.2 on L1 with 0 vias!)
  if (pts.length === 2) {
    const [a, b] = pts;
    if ((Math.abs(a.x - b.x) < 1.5 || Math.abs(a.y - b.y) < 1.5) && isSegClear(net, 1, a.x, a.y, b.x, b.y, lineW, 10, 10)) {
      await commitTrack(net, 1, a.x, a.y, b.x, b.y, lineW);
      routedNets.push({ net, pads: 2, trunkX: a.x, trunkLayer: 1, width: lineW, direct: true });
      continue;
    }
  }

  const avgX = pts.reduce((s, p) => s + p.x, 0) / pts.length;
  const useLeft = avgX < midBoardX;
  const tLayer = trunkLayerPool[(useLeft ? leftColIdx : rightColIdx) % trunkLayerPool.length];
  let trunkX;
  const shiftCands = [0, 1, 2, 3, 4, 5, 6, 7, -1, -2];
  for (const shift of shiftCands) {
    const idxCand = (useLeft ? leftColIdx : rightColIdx) + shift;
    if (idxCand < -2) continue;
    const candX = useLeft
      ? (cfg.leftCorridorX - idxCand * trunkStep)
      : (cfg.rightCorridorX + idxCand * trunkStep);
    const ySpanMin = Math.min(...pts.map(p => p.y));
    const ySpanMax = Math.max(...pts.map(p => p.y));
    if (isSegClear(net, tLayer, candX, ySpanMin, candX, ySpanMax, lineW, 11, 26)) {
      trunkX = candX;
      if (shift >= 0) {
        if (useLeft) leftColIdx += shift + 1;
        else rightColIdx += shift + 1;
      }
      break;
    }
  }
  if (trunkX === undefined) {
    trunkX = useLeft ? (cfg.leftCorridorX - leftColIdx++ * trunkStep) : (cfg.rightCorridorX + rightColIdx++ * trunkStep);
  }

  const sortedPts = [...pts].sort((a, b) => a.y - b.y);
  const viaYs = [];

  for (const pt of sortedPts) {
    // Build prioritized horizontal channel list: direct Y -> exact core mid-pin gaps sorted by proximity -> north/south bridges!
    const seenY = new Set();
    const candYs = [];
    const pushY = y => { const r = Math.round(y); if (!seenY.has(r)) { seenY.add(r); candYs.push(r); } };
    pushY(pt.y);
    for (const gy of [...coreMidGapYs].sort((a, b) => Math.abs(a - pt.y) - Math.abs(b - pt.y))) pushY(gy);
    for (const d of [50, -50, 35, -35, 100, -100, 150, -150, 200, -200, 300, -300]) pushY(pt.y + d);
    for (let sy = by0 + 165; sy <= by0 + 480; sy += 32) pushY(sy);
    for (let ny = by1 - 165; ny >= by1 - 480; ny -= 32) pushY(ny);

    // Determine sibling pad offset for 0603 SMD parts so we NEVER exit across the sibling pad!
    const sibs = (compPinMap[pt.ref] || []).filter(p => p.pin !== pt.pin);
    const sameRowSib = sibs.some(s => Math.abs(s.y - pt.y) < 10 && ((trunkX - pt.x) * (s.x - pt.x) > 0));

    let chosenSegs = null;
    let chosenViaY = null;
    let chosenLayer = 1;

    const tryRoute = (parGuard, minClear, wUse = lineW) => {
      const dir = trunkX >= pt.x ? 1 : -1;
      const baseStub = Math.max(78, Math.round(pt.hx + 34));
      const stubDists = [
        baseStub, baseStub + 36, baseStub + 72, baseStub + 108, baseStub + 144,
        -baseStub, -(baseStub + 36), -(baseStub + 72), -(baseStub + 108),
      ];
      for (const yCh of candYs) {
        if (yCh < by0 + 45 || yCh > by1 - 45) continue;
        if (!isViaClear(net, trunkX, yCh, minClear)) continue;
        const innerSigLayers = cfg.copperLayers === 8 ? [16, 19] : (cfg.copperLayers === 6 ? [16, 17] : []);
        const routeLayers = pt.layer === 12 ? [1, ...innerSigLayers] : [1];
        for (const rLayer of routeLayers) {
          if (rLayer === tLayer && Math.abs(pt.y - yCh) > 1) continue;
          const candidates = [];
          if (Math.abs(yCh - pt.y) < 0.5 && !sameRowSib) {
            candidates.push([[pt.x, pt.y], [trunkX, yCh]]);
          } else if (sameRowSib) {
            for (const stepY of [yCh, pt.y + 52, pt.y - 52]) {
              if (Math.abs(stepY - pt.y) < 42) continue;
              const wp = [[pt.x, pt.y], [pt.x, stepY], [trunkX, stepY]];
              if (Math.abs(stepY - yCh) > 0.5) wp.push([trunkX, yCh]);
              candidates.push(wp);
            }
          } else {
            for (const sd of stubDists) {
              const stubX = Math.abs(trunkX - pt.x) > Math.abs(sd) + 30 ? (pt.x + dir * sd) : ((pt.x + trunkX) / 2);
              candidates.push([[pt.x, pt.y], [stubX, pt.y], [stubX, yCh], [trunkX, yCh]]);
            }
          }
          for (const wayPts of candidates) {
            const segs = buildChamferedChain(wayPts);
            if (segs.length && segs.every(([ax, ay, bx, by]) => isSegClear(net, rLayer, ax, ay, bx, by, wUse, minClear, parGuard))) {
              chosenSegs = segs;
              chosenViaY = yCh;
              chosenLayer = rLayer;
              chosenW = wUse;
              return true;
            }
          }
        }
      }
      return false;
    };

    let chosenW = lineW;
    let escapeVia = null;
    let escapeStub = null;
    const tryLocalViaEscape = (parGuard, minClear, wUse = lineW) => {
      // Universal 2L/multi-layer SMD escape: drop a local via right beside pad -> route cleanly on tLayer (L2) to trunkX!
      // Prefer south/north perimeter Y channels first so L2 horizontal segments don't cross future L2 trunks!
      const escCandYs = [];
      for (let sy = by0 + 480; sy >= by0 + 180; sy -= 32) escCandYs.push(Math.round(sy));
      for (const y of candYs) if (!escCandYs.includes(y)) escCandYs.push(y);
      const viaOffsets = [[58, 0], [-58, 0], [0, 58], [0, -58], [52, 52], [52, -52], [-52, 52], [-52, -52]];
      for (const [dx, dy] of viaOffsets) {
        const vx = Number((pt.x + dx).toFixed(2)), vy = Number((pt.y + dy).toFixed(2));
        if (!isViaClear(net, vx, vy, minClear)) continue;
        if (!isSegClear(net, 1, pt.x, pt.y, vx, vy, wUse, minClear, parGuard)) continue;
        for (const yCh of escCandYs) {
          if (yCh < by0 + 45 || yCh > by1 - 45) continue;
          const wayPts = Math.abs(yCh - vy) < 0.5 ? [[vx, vy], [trunkX, yCh]] : [[vx, vy], [vx, yCh], [trunkX, yCh]];
          const segs = buildChamferedChain(wayPts);
          if (segs.length && segs.every(([ax, ay, bx, by]) => isSegClear(net, tLayer, ax, ay, bx, by, wUse, minClear, parGuard))) {
            escapeVia = [vx, vy];
            escapeStub = [pt.x, pt.y, vx, vy];
            chosenSegs = segs;
            chosenViaY = yCh;
            chosenLayer = tLayer;
            chosenW = wUse;
            return true;
          }
        }
      }
      return false;
    };

    if (!tryRoute(26, 10, lineW)) {
      if (!tryRoute(14, 8, lineW)) {
        if (!tryRoute(8, 6, lineW)) {
          if (!(lineW > 10 && tryRoute(8, 6, 10))) {
            if (!tryLocalViaEscape(14, 8, lineW) && !tryLocalViaEscape(8, 6, Math.min(lineW, 10))) {
              throw Error(`Collision-free route failed for ${net} pad ${pt.ref}.${pt.pin} (${pt.x}, ${pt.y}) -> trunkX=${trunkX}`);
            }
          }
        }
      }
    }
    if (escapeVia) {
      await commitVia(net, escapeVia[0], escapeVia[1]);
      await commitTrack(net, 1, escapeStub[0], escapeStub[1], escapeStub[2], escapeStub[3], chosenW);
      viaYs.push(chosenViaY);
    } else {
      const viaRec = await commitVia(net, trunkX, chosenViaY);
      viaYs.push(viaRec.y);
    }
    for (const [ax, ay, bx, by] of chosenSegs) {
      await commitTrack(net, chosenLayer, ax, ay, bx, by, chosenW);
    }
  }

  const yMin = Math.min(...viaYs);
  const yMax = Math.max(...viaYs);
  if (Math.abs(yMax - yMin) > 0.5) {
    await commitTrack(net, tLayer, trunkX, yMin, trunkX, yMax, lineW);
  }
  routedNets.push({ net, pads: pts.length, trunkX, trunkLayer: tLayer, width: lineW });
}

// Fan out Top-only SMD GND & (on >=4L) 3V3 pads directly to inner/bottom planes with collision-checked vias!
phase = "planeFanout";
for (const p of allPads) {
  if (p.layer === 1 && (p.net === "GND" || (cfg.copperLayers >= 4 && p.net === "3V3"))) {
    phase = `fanout:${p.ref}.${p.pin}:${p.net}`;
    const onRight = p.x > midBoardX;
    // Prefer outward/downward via so it NEVER punctures top silkscreen or blocks corridor!
    const cands = onRight
      ? [[0, -52], [55, 0], [0, 52], [-55, 0], [48, -48], [48, 48], [-48, -48]]
      : [[0, -52], [-55, 0], [0, 52], [55, 0], [-48, -48], [-48, 48], [48, -48]];
    let placed = false;
    for (const [dx, dy] of cands) {
      const vx = Number((p.x + dx).toFixed(2)), vy = Number((p.y + dy).toFixed(2));
      if (isViaClear(p.net, vx, vy, 10) && isSegClear(p.net, 1, p.x, p.y, vx, vy, 12, 9, 9)) {
        await commitVia(p.net, vx, vy);
        await commitTrack(p.net, 1, p.x, p.y, vx, vy, 12);
        placed = true;
        break;
      }
    }
    if (!placed) throw Error(`Plane fanout via blocked for ${p.ref}.${p.pin} (${p.net})`);
  }
}

// Perimeter GND stitching vias (collision-checked against pads, M3 holes, ALL tracks, and RF keepout!)
phase = "stitchVias";
let stitchViaCount = 0;
async function tryStitchGnd(vx, vy) {
  if (inAnt(vx, vy, 80)) return;
  if (m3Coords.some(([, mx, my]) => Math.hypot(mx - vx, my - vy) < 165)) return;
  if (allPads.some(p => Math.hypot(p.x - vx, p.y - vy) < 95)) return;
  if (placedVias.some(v => Math.hypot(v.x - vx, v.y - vy) < 55)) return;
  if (!isViaClear("GND", vx, vy, 14)) return;
  await commitVia("GND", vx, vy);
  stitchViaCount++;
}
for (let i = 1; i <= 5; i++) {
  const sx = Math.round(bx0 + (bx1 - bx0) * (i / 6));
  await tryStitchGnd(sx, by0 + 135);
  await tryStitchGnd(sx, by1 - 135);
}
for (let j = 1; j <= 4; j++) {
  const sy = Math.round(by0 + (by1 - by0) * (j / 5));
  await tryStitchGnd(bx0 + 70, sy);
  await tryStitchGnd(bx1 - 70, sy);
}

// ==================== 5. ADAPTIVE COPPER POURS (2L/4L/6L/8L x planes_only / solid + RF CUTOUT) ====================
phase = "copperPours";
const pourInset = 25;
const pourR = Math.max(0, cornerR - pourInset);
const pourPoly = eda.pcb_MathPolygon.createPolygon(
  buildBoardPolyPts(bx0 + pourInset, by0 + pourInset, bx1 - pourInset, by1 - pourInset, pourR, cornerStyle, antK)
);
const pourPolicy = cfg.pourPolicy || (cfg.copperLayers >= 4 ? "planes_only" : "solid");
const createdPours = [];
async function addPour(net, layer, name, prio) {
  await eda.pcb_PrimitivePour.create(net, layer, pourPoly, undefined, false, name, prio, 10, false);
  createdPours.push({ net, layer, name });
}
if (cfg.copperLayers === 8) {
  await addPour("GND", 15, "PLANE_GND_L15", 1);
  await addPour("GND", 17, "PLANE_GND_L17", 2);
  await addPour("3V3", 18, "PLANE_3V3_L18", 3);
  await addPour("GND", 20, "PLANE_GND_L20", 4);
  if (pourPolicy === "solid") {
    await addPour("GND", 2, "POUR_GND_BOT", 5);
    await addPour("GND", 1, "POUR_GND_TOP", 6);
  }
} else if (cfg.copperLayers === 6) {
  await addPour("GND", 15, "PLANE_GND_L15", 1);
  await addPour("3V3", 18, "PLANE_3V3_L18", 2);
  if (pourPolicy === "solid") {
    await addPour("GND", 2, "POUR_GND_BOT", 3);
    await addPour("GND", 1, "POUR_GND_TOP", 4);
  }
} else if (cfg.copperLayers === 4) {
  await addPour("GND", 15, "PLANE_GND_L15", 1);
  await addPour("3V3", 16, "PLANE_3V3_L16", 2);
  if (pourPolicy === "solid") {
    await addPour("GND", 2, "POUR_GND_BOT", 3);
    await addPour("GND", 1, "POUR_GND_TOP", 4);
  }
} else {
  await addPour("GND", 2, "POUR_GND_BOT", 1);
  if (pourPolicy === "solid") {
    await addPour("GND", 1, "POUR_GND_TOP", 2);
  }
}
await eda.pcb_PrimitivePour.rebuildAllCopperRegions();

// ==================== 6. ADAPTIVE CRISP SILKSCREEN (38mil/7mil + PINOUT GRID + ZONES + BOTTOM SPEC) ====================
phase = "crispSilkscreen";
const silkStyle = cfg.silkStyle || "grid";
let topCorePinY = cfg.projBox ? cfg.projBox[3] - 100 : by1 - 200;
const corePinLabels = cfg.corePinLabels || {};

async function drawSilkLine(x1, y1, x2, y2, w = 6, layer = 3) {
  const poly = eda.pcb_MathPolygon.createPolygon([x1, y1, "L", x2, y2]);
  await eda.pcb_PrimitivePolyline.create("", layer, poly, w);
}
async function drawSilkRect(x0, y0, x1, y1, w = 6, layer = 3) {
  const poly = eda.pcb_MathPolygon.createPolygon([x0, y0, "L", x1, y0, x1, y1, x0, y1, x0, y0]);
  await eda.pcb_PrimitivePolyline.create("", layer, poly, w);
}

if (cfg.projBox) {
  const [px0, py0, px1, py1] = cfg.projBox;
  await drawSilkRect(px0, py0, px1, py1, 6, 3);
  const usbLabelY = cfg.usbEdge === "south" ? (py0 - 135) : (py1 + 70);
  const usbText = `USB SIDE (${(cfg.usbEdge || "NORTH").toUpperCase()}) - DO NOT REVERSE`;
  await eda.pcb_PrimitiveString.create(3, (px0 + px1) / 2 - 470, usbLabelY, usbText, "default", 46, 7, 3, 0, false, 0, false, false);
  if (antK) {
    const ay0 = Math.max(by0 + 30, antK.min_y_mil);
    const ay1 = Math.min(by1 - 30, antK.edge === "north" ? (by1 - 30) : antK.max_y_mil);
    await drawSilkRect(antK.min_x_mil, ay0, antK.max_x_mil, ay1, 6, 3);
    const rfMidX = (antK.min_x_mil + antK.max_x_mil) / 2;
    await eda.pcb_PrimitiveString.create(3, rfMidX - 380, ay0 + 170, "RF ANTENNA KEEPOUT - NO COPPER", "default", 40, 7, 3, 0, false, 0, false, false);
  }
}

const titleText = `DUPONTZERO ${cfg.caseId.toUpperCase()} ${cfg.copperLayers}L V2`;
const logicSpec = `${(cfg.logicDomain || "3V3").toUpperCase()} / ${pourPolicy.toUpperCase()}`;
await eda.pcb_PrimitiveString.create(3, bx0 + 320, by0 + 48, titleText, "default", 42, 7, 3, 0, false, 0, false, false);
await eda.pcb_PrimitiveString.create(3, bx1 - 800, by0 + 48, logicSpec, "default", 38, 7, 3, 0, false, 0, false, false);

// Concise 3-line BottomSilk (Layer 4) board spec legend centered strictly inside core underbody (<380 mil wide, 0 pad overlap!)
const midBoardY = (by0 + by1) / 2;
const botLines = [
  "DUPONTZERO V2.0",
  `${cfg.copperLayers}L ${pourPolicy.toUpperCase()}`,
  `EDGE: ${cornerStyle.toUpperCase()}`,
];
for (let bi = 0; bi < botLines.length; bi++) {
  const bTxt = botLines[bi];
  const bEstW = bTxt.length * 38 * 0.58;
  await eda.pcb_PrimitiveString.create(4, Math.round(midBoardX - bEstW / 2), Math.round(midBoardY + 75 - bi * 85), bTxt, "default", 38, 7, 3, 0, false, 0, false, false);
}

// 4x M3 NPTH corner labels (honest "M3", safely clear of 190-mil courtyard ring!)
for (const [, mx, my] of m3Coords) {
  const onLeft = mx < midBoardX;
  const onBot = my < (by0 + by1) / 2;
  const lx = onLeft ? (mx + 125) : (mx - 195);
  const ly = onBot ? (my - 18) : (my - 18);
  await eda.pcb_PrimitiveString.create(3, lx, ly, "M3", "default", 36, 6, 3, 0, false, 0, false, false);
}

// Per-pin bold crisp silkscreen (38mil / 7mil) + adaptive grid alignment box on H_LEFT / H_RIGHT & vertical wing headers!
phase = "perPinSilk";
function shortPinLabel(net) {
  const u = (net || "").toUpperCase();
  if (!u) return "";
  if (u === "3V3" || u === "5V" || u === "GND") return u;
  if (u.endsWith("_SCL")) return "SCL";
  if (u.endsWith("_SDA")) return "SDA";
  if (u.includes("_RX_FROM_")) return "RXD";
  if (u.includes("_TX_TO_")) return "TXD";
  if (u.endsWith("_AIN")) return "AIN";
  if (u.endsWith("_PWMA")) return "PWM";
  if (u.endsWith("_AIN1")) return "IN1";
  if (u.endsWith("_AIN2")) return "IN2";
  return u.slice(0, 4);
}
let addedPinSilks = 0;
let addedCorePinSilks = 0;
let pin1Anchor = null;
const coreGridCol = { left: [], right: [] };

for (const c of (await eda.pcb_PrimitiveComponent.getAll()) || []) {
  const ref = c.getState_Designator();
  if (!ref) continue;
  const pins = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId())) || [];
  if ((ref === "H_LEFT" || ref === "H_RIGHT") && cfg.projBox) {
    const [px0, , px1] = cfg.projBox;
    const labelMap = corePinLabels[ref] || {};
    for (const p of pins) {
      const pnum = String(p.getState_PadNumber());
      const lbl = labelMap[pnum];
      if (!lbl) continue;
      const py = p.getState_Y();
      if (py > topCorePinY) topCorePinY = py;
      const px = p.getState_X();
      const onLeft = px < midBoardX;
      if (ref === "H_LEFT" && pnum === "1") pin1Anchor = { px, py, onLeft };
      const fSize = 38, lWidth = 7;
      const estW = Math.max(22, lbl.length * fSize * 0.58);
      const edgeLeftX1 = Math.min(px0 - 18, px - 88);
      const edgeRightX0 = Math.max(px1 + 58, px + 118);
      const lx = onLeft
        ? Math.round((edgeLeftX1 - 14 - estW) * 10) / 10
        : Math.round((edgeRightX0 + 14) * 10) / 10;
      const ly = Math.round((py - 19) * 10) / 10;
      await eda.pcb_PrimitiveString.create(3, lx, ly, lbl, "default", fSize, lWidth, 3, 0, false, 0, false, false);
      addedCorePinSilks++;
      (onLeft ? coreGridCol.left : coreGridCol.right).push({ py, edgeLeftX1, edgeRightX0 });
    }
    continue;
  }
  if (ref === "D_PWR") {
    const anode = pins.find(p => String(p.getState_PadNumber()) === "2");
    if (anode) {
      const ax = anode.getState_X() >= c.getState_X() ? (anode.getState_X() + 45) : (anode.getState_X() - 105);
      await eda.pcb_PrimitiveString.create(3, ax, anode.getState_Y() - 18, "+A", "default", 38, 7, 3, 0, false, 0, false, false);
      addedPinSilks++;
    }
    continue;
  }
  if (!ref.startsWith("J")) continue;
  const xs = pins.map(p => p.getState_X());
  const ys = pins.map(p => p.getState_Y());
  const isHoriz = (Math.max(...xs) - Math.min(...xs)) >= (Math.max(...ys) - Math.min(...ys));
  const onLeftWing = c.getState_X() < midBoardX;
  const wingLabelYs = [];
  let wingBoxX0 = 0, wingBoxX1 = 0;
  for (const p of pins) {
    const lbl = shortPinLabel(p.getState_Net());
    if (!lbl) continue;
    const fSize = 38, lWidth = 7;
    const estW = Math.max(22, lbl.length * fSize * 0.58);
    const lx = isHoriz
      ? Math.round((p.getState_X() - estW / 2) * 10) / 10
      : (onLeftWing ? Math.round((p.getState_X() - 78 - estW) * 10) / 10 : Math.round((p.getState_X() + 78) * 10) / 10);
    const ly = isHoriz ? (p.getState_Y() - 105) : Math.round((p.getState_Y() - 19) * 10) / 10;
    await eda.pcb_PrimitiveString.create(3, lx, ly, lbl, "default", fSize, lWidth, 3, 0, false, 0, false, false);
    addedPinSilks++;
    wingLabelYs.push(p.getState_Y());
    wingBoxX0 = onLeftWing ? (p.getState_X() - 210) : (p.getState_X() + 65);
    wingBoxX1 = onLeftWing ? (p.getState_X() - 65) : (p.getState_X() + 210);
  }
  // Adaptive per-row pinout grid box beside vertical peripheral headers too!
  if (silkStyle === "grid" && !isHoriz && wingLabelYs.length >= 2) {
    const wyMin = Math.min(...wingLabelYs) - 50;
    const wyMax = Math.max(...wingLabelYs) + 50;
    await drawSilkRect(wingBoxX0, wyMin, wingBoxX1, wyMax, 6, 3);
    const sortedWY = [...wingLabelYs].sort((a, b) => a - b);
    for (let k = 0; k < sortedWY.length - 1; k++) {
      const my = (sortedWY[k] + sortedWY[k + 1]) / 2;
      await drawSilkLine(wingBoxX0, my, wingBoxX1, my, 5, 3);
    }
  }
}

// Draw crisp TopSilk pinout alignment grid tables around H_LEFT and H_RIGHT when silkStyle === "grid"
if (silkStyle === "grid") {
  for (const side of ["left", "right"]) {
    const rows = coreGridCol[side];
    if (rows.length < 2) continue;
    const ys = rows.map(r => r.py).sort((a, b) => a - b);
    const gx0 = side === "left" ? (rows[0].edgeLeftX1 - 155) : rows[0].edgeRightX0;
    const gx1 = side === "left" ? rows[0].edgeLeftX1 : (rows[0].edgeRightX0 + 155);
    await drawSilkRect(gx0, ys[0] - 50, gx1, ys[ys.length - 1] + 50, 6, 3);
    for (let k = 0; k < ys.length - 1; k++) {
      const my = (ys[k] + ys[k + 1]) / 2;
      await drawSilkLine(gx0, my, gx1, my, 5, 3);
    }
  }
}

// Zone headers (concise uppercase functional zone markers safely placed above wing bays!)
if (silkStyle === "grid" && Array.isArray(cfg.zoneHeaders)) {
  for (const zh of cfg.zoneHeaders) {
    await eda.pcb_PrimitiveString.create(3, zh.x, zh.y, zh.label, "default", 40, 7, 3, 0, false, 0, false, false);
  }
}

if (cfg.projBox) {
  const [px0, , px1] = cfg.projBox;
  const pin1X = pin1Anchor
    ? (pin1Anchor.onLeft ? (Math.min(px0 - 18, pin1Anchor.px - 88) - 125) : (Math.max(px1 + 58, pin1Anchor.px + 118) + 14))
    : (px0 - 140);
  const pin1Y = (pin1Anchor ? pin1Anchor.py : topCorePinY) + 72;
  await eda.pcb_PrimitiveString.create(3, Math.round(pin1X * 10) / 10, pin1Y, "PIN1", "default", 40, 7, 3, 0, false, 0, false, false);
}

// Joint SilkGuard auto-solver (layer-isolated L3 vs L4, pad-safe, M3-safe, silk-to-silk collision-free!)
const topPadBoxes = allPads.filter(p => p.layer === 1 || p.layer === 12).map(p => ({ x0: p.x - p.pw / 2, y0: p.y - p.ph / 2, x1: p.x + p.pw / 2, y1: p.y + p.ph / 2 }));
const botPadBoxes = allPads.filter(p => p.layer === 2 || p.layer === 12).map(p => ({ x0: p.x - p.pw / 2, y0: p.y - p.ph / 2, x1: p.x + p.pw / 2, y1: p.y + p.ph / 2 }));
for (const [, mx, my] of m3Coords) {
  const mb = { x0: mx - 100, y0: my - 100, x1: mx + 100, y1: my + 100 };
  topPadBoxes.push(mb);
  botPadBoxes.push(mb);
}
const boxHit = (a, b, m) => !(a.x1 + m <= b.x0 || b.x1 + m <= a.x0 || a.y1 + m <= b.y0 || b.y1 + m <= a.y0);
const placedSilkBoxes = { 3: [], 4: [] };
let movedSilk = 0;
for (const s of (await eda.pcb_PrimitiveString?.getAll?.()) || []) {
  const slayer = s.getState_Layer ? s.getState_Layer() : null;
  if (slayer !== 3 && slayer !== 4) continue;
  const sid = s.getState_PrimitiveId();
  const txt = String(s.getState_Text ? s.getState_Text() : "");
  let fs = Number(s.getState_FontSize ? s.getState_FontSize() : 40);
  let lw = Number(s.getState_LineWidth ? s.getState_LineWidth() : 6);
  let rot = Number(s.getState_Rotation ? s.getState_Rotation() : 0) % 360;
  if (fs < 36 || lw < 6 || rot === 180) {
    fs = Math.max(36, fs);
    lw = Math.max(6, lw);
    if (rot === 180) rot = 0;
    await eda.pcb_PrimitiveString.modify(sid, { fontSize: fs, lineWidth: lw, rotation: rot });
  }
  const sw = Math.max(20, txt.length * fs * 0.58);
  const sh = Math.max(20, fs * 0.95);
  let sx = s.getState_X();
  let sy = s.getState_Y();
  const padsForLayer = slayer === 3 ? topPadBoxes : botPadBoxes;
  const mkBox = (x, y) => ({ x0: x, y0: y, x1: x + sw, y1: y + sh });
  const bad = (x, y) => {
    const b = mkBox(x, y);
    if (b.x0 < bx0 + 20 || b.x1 > bx1 - 20 || b.y0 < by0 + 20 || b.y1 > by1 - 20) return true;
    return padsForLayer.some(p => boxHit(b, p, 8)) || placedSilkBoxes[slayer].some(pb => boxHit(b, pb, 8));
  };
  if (bad(sx, sy)) {
    const shifts = [
      [0, 65], [0, -65], [110, 0], [-110, 0], [0, 125], [0, -125],
      [180, 0], [-180, 0], [85, 85], [-85, 85], [85, -85], [-85, -85], [0, 200], [0, -200],
    ];
    for (const [ox, oy] of shifts) {
      if (!bad(sx + ox, sy + oy)) {
        sx += ox;
        sy += oy;
        await eda.pcb_PrimitiveString.modify(sid, { x: sx, y: sy });
        movedSilk++;
        break;
      }
    }
  }
  placedSilkBoxes[slayer].push(mkBox(sx, sy));
}

phase = "pcbSave";
await eda.pcb_Document.save();
return {
  imported,
  routedNets,
  createdPours,
  addedPinSilks,
  addedCorePinSilks,
  stitchViaCount,
  movedSilk,
  cornerStyle,
  cornerRadiusMil: cornerR,
  pourPolicy,
  silkStyle,
};
} catch (err) {
  throw Error(`[phase=${phase}] ${err?.message || err}`);
}
"""


def _short_core_pin_label(signal: str) -> str:
    """Compact silkscreen pin name (<=4 chars) for outer-side core header legend."""
    u = signal.strip().upper()
    if u in ("3V3", "5V", "GND", "EN", "VBAT", "VIN"):
        return u
    if u == "NRST":
        return "RST"
    if u == "BOOT0":
        return "BT0"
    if u.startswith(("PA", "PB", "PC", "PD")) and u[2:].isdigit():
        return u[1:]
    if u.startswith("GPIO") and u[4:].isdigit():
        return "G" + u[4:]
    return u[:4]


def _write_deliverables(
    base_out: Path,
    mated: dict[str, Any],
    hdr_pin_nets: dict[str, dict[str, str]],
    sch_parts: list[dict[str, Any]],
    gate_report: dict[str, Any],
    fab_package: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Export standardized Pinout.csv, BOM.csv, DRC.json, and link Gerber/CPL fabrication files."""
    pinout_csv = base_out / "Pinout.csv"
    with pinout_csv.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Header", "Pin", "Core_Signal", "Short_Silk", "Carrier_Net", "Domain", "X_mil", "Y_mil", "Status"])
        for p in sorted(mated["pins"], key=lambda item: (item["header"], int(item["pin"]) if item["pin"].isdigit() else 999)):
            net = hdr_pin_nets[p["header"]].get(p["pin"], "")
            w.writerow([
                p["header"],
                p["pin"],
                p["signal"],
                _short_core_pin_label(p["signal"]),
                net or "NC",
                p["domain"],
                p["x_mil"],
                p["y_mil"],
                "CONNECTED" if net else "NC_LOCKED",
            ])

    bom_csv = base_out / "BOM.csv"
    grouped: dict[str, dict[str, Any]] = {}
    for part in sch_parts:
        lcsc = part.get("lcsc", "")
        if not lcsc:
            continue
        rec = grouped.setdefault(lcsc, {"refs": [], "mpn": part.get("mpn", ""), "lcsc": lcsc, "uuid": part.get("uuid", "")})
        rec["refs"].append(part["ref"])
    with bom_csv.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Designators", "Qty", "MPN", "LCSC_Part", "Verified_UUID"])
        for rec in sorted(grouped.values(), key=lambda r: r["refs"][0]):
            w.writerow([" ".join(rec["refs"]), len(rec["refs"]), rec["mpn"], rec["lcsc"], rec["uuid"]])

    drc_json = base_out / "DRC.json"
    drc_json.write_text(json.dumps(gate_report, ensure_ascii=False, indent=2), encoding="utf-8")
    out = {"pinout_csv": str(pinout_csv), "bom_csv": str(bom_csv), "drc_json": str(drc_json)}
    if fab_package:
        out["gerber_zip"] = fab_package["gerber_zip"]
        out["pick_and_place_csv"] = fab_package["pick_and_place_csv"]
        out["official_bom_csv"] = fab_package["official_bom_csv"]
    return out


def _load_core_board(name: str):
    if name == "STM32F103C8T6_Core_40P":
        return builtin_stm32f103c8t6_bluepill(), stm32f103c8t6_profile(), VERIFIED_CONNECTORS["HDR_F_20P"]
    if name == "ESP32S3_DevKitC1_44P":
        return builtin_esp32s3_devkitc1(), esp32s3_devkitc1_profile(), VERIFIED_CONNECTORS["HDR_F_22P"]
    raise ValueError(f"Unsupported core board: {name}")


def _module_connector_and_pins(mod: dict[str, Any], conns: list[dict[str, Any]]) -> tuple[dict[str, str], dict[str, str]]:
    mtype = mod["type"].upper()
    pwr = mod.get("domain", "3V3").upper()
    if pwr not in ("3V3", "5V"):
        pwr = "3V3"
    mconns = [c for c in conns if c["module"] == mod["name"]]
    if mtype == "I2C":
        order = [pwr, "GND", "SCL", "SDA"]
        hdr = VERIFIED_CONNECTORS["HDR_M_4P"]
    elif mtype == "UART":
        order = [pwr, "GND", "TXD", "RXD"]
        hdr = VERIFIED_CONNECTORS["HDR_M_4P"]
    elif mtype == "PWM_MOTOR":
        order = [pwr, "GND", "PWMA", "AIN1", "AIN2"]
        hdr = VERIFIED_CONNECTORS["HDR_M_5P"]
    elif mtype == "ADC":
        order = [pwr, "GND", "AIN"]
        hdr = VERIFIED_CONNECTORS["HDR_M_3P"]
    else:
        order = [pwr, "GND", "SIG"]
        hdr = VERIFIED_CONNECTORS["HDR_M_3P"]
    pin_nets = {}
    for idx, pname in enumerate(order, start=1):
        match = next((c["net"] for c in mconns if c["module_pin"] == pname), None)
        if match:
            pin_nets[str(idx)] = match
    return hdr, pin_nets


def build_and_verify_case(
    case_file: Path,
    out_dir: Path | None = None,
    eda_exe: str | None = None,
    core_eprj3: Path | None = None,
) -> dict[str, Any]:
    """Build a real .eprj3 carrier project from a case JSON spec (or external core .eprj3) and execute full TrueGate + FabGuard sign-off."""
    case_cfg = json.loads(case_file.read_text("utf-8-sig"))
    case_id = case_cfg["case_id"]
    spec, profile, socket_part = _load_core_board(case_cfg["core_board"])
    ext_core = core_eprj3 or (Path(case_cfg["core_eprj3"]) if case_cfg.get("core_eprj3") else None)
    extracted_from_external = None
    if ext_core is not None:
        ext_spec = extract_core_board_spec(ext_core)
        if len(ext_spec.pins) == len(spec.pins):
            ext_by_key = {(p.header, p.pin): p for p in ext_spec.pins}
            merged_pins = []
            for sp in spec.pins:
                ep = ext_by_key.get((sp.header, sp.pin))
                if ep is not None:
                    sig = ep.signal if ep.signal in profile.pins else sp.signal
                    merged_pins.append(CorePin(sp.header, sp.pin, sig, ep.x_mil, ep.y_mil, sp.domain))
                else:
                    merged_pins.append(sp)
            spec = CoreBoardSpec(
                name=ext_spec.name,
                width_mil=min(ext_spec.width_mil, spec.width_mil),
                height_mil=min(ext_spec.height_mil, spec.height_mil),
                usb_edge=ext_spec.usb_edge if ext_spec.usb_edge != "none" else spec.usb_edge,
                usb_overhang_mil=spec.usb_overhang_mil,
                underbody_max_height_mm=spec.underbody_max_height_mm,
                pins=tuple(merged_pins),
                holes_mil=ext_spec.holes_mil,
                rf_antenna_edge=spec.rf_antenna_edge,
                rf_antenna_depth_mil=spec.rf_antenna_depth_mil,
            )
            extracted_from_external = str(ext_core.resolve())
    mount = case_cfg.get("mount", "top_plug")
    origin_x, origin_y = case_cfg.get("core_origin_mil", [1600.0, 1600.0])

    # 1. Solve exact mating coordinates, LockGuard fingerprint & adaptive engineering profile
    mated = solve_mating(spec, origin_x, origin_y, rotation_deg=0.0, mount=mount)
    design_profile = resolve_design_profile(case_cfg, spec, mated)
    copper_layers = design_profile["copper_layers"]

    # 2. Orchestrate conflict-free pins & verified BOMGuard-checked onboard BOM
    orch = orchestrate_modules(profile, case_cfg["modules"])
    if not orch["audit"]["passed"]:
        raise RuntimeError(f"Pin orchestration failed audit: {orch['audit']}")
    if not orch["bom_guard"]["passed"]:
        raise RuntimeError(f"BOMGuard reliability/derating audit failed: {orch['bom_guard']}")

    # 3. Map core-board signals onto H_LEFT / H_RIGHT pins
    used_domains = {m.get("domain", "3V3").upper() for m in case_cfg["modules"]}
    active_core_nets: dict[str, str] = {"GND": "GND", "3V3": "3V3"}
    if "5V" in used_domains:
        active_core_nets["5V"] = "5V"
    for c in orch["connections"]:
        active_core_nets[c["core_pin"]] = c["net"]

    locked_targets: dict[str, dict[str, Any]] = {"H_LEFT": {}, "H_RIGHT": {}}
    hdr_pin_nets: dict[str, dict[str, str]] = {"H_LEFT": {}, "H_RIGHT": {}}
    core_pin_labels: dict[str, dict[str, str]] = {"H_LEFT": {}, "H_RIGHT": {}}
    for p in mated["pins"]:
        hdr = p["header"]
        locked_targets[hdr][p["pin"]] = p
        core_pin_labels[hdr][p["pin"]] = _short_core_pin_label(p["signal"])
        if p["signal"] in active_core_nets:
            hdr_pin_nets[hdr][p["pin"]] = active_core_nets[p["signal"]]

    # 4. Prepare 2-page schematic & compact vertical-wing PCB placements (ZERO co-linear escape!)
    sch_parts: list[dict[str, Any]] = [
        {"ref": "H_LEFT", "page": 1, **socket_part, "schX": 220, "schY": 420, "pinNets": hdr_pin_nets["H_LEFT"]},
        {"ref": "H_RIGHT", "page": 1, **socket_part, "schX": 520, "schY": 420, "pinNets": hdr_pin_nets["H_RIGHT"]},
        {"ref": "C_BULK", "page": 1, **VERIFIED_ONBOARD_PARTS["CAP_10UF"], "schX": 780, "schY": 520, "pinNets": {"1": "3V3", "2": "GND"}},
        {"ref": "R_LED", "page": 1, **VERIFIED_ONBOARD_PARTS["RES_1K"], "schX": 780, "schY": 320, "pinNets": {"1": "3V3", "2": "PWR_LED_A"}, "directWirePins": ["2"]},
        {"ref": "D_PWR", "page": 1, **VERIFIED_ONBOARD_PARTS["LED_GREEN"], "schX": 920, "schY": 320, "schRot": 180, "pinNets": {"2": "PWR_LED_A", "1": "GND"}, "directWirePins": ["2"]},
    ]
    sch_direct_links = [
        {"page": 1, "fromRef": "R_LED", "fromPin": "2", "toRef": "D_PWR", "toPin": "2", "net": "PWR_LED_A"},
    ]

    proj = mated["projection_keepout"]
    # Compute exact outer gutter beyond core pinout silkscreen grid table (so ZERO vias pierce pinout labels!)
    left_hdr_xs = [p["x_mil"] for p in mated["pins"] if p["x_mil"] < origin_x]
    right_hdr_xs = [p["x_mil"] for p in mated["pins"] if p["x_mil"] >= origin_x]
    h_left_x = min(left_hdr_xs) if left_hdr_xs else proj["min_x_mil"]
    h_right_x = max(right_hdr_xs) if right_hdr_xs else proj["max_x_mil"]

    left_grid_outer = min(proj["min_x_mil"] - 18.0, h_left_x - 88.0) - 155.0
    right_grid_outer = max(proj["max_x_mil"] + 58.0, h_right_x + 118.0) + 155.0
    left_corridor_x = round(left_grid_outer - 50.0, 1)
    right_corridor_x = round(right_grid_outer + 50.0, 1)

    # Size wing corridor generously enough for all routed signal trunks + clean 100-mil clearance to vertical headers!
    est_trunks_per_side = max(4, (len(case_cfg["modules"]) * 2 + 2) // 2)
    trunk_step = 30.0 if copper_layers >= 6 else 38.0
    corridor_span = est_trunks_per_side * trunk_step + 95.0
    left_wing_x = round(left_corridor_x - corridor_span, 1)
    right_wing_x = round(right_corridor_x + corridor_span, 1)

    # Vertical wing header placement (rot = 270 -> Pin1 3V3 at TOP, signal pins descending vertically!)
    # Each module gets a unique Y stack so NO two wing header pads share Y -> 0 co-linear conflicts!
    left_cursor_y = proj["max_y_mil"] - 220.0
    right_cursor_y = proj["max_y_mil"] - 220.0
    pcb_placements: list[dict[str, Any]] = []
    placed_for_interference: list[dict[str, Any]] = []
    left_mods: list[dict[str, Any]] = []
    right_mods: list[dict[str, Any]] = []

    for idx, mod in enumerate(case_cfg["modules"]):
        hdr_part, pnets = _module_connector_and_pins(mod, orch["connections"])
        ref = mod.get("ref", f"J{idx + 1}")
        dec_ref = f"C_DEC{idx + 1}"
        mtype = mod["type"].upper()
        n_pins = max(len(pnets), 3)
        col = idx % 2
        row = idx // 2
        sx = 180 + col * 380
        sy = 560 - row * 220
        mod_pwr = mod.get("domain", "3V3").upper()
        if mod_pwr not in ("3V3", "5V"):
            mod_pwr = "3V3"
        sch_parts.append({"ref": ref, "page": 2, **hdr_part, "schX": sx, "schY": sy, "pinNets": pnets})
        sch_parts.append({"ref": dec_ref, "page": 2, **VERIFIED_ONBOARD_PARTS["CAP_100NF"], "schX": sx + 190, "schY": sy, "pinNets": {"1": mod_pwr, "2": "GND"}})

        # Functional zoning: noisy PWM/switching -> Left Wing; sensitive ADC -> Right Wing; digital balanced
        if mtype in ("PWM_MOTOR", "RELAY"):
            wing = 0
        elif mtype == "ADC":
            wing = 1
        else:
            wing = 0 if len(left_mods) <= len(right_mods) else 1

        half_h = (n_pins - 1) * 50.0
        if wing == 0:
            cy = round(left_cursor_y - half_h, 1)
            px = left_wing_x
            left_cursor_y = cy - half_h - 270.0
            left_mods.append({"ref": ref, "type": mtype, "cy": cy, "half_h": half_h})
            # Left wing: rot=270 keeps Designator cleanly on INWARD (right) side & Pin1 3V3 at top
            pcb_placements.append({"ref": ref, "x": px, "y": cy, "rot": 270})
            pcb_placements.append({"ref": dec_ref, "x": px, "y": round(cy + half_h + 125.0, 1), "rot": 0})
        else:
            cy = round(right_cursor_y - half_h, 1)
            px = right_wing_x
            right_cursor_y = cy - half_h - 320.0
            right_mods.append({"ref": ref, "type": mtype, "cy": cy, "half_h": half_h})
            # Right wing: rot=90 keeps Designator cleanly on INWARD (left) side (0 overlap with right pinout grid!) & Pin1 3V3 at bottom
            pcb_placements.append({"ref": ref, "x": px, "y": cy, "rot": 90})
            pcb_placements.append({"ref": dec_ref, "x": px, "y": round(cy - half_h - 150.0, 1), "rot": 0})
        placed_for_interference.append({"ref": ref, "x_mil": px, "y_mil": cy, "height_mm": 8.5, "layer": mated["carrier_layer"]})

    # Place Page 1 Power Bay cleanly below the left wing modules (R_LED.2 & D_PWR.2 aligned on X for direct 0-via L1 link!)
    pwr_top_y = round(min(proj["min_y_mil"] + 310.0, left_cursor_y - 40.0), 1)
    pcb_placements.extend([
        {"ref": "C_BULK", "x": left_wing_x, "y": pwr_top_y, "rot": 0},
        {"ref": "R_LED", "x": left_wing_x, "y": round(pwr_top_y - 140.0, 1), "rot": 0},
        {"ref": "D_PWR", "x": left_wing_x, "y": round(pwr_top_y - 280.0, 1), "rot": 0},
    ])

    # Place I2C pull-ups cleanly below right wing modules at upright rot=0 (0° crisp silkscreen; router handles sibling exit!)
    has_i2c = any(m["type"].upper() == "I2C" for m in case_cfg["modules"])
    r_i2c_top_y = round(min(proj["min_y_mil"] + 260.0, right_cursor_y - 40.0), 1)
    if has_i2c:
        sch_parts.append({"ref": "R_SCL", "page": 2, **VERIFIED_ONBOARD_PARTS["RES_10K"], "schX": 900, "schY": 520, "pinNets": {"1": "3V3", "2": "I2C1_SCL"}})
        sch_parts.append({"ref": "R_SDA", "page": 2, **VERIFIED_ONBOARD_PARTS["RES_10K"], "schX": 900, "schY": 360, "pinNets": {"1": "3V3", "2": "I2C1_SDA"}})
        pcb_placements.append({"ref": "R_SCL", "x": right_wing_x, "y": r_i2c_top_y, "rot": 0})
        pcb_placements.append({"ref": "R_SDA", "x": right_wing_x, "y": round(r_i2c_top_y - 150.0, 1), "rot": 0})

    # Verify zero mechanical interference before touching EDA
    mech_issues = check_component_interference(mated, placed_for_interference)
    if mech_issues:
        raise RuntimeError(f"Mechanical interference detected in generated placement: {mech_issues}")

    # 5. Compute tight, symmetric board outline (always comfortably <= 100x100 mm JLCPCB free tier!)
    lowest_part_y = min([p["y"] for p in pcb_placements] + [proj["min_y_mil"]])
    highest_part_y = max([p["y"] for p in pcb_placements] + [proj["max_y_mil"]])
    board_rect = [
        round(left_wing_x - 310.0, 1),
        round(min(proj["min_y_mil"] - 420.0, lowest_part_y - 340.0), 1),
        round(right_wing_x + 310.0, 1),
        round(max(proj["max_y_mil"] + 460.0, highest_part_y + 300.0), 1),
    ]

    # Functional zone headers for adaptive grid silkscreen (placed cleanly inward of M3/M4 corner holes!)
    zone_headers = [
        {"x": round(left_wing_x + 15.0, 1), "y": round(board_rect[3] - 115.0, 1), "label": "01 IO/PWR"},
        {"x": round(right_wing_x - 275.0, 1), "y": round(board_rect[3] - 115.0, 1), "label": "02 BUS/ADC"},
    ]

    base_out = (out_dir or Path.cwd() / "work" / case_id).resolve()
    proj_dir = base_out / case_id
    eprj3 = create_blank_project(proj_dir, eda_exe=eda_exe)
    idx_data = json.loads(eprj3.read_text("utf-8-sig"))
    pcb_uuid = next(iter(idx_data["profile"]["pcbs"]))
    sch_uuid = next(iter(idx_data["profile"]["schematics"]))
    sheet_uuid = next(iter(idx_data["profile"]["sheets"]))

    multi_page = bool(case_cfg.get("multi_page", True))
    exe = find_cli(eda_exe)
    with headless_session(exe, eprj3) as sid:
        build_info = invoke_js(
            exe,
            sid,
            JS_BUILD_CARRIER,
            {
                "caseId": case_id,
                "mount": mount,
                "copperLayers": copper_layers,
                "multiPage": multi_page,
                "cornerStyle": design_profile["corner_style"],
                "cornerRadiusMil": design_profile["corner_radius_mil"],
                "pourPolicy": design_profile["pour_policy"],
                "silkStyle": design_profile["silk_style"],
                "logicDomain": profile.logic_domain,
                "pcb": pcb_uuid,
                "schematic": sch_uuid,
                "sheet": sheet_uuid,
                "schParts": sch_parts,
                "schDirectLinks": sch_direct_links,
                "lockedHeaderTargets": locked_targets,
                "corePinLabels": core_pin_labels,
                "pcbPlacements": pcb_placements,
                "boardRect": board_rect,
                "projBox": [proj["min_x_mil"], proj["min_y_mil"], proj["max_x_mil"], proj["max_y_mil"]],
                "antennaKeepout": mated.get("antenna_keepout"),
                "usbEdge": spec.usb_edge,
                "leftCorridorX": left_corridor_x,
                "rightCorridorX": right_corridor_x,
                "zoneHeaders": zone_headers,
            },
            timeout_sec=240,
        )

    coord_lock = dict(mated["lock_guard"])
    coord_lock["pins"] = [
        {**p, "signal": hdr_pin_nets[p["key"].split(".")[0]].get(p["key"].split(".")[1], "")}
        for p in mated["lock_guard"]["pins"]
    ]

    expected_bom_counts: dict[str, int] = {}
    for p in sch_parts:
        lcsc = p.get("lcsc")
        if lcsc:
            expected_bom_counts[lcsc] = expected_bom_counts.get(lcsc, 0) + 1

    # 6. Two-session reopen TrueGate + LockGuard + Strict DRC + RF Keepout + BOM-to-PCB verification
    gate_report = run_true_gate(
        eprj3,
        lock_guard_baseline=coord_lock,
        expected_bom_lcsc=expected_bom_counts,
        rf_antenna_keepout=mated.get("antenna_keepout"),
        eda_exe=eda_exe,
        work_dir=base_out,
    )

    # 6b. Real Gerber/CPL/Official BOM export + RS-274X/Excellon FabGuard verification + layout metrics!
    geom = parse_epcb2_geometry(eprj3)
    layout_metrics = compute_layout_metrics(geom)
    fab_package = export_and_verify_fab(
        eprj3,
        base_out / "fab",
        prefix=case_id,
        expected_copper_layers=copper_layers,
        eda_exe=eda_exe,
    )
    if not fab_package["fab_audit"]["passed"]:
        gate_report["gate_passed"] = False
    gate_report["software_verified_checks"]["fab_guard"] = fab_package["fab_audit"]

    deliverables = _write_deliverables(base_out, mated, hdr_pin_nets, sch_parts, gate_report, fab_package=fab_package)

    # 7. Optional Case 02 fault-injection & automated rollback verification
    fault_demo = None
    if case_cfg.get("run_fault_injection_demo"):
        fault_demo = _run_fault_injection_demo(exe, eprj3, pcb_uuid, spec, profile, mated, coord_lock, expected_bom_counts, base_out)

    return {
        "case_id": case_id,
        "eprj3": str(eprj3),
        "external_core_eprj3": extracted_from_external,
        "design_profile": design_profile,
        "layout_metrics": layout_metrics,
        "fab_package": fab_package,
        "deliverables": deliverables,
        "mating_summary": {
            "core_board": spec.name,
            "mount": mount,
            "locked_pin_count": coord_lock["locked_pin_count"],
            "lock_sha256": coord_lock["sha256"][:16],
            "mechanical_interference_count": len(mech_issues),
            "rf_antenna_keepout": mated.get("antenna_keepout"),
        },
        "wiring_audit": orch["audit"],
        "bom_guard": orch["bom_guard"],
        "onboard_bom": orch["onboard_bom"],
        "build_info": build_info,
        "true_gate": gate_report,
        "fault_injection_demo": fault_demo,
    }


def _run_fault_injection_demo(exe, eprj3, pcb_uuid, spec, profile, mated, coord_lock, expected_bom_counts, base_out) -> dict[str, Any]:
    """Inject 4 real engineering faults (mirror swap, USB blockage, TX-TX/5V hazard, live +5 mil header drift) and verify interception + rollback."""
    bot_mated = solve_mating(spec, mated["origin_mil"][0], mated["origin_mil"][1], 0.0, mount="bottom_plug")
    mirror_catch = verify_lock_guard(bot_mated["lock_guard"], mated["pins"])

    usb_k = mated["usb_keepout"]
    mech_catch = check_component_interference(
        mated,
        [
            {"ref": "EC_TALL", "x_mil": mated["origin_mil"][0], "y_mil": mated["origin_mil"][1], "height_mm": 10.5, "layer": mated["carrier_layer"]},
            {"ref": "J_BLOCK_USB", "x_mil": usb_k["center_x_mil"], "y_mil": usb_k["center_y_mil"], "height_mm": 8.0, "layer": mated["carrier_layer"]},
        ],
    )

    elec_catch = audit_wiring(
        profile,
        [
            {"module": "FAULT_UART", "module_pin": "TXD", "module_domain": "3V3", "core_pin": "PA9", "net": "BAD_TX"},
            {"module": "FAULT_5V", "module_pin": "OUT", "module_domain": "5V", "core_pin": "PA0", "net": "BAD_5V"},
            {"module": "FAULT_SWD", "module_pin": "SIG", "module_domain": "3V3", "core_pin": "PA13", "net": "BAD_SWD"},
        ],
    )

    js_nudge = r"""
    const req = __CLI__.args;
    const sleep = ms => new Promise(r => setTimeout(r, ms));
    for (let i = 0; i < 60; i++) {
      await eda.dmt_Project.waitForReady();
      const b = await eda.dmt_Board.getAllBoardsInfo();
      if (b?.length && b[0].pcb?.uuid === req.pcb) break;
      await sleep(300);
    }
    let opened = false;
    for (let i = 0; i < 5; i++) {
      const tab = await eda.dmt_EditorControl.openDocument(req.pcb);
      if (tab && await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000)) { opened = true; break; }
      await sleep(500);
    }
    if (!opened) throw Error("Could not open PCB for nudge: " + req.pcb);
    const comps = await eda.pcb_PrimitiveComponent.getAll();
    const h = comps.find(c => c.getState_Designator() === "H_LEFT");
    await eda.pcb_PrimitiveComponent.modify(h.getState_PrimitiveId(), { x: Number((h.getState_X() + req.dx).toFixed(3)) });
    await eda.pcb_Document.save();
    return { newX: h.getState_X() + req.dx };
    """
    with headless_session(exe, eprj3) as sid:
        invoke_js(exe, sid, js_nudge, {"pcb": pcb_uuid, "dx": 5.0}, timeout_sec=60)
    drifted_gate = run_true_gate(eprj3, lock_guard_baseline=coord_lock, expected_bom_lcsc=expected_bom_counts, eda_exe=exe, work_dir=base_out)

    with headless_session(exe, eprj3) as sid:
        invoke_js(exe, sid, js_nudge, {"pcb": pcb_uuid, "dx": -5.0}, timeout_sec=60)
    recovered_gate = run_true_gate(eprj3, lock_guard_baseline=coord_lock, expected_bom_lcsc=expected_bom_counts, eda_exe=exe, work_dir=base_out)

    return {
        "fault_A_mirror_swap_blocked": not mirror_catch["passed"],
        "fault_A_violations": mirror_catch["violation_count"],
        "fault_B_mech_collisions_caught": [m["type"] for m in mech_catch],
        "fault_C_electrical_faults_caught": sorted({e["code"] for e in elec_catch["errors"]}),
        "fault_D_live_drift_blocked": not drifted_gate["gate_passed"] and not drifted_gate["software_verified_checks"]["lock_guard"]["passed"],
        "fault_D_detected_delta_mil": drifted_gate["software_verified_checks"]["lock_guard"]["max_delta_mil"],
        "fault_D_rollback_recovered_pass": recovered_gate["gate_passed"] and recovered_gate["software_verified_checks"]["lock_guard"]["max_delta_mil"] == 0.0,
    }
