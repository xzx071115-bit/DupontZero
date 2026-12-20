"""End-to-end headless JLCEDA Pro carrier-board (.eprj3) builder with exact 0.00-mil header alignment & HV routing."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .eda_cli import create_blank_project, find_cli, headless_session, invoke_js
from .mate_solver import (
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
  for (let i = 0; i < 3; i++) {
    const tab = await eda.dmt_EditorControl.openDocument(uuid);
    if (tab && await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000)) return;
    await sleep(400);
  }
  throw Error("Could not open doc: " + uuid);
}

// ==================== 1. MULTI-PAGE MODULAR SCHEMATIC PHASE ====================
// Page 1: Core-board mating sockets & power bulk filter
// Page 2: Peripheral module interfaces & onboard bus pull-ups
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
    await sleep(600);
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

    // Pass 1 (Editor API only): create net wires & standard Power/Ground flags BEFORE Source-layer setNoConnect
    for (const pin of placedSch[part.ref].pins) {
      const netName = part.pinNets[pin.num];
      if (!netName) {
        pendingNoConnects.push({ primitiveId: cid, pinId: pin.id });
        continue;
      }
      const dx = pin.x <= part.schX ? -20 : 20;
      phase = `schWire:P${pageNum}:${part.ref}.${pin.num}:${netName}`;
      await eda.sch_PrimitiveWire.create([pin.x, pin.y, pin.x + dx, pin.y], netName);
    }
  }
  phase = `schSavePreNC:P${pageNum}`;
  await eda.sch_Document.save();
  await sleep(500);

  // Pass 2 (Source API): mark intentionally unused header pins as No-Connect cleanly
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

// ==================== 2. IMPORT TO PCB & STACKUP PHASE ====================
phase = "pcbImport";
await openDoc(cfg.pcb);
if (cfg.copperLayers === 4) {
  phase = "set4Layers";
  await eda.pcb_Layer.setTheNumberOfCopperLayers(4);
  await sleep(300);
}
const imported = await eda.pcb_Document.importChanges(cfg.schematic, true);
await sleep(800);

const pcbComps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
const compByRef = {};
for (const c of pcbComps) {
  compByRef[c.getState_Designator()] = c;
}

// Helper: align a component so its Pin 1 lands on exact (targetPin1X, targetPin1Y) and Pin N direction matches target!
async function placeExactHeader(ref, targetPins) {
  const c = compByRef[ref];
  if (!c) throw Error("PCB component missing after importChanges: " + ref);
  const cid = c.getState_PrimitiveId();
  const t1 = targetPins["1"];
  const t2 = targetPins["2"];
  // Try candidate rotations (0, 90, 180, 270) to match Pin1 -> Pin2 vector direction exactly!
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
  const pinsNow = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(cid)) || [];
  const p1Now = pinsNow.find(p => String(p.getState_PadNumber()) === "1");
  const curX = c.getState_X();
  const curY = c.getState_Y();
  const shiftX = t1.x_mil - p1Now.getState_X();
  const shiftY = t1.y_mil - p1Now.getState_Y();
  await eda.pcb_PrimitiveComponent.modify(cid, {
    x: Number((curX + shiftX).toFixed(3)),
    y: Number((curY + shiftY).toFixed(3)),
    rotation: chosenRot,
  });
}

// Place locked core-board mating sockets with exact 0.000 mil alignment!
for (const hdrRef of Object.keys(cfg.lockedHeaderTargets)) {
  await placeExactHeader(hdrRef, cfg.lockedHeaderTargets[hdrRef]);
}

// Place peripheral headers & onboard passives cleanly outside projection & USB keepouts
for (const place of cfg.pcbPlacements) {
  const c = compByRef[place.ref];
  if (!c) throw Error("PCB part missing: " + place.ref);
  await eda.pcb_PrimitiveComponent.modify(c.getState_PrimitiveId(), {
    x: place.x,
    y: place.y,
    rotation: place.rot || 0,
  });
}

// ==================== 3. BOARD OUTLINE (Layer 11) + 4x M3 MOUNTING HOLES ====================
phase = "boardOutline";
const [bx0, by0, bx1, by1] = cfg.boardRect;
const outlinePoly = eda.pcb_MathPolygon.createPolygon([bx0, by0, "L", bx1, by0, bx1, by1, bx0, by1, bx0, by0]);
await eda.pcb_PrimitivePolyline.create("", 11, outlinePoly, 10);

phase = "m3Holes";
const m3Inset = 180;
const m3Coords = [
  ["M1", bx0 + m3Inset, by0 + m3Inset],
  ["M2", bx1 - m3Inset, by0 + m3Inset],
  ["M3", bx0 + m3Inset, by1 - m3Inset],
  ["M4", bx1 - m3Inset, by1 - m3Inset],
];
for (const [mName, mx, my] of m3Coords) {
  // 3.2 mm (126 mil) unplated M3 mounting hole with 190 mil outer courtyard ring
  await eda.pcb_PrimitivePad.create(12, mName, mx, my, 0, ["ELLIPSE", 190, 190], "", ["ROUND", 126], 0, 0, 0, false, 0);
}

// ==================== 4. 45-DEGREE CHAMFERED HV ROUTING + PLANE FANOUT ====================
// On 4-layer boards: L15=GND plane, L16=3V3 plane (only signal nets need explicit HV trunks; SMD 3V3/GND fan out straight to planes!)
const netPads = {};
for (const c of (await eda.pcb_PrimitiveComponent.getAll()) || []) {
  const ref = c.getState_Designator();
  const pins = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId())) || [];
  for (const p of pins) {
    const net = p.getState_Net();
    if (!net || net === "GND") continue;
    if (cfg.copperLayers === 4 && net === "3V3") continue; // Handled cleanly by Inner2 (L16) solid 3V3 plane!
    if (!netPads[net]) netPads[net] = [];
    netPads[net].push({ ref, pin: String(p.getState_PadNumber()), x: p.getState_X(), y: p.getState_Y(), layer: p.getState_Layer() });
  }
}

let leftColX = cfg.leftCorridorX;
let rightColX = cfg.rightCorridorX;
const routedNets = [];
const placedVias = [];

async function addSpacedVia(net, vx, vy) {
  const near = placedVias.find(v => Math.hypot(v.x - vx, v.y - vy) < 26.0);
  if (near) {
    if (near.net === net) return near;
    throw Error(`Via collision between ${net} and ${near.net} at (${vx}, ${vy})`);
  }
  await eda.pcb_PrimitiveVia.create(net, vx, vy, 12, 20);
  const rec = { net, x: vx, y: vy };
  placedVias.push(rec);
  return rec;
}

// Helper: draw a clean 45-degree chamfered Manhattan connection from (x1,y1) -> (x2,y2) on layer
async function drawChamferedL(net, layer, x1, y1, x2, y2, width) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  if (Math.abs(dx) < 0.5 && Math.abs(dy) < 0.5) return;
  if (Math.abs(dx) < 0.5 || Math.abs(dy) < 0.5) {
    await eda.pcb_PrimitiveLine.create(net, layer, x1, y1, x2, y2, width);
    return;
  }
  const ch = Math.min(18, Math.abs(dx) * 0.4, Math.abs(dy) * 0.4);
  const sx = dx > 0 ? 1 : -1;
  const sy = dy > 0 ? 1 : -1;
  const cornerX = x2 - sx * ch;
  const cornerY = y1 + sy * ch;
  await eda.pcb_PrimitiveLine.create(net, layer, x1, y1, cornerX, y1, width);
  await eda.pcb_PrimitiveLine.create(net, layer, cornerX, y1, x2, cornerY, width);
  await eda.pcb_PrimitiveLine.create(net, layer, x2, cornerY, x2, y2, width);
}

for (const net of Object.keys(netPads).sort()) {
  const pts = netPads[net];
  if (pts.length < 2) continue;
  const lineW = (net === "3V3" || net === "5V") ? 14 : 8;
  const avgX = pts.reduce((a, b) => a + b.x, 0) / pts.length;
  const midBoardX = (bx0 + bx1) / 2;
  let trunkX;
  if (avgX < midBoardX) {
    trunkX = leftColX;
    leftColX -= 35;
  } else {
    trunkX = rightColX;
    rightColX += 35;
  }
  const sortedPts = [...pts].sort((a, b) => a.y - b.y);
  const viaYs = [];

  for (const pt of sortedPts) {
    const chosen = await addSpacedVia(net, trunkX, pt.y);
    viaYs.push(chosen.y);
    await drawChamferedL(net, 1, pt.x, pt.y, chosen.x, chosen.y, lineW);
  }
  const yMin = Math.min(...viaYs);
  const yMax = Math.max(...viaYs);
  if (Math.abs(yMax - yMin) > 0.5) {
    await eda.pcb_PrimitiveLine.create(net, 2, trunkX, yMin, trunkX, yMax, lineW);
  }
  routedNets.push({ net, pads: pts.length, trunkX, width: lineW });
}

// Fan out Top-only SMD GND & (on 4-layer) 3V3 pads directly into inner/bottom planes with 12/20 mil vias!
phase = "planeFanout";
for (const c of (await eda.pcb_PrimitiveComponent.getAll()) || []) {
  const pins = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId())) || [];
  for (const p of pins) {
    const net = p.getState_Net();
    if (p.getState_Layer() === 1 && (net === "GND" || (cfg.copperLayers === 4 && net === "3V3"))) {
      const px = p.getState_X();
      const py = p.getState_Y();
      const vy = net === "GND" ? py - 55 : py + 55;
      phase = `fanout:${c.getState_Designator()}:${net}`;
      await eda.pcb_PrimitiveLine.create(net, 1, px, py, px, vy, 12);
      await addSpacedVia(net, px, vy);
    }
  }
}

// Perimeter GND stitching vias (offset well clear of M3 mounting holes!)
phase = "cornerVias";
for (const [sx, sy] of [[bx0 + 360, by0 + 140], [bx1 - 360, by0 + 140], [bx0 + 360, by1 - 140], [bx1 - 360, by1 - 140]]) {
  await addSpacedVia("GND", sx, sy);
}

// ==================== 5. 4-LAYER / 2-LAYER SOLID COPPER POURS ====================
phase = "gndPour";
const pourPoly = eda.pcb_MathPolygon.createPolygon([bx0 + 25, by0 + 25, "L", bx1 - 25, by0 + 25, bx1 - 25, by1 - 25, bx0 + 25, by1 - 25, bx0 + 25, by0 + 25]);
if (cfg.copperLayers === 4) {
  await eda.pcb_PrimitivePour.create("GND", 15, pourPoly, undefined, false, "PLANE_GND_L15", 1, 10, false);
  await eda.pcb_PrimitivePour.create("3V3", 16, pourPoly, undefined, false, "PLANE_3V3_L16", 2, 10, false);
  await eda.pcb_PrimitivePour.create("GND", 2, pourPoly, undefined, false, "POUR_GND_BOT", 3, 10, false);
  await eda.pcb_PrimitivePour.create("GND", 1, pourPoly, undefined, false, "POUR_GND_TOP", 4, 10, false);
} else {
  await eda.pcb_PrimitivePour.create("GND", 2, pourPoly, undefined, false, "POUR_GND_BOT", 1, 10, false);
  await eda.pcb_PrimitivePour.create("GND", 1, pourPoly, undefined, false, "POUR_GND_TOP", 2, 10, false);
}
await eda.pcb_PrimitivePour.rebuildAllCopperRegions();

// ==================== 6. ANTI-REVERSE SILKSCREEN + AUTO-CLEAR OVERLAPS ====================
phase = "antiReverseSilk";
if (cfg.projBox) {
  const [px0, py0, px1, py1] = cfg.projBox;
  // Core-board footprint courtyard outline on TopSilk (Layer 3)
  const coreSilkPoly = eda.pcb_MathPolygon.createPolygon([px0, py0, "L", px1, py0, px1, py1, px0, py1, px0, py0]);
  await eda.pcb_PrimitivePolyline.create("", 3, coreSilkPoly, 6);
  // Anti-reverse USB direction & Pin-1 markers safely clear of pads
  const usbLabelY = cfg.usbEdge === "south" ? py0 - 110 : py1 + 60;
  const usbText = `USB SIDE (${(cfg.usbEdge || "NORTH").toUpperCase()}) - DO NOT REVERSE`;
  await eda.pcb_PrimitiveString.create(3, (px0 + px1) / 2 - 420, usbLabelY, usbText, "default", 45, 6, 3, 0, false, 0, false, false);
  await eda.pcb_PrimitiveString.create(3, px0 - 180, py1 - 60, "PIN1", "default", 40, 6, 3, 0, false, 0, false, false);
}
const titleText = `DUPONTZERO ${cfg.caseId.toUpperCase()} ${cfg.copperLayers}L V1.0`;
await eda.pcb_PrimitiveString.create(3, bx0 + 480, by0 + 70, titleText, "default", 50, 7, 3, 0, false, 0, false, false);

// ==================== 6. AUTO-FIX SILKSCREEN OVER PADS ====================
const allPadsNow = [];
for (const c of (await eda.pcb_PrimitiveComponent.getAll()) || []) {
  const pins = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId())) || [];
  for (const p of pins) {
    const g = p.getState_Pad ? p.getState_Pad() : null;
    const pw = (Array.isArray(g) && g.length >= 3 && g[1] > 0) ? g[1] : 60;
    const ph = (Array.isArray(g) && g.length >= 3 && g[2] > 0) ? g[2] : 60;
    allPadsNow.push({ x: p.getState_X(), y: p.getState_Y(), w: pw, h: ph });
  }
}
let movedSilk = 0;
for (const s of (await eda.pcb_PrimitiveString?.getAll?.()) || []) {
  const slayer = s.getState_Layer ? s.getState_Layer() : null;
  if (slayer !== 3 && slayer !== 4) continue;
  const txt = String(s.getState_Text ? s.getState_Text() : "");
  const fs = Number(s.getState_FontSize ? s.getState_FontSize() : 40);
  const sw = Math.max(20, txt.length * fs * 0.6);
  const sh = Math.max(20, fs);
  const sx = s.getState_X();
  const sy = s.getState_Y();
  const hitsPad = (tx, ty) => allPadsNow.some(p => Math.abs(tx - p.x) < (sw + p.w) / 2 + 8 && Math.abs(ty - p.y) < (sh + p.h) / 2 + 8);
  if (hitsPad(sx, sy)) {
    for (const [ox, oy] of [[0, 120], [0, -120], [140, 0], [-140, 0], [0, 220], [0, -220]]) {
      if (!hitsPad(sx + ox, sy + oy)) {
        await eda.pcb_PrimitiveString.modify(s.getState_PrimitiveId(), { x: sx + ox, y: sy + oy });
        movedSilk++;
        break;
      }
    }
  }
}

phase = "pcbSave";
await eda.pcb_Document.save();
return { imported, routedNets, movedSilk };
} catch (err) {
  throw Error(`[phase=${phase}] ${err?.message || err}`);
}
"""


def _load_core_board(name: str):
    if name == "STM32F103C8T6_Core_40P":
        return builtin_stm32f103c8t6_bluepill(), stm32f103c8t6_profile(), VERIFIED_CONNECTORS["HDR_F_20P"]
    if name == "ESP32S3_DevKitC1_44P":
        return builtin_esp32s3_devkitc1(), esp32s3_devkitc1_profile(), VERIFIED_CONNECTORS["HDR_F_22P"]
    raise ValueError(f"Unsupported core board: {name}")


def _module_connector_and_pins(mod: dict[str, Any], conns: list[dict[str, Any]]) -> tuple[dict[str, str], dict[str, str]]:
    mtype = mod["type"].upper()
    mconns = [c for c in conns if c["module"] == mod["name"]]
    if mtype == "I2C":
        order = ["3V3", "GND", "SCL", "SDA"]
        hdr = VERIFIED_CONNECTORS["HDR_M_4P"]
    elif mtype == "UART":
        order = ["3V3", "GND", "TXD", "RXD"]
        hdr = VERIFIED_CONNECTORS["HDR_M_4P"]
    elif mtype == "PWM_MOTOR":
        order = ["3V3", "GND", "PWMA", "AIN1", "AIN2"]
        hdr = VERIFIED_CONNECTORS["HDR_M_5P"]
    elif mtype == "ADC":
        order = ["3V3", "GND", "AIN"]
        hdr = VERIFIED_CONNECTORS["HDR_M_3P"]
    else:
        order = ["3V3", "GND", "SIG"]
        hdr = VERIFIED_CONNECTORS["HDR_M_3P"]
    pin_nets = {}
    for idx, pname in enumerate(order, start=1):
        match = next((c["net"] for c in mconns if c["module_pin"] == pname), None)
        if match:
            pin_nets[str(idx)] = match
    return hdr, pin_nets


def build_and_verify_case(case_file: Path, out_dir: Path | None = None, eda_exe: str | None = None) -> dict[str, Any]:
    """Build a real .eprj3 carrier project from a case JSON spec and execute full TrueGate + LockGuard sign-off."""
    case_cfg = json.loads(case_file.read_text("utf-8-sig"))
    case_id = case_cfg["case_id"]
    spec, profile, socket_part = _load_core_board(case_cfg["core_board"])
    mount = case_cfg.get("mount", "top_plug")
    origin_x, origin_y = case_cfg.get("core_origin_mil", [1600.0, 1600.0])

    # 1. Solve exact mating coordinates & LockGuard fingerprint
    mated = solve_mating(spec, origin_x, origin_y, rotation_deg=0.0, mount=mount)

    # 2. Orchestrate conflict-free pins & verified onboard BOM
    orch = orchestrate_modules(profile, case_cfg["modules"])
    if not orch["audit"]["passed"]:
        raise RuntimeError(f"Pin orchestration failed audit: {orch['audit']}")

    # 3. Map core-board signals onto H_LEFT / H_RIGHT pins (only active rails/signals with >=2 pins on carrier!)
    used_domains = {m.get("domain", "3V3").upper() for m in case_cfg["modules"]}
    active_core_nets: dict[str, str] = {"GND": "GND", "3V3": "3V3"}
    if "5V" in used_domains:
        active_core_nets["5V"] = "5V"
    for c in orch["connections"]:
        active_core_nets[c["core_pin"]] = c["net"]

    locked_targets: dict[str, dict[str, Any]] = {"H_LEFT": {}, "H_RIGHT": {}}
    hdr_pin_nets: dict[str, dict[str, str]] = {"H_LEFT": {}, "H_RIGHT": {}}
    for p in mated["pins"]:
        hdr = p["header"]
        locked_targets[hdr][p["pin"]] = p
        if p["signal"] in active_core_nets:
            hdr_pin_nets[hdr][p["pin"]] = active_core_nets[p["signal"]]

    # 4. Prepare multi-page modular schematic parts (Page 1: Core mating & power; Page 2: Peripherals & pull-ups)
    sch_parts: list[dict[str, Any]] = [
        {"ref": "H_LEFT", "page": 1, **socket_part, "schX": 260, "schY": 420, "pinNets": hdr_pin_nets["H_LEFT"]},
        {"ref": "H_RIGHT", "page": 1, **socket_part, "schX": 580, "schY": 420, "pinNets": hdr_pin_nets["H_RIGHT"]},
    ]
    pcb_placements: list[dict[str, Any]] = []
    placed_for_interference: list[dict[str, Any]] = []

    proj = mated["projection_keepout"]
    left_wing_x = proj["min_x_mil"] - 850.0
    right_wing_x = proj["max_x_mil"] + 850.0
    left_y = proj["max_y_mil"] - 250.0
    right_y = proj["max_y_mil"] - 250.0

    for idx, mod in enumerate(case_cfg["modules"]):
        hdr_part, pnets = _module_connector_and_pins(mod, orch["connections"])
        ref = mod.get("ref", f"J{idx + 1}")
        sch_parts.append({"ref": ref, "page": 2, **hdr_part, "schX": 260 + (idx % 2) * 320, "schY": 560 - (idx // 2) * 200, "pinNets": pnets})
        if idx % 2 == 0:
            px, py = left_wing_x, left_y
            left_y -= 650.0
        else:
            px, py = right_wing_x, right_y
            right_y -= 650.0
        pcb_placements.append({"ref": ref, "x": px, "y": py, "rot": 0})
        placed_for_interference.append({"ref": ref, "x_mil": px, "y_mil": py, "height_mm": 8.5, "layer": mated["carrier_layer"]})

    # Add onboard verified I2C pull-ups (Page 2) & bulk decoupling cap (Page 1)
    has_i2c = any(m["type"].upper() == "I2C" for m in case_cfg["modules"])
    if has_i2c:
        sch_parts.append({"ref": "R_SCL", "page": 2, **VERIFIED_ONBOARD_PARTS["RES_10K"], "schX": 820, "schY": 520, "pinNets": {"1": "3V3", "2": "I2C1_SCL"}})
        sch_parts.append({"ref": "R_SDA", "page": 2, **VERIFIED_ONBOARD_PARTS["RES_10K"], "schX": 820, "schY": 340, "pinNets": {"1": "3V3", "2": "I2C1_SDA"}})
        pcb_placements.append({"ref": "R_SCL", "x": right_wing_x, "y": proj["min_y_mil"] + 250.0, "rot": 0})
        pcb_placements.append({"ref": "R_SDA", "x": right_wing_x, "y": proj["min_y_mil"] + 50.0, "rot": 0})

    sch_parts.append({"ref": "C_BULK", "page": 1, **VERIFIED_ONBOARD_PARTS["CAP_10UF"], "schX": 840, "schY": 420, "pinNets": {"1": "3V3", "2": "GND"}})
    pcb_placements.append({"ref": "C_BULK", "x": left_wing_x, "y": proj["min_y_mil"] + 150.0, "rot": 0})

    # Verify zero mechanical interference before touching EDA
    mech_issues = check_component_interference(mated, placed_for_interference)
    if mech_issues:
        raise RuntimeError(f"Mechanical interference detected in generated placement: {mech_issues}")

    # 5. Create real .eprj3 project and execute headless build
    base_out = (out_dir or Path.cwd() / "work" / case_id).resolve()
    proj_dir = base_out / case_id
    eprj3 = create_blank_project(proj_dir, eda_exe=eda_exe)
    idx_data = json.loads(eprj3.read_text("utf-8-sig"))
    pcb_uuid = next(iter(idx_data["profile"]["pcbs"]))
    sch_uuid = next(iter(idx_data["profile"]["schematics"]))
    sheet_uuid = next(iter(idx_data["profile"]["sheets"]))

    copper_layers = int(case_cfg.get("layers", 4))
    multi_page = bool(case_cfg.get("multi_page", True))
    board_rect = [
        round(left_wing_x - 360.0, 1),
        round(proj["min_y_mil"] - 500.0, 1),
        round(right_wing_x + 360.0, 1),
        round(proj["max_y_mil"] + 500.0, 1),
    ]
    exe = find_cli(eda_exe)
    with headless_session(exe, eprj3) as sid:
        build_info = invoke_js(
            exe,
            sid,
            JS_BUILD_CARRIER,
            {
                "caseId": case_id,
                "copperLayers": copper_layers,
                "multiPage": multi_page,
                "pcb": pcb_uuid,
                "schematic": sch_uuid,
                "sheet": sheet_uuid,
                "schParts": sch_parts,
                "lockedHeaderTargets": locked_targets,
                "pcbPlacements": pcb_placements,
                "boardRect": board_rect,
                "projBox": [proj["min_x_mil"], proj["min_y_mil"], proj["max_x_mil"], proj["max_y_mil"]],
                "usbEdge": spec.usb_edge,
                "leftCorridorX": round(proj["min_x_mil"] - 120.0, 1),
                "rightCorridorX": round(proj["max_x_mil"] + 120.0, 1),
            },
            timeout_sec=200,
        )

    # Filter LockGuard to active pins (or full 40/44 header pad coordinates — check ALL header coordinates!)
    # Note: unused socket pins have empty net "", so clear expected signal for unconnected pins in coordinate lock
    coord_lock = dict(mated["lock_guard"])
    coord_lock["pins"] = [
        {**p, "signal": hdr_pin_nets[p["key"].split(".")[0]].get(p["key"].split(".")[1], "")}
        for p in mated["lock_guard"]["pins"]
    ]

    # 6. Run real two-session reopen TrueGate + LockGuard verification
    gate_report = run_true_gate(eprj3, lock_guard_baseline=coord_lock, eda_exe=eda_exe, work_dir=base_out)

    # 7. Optional Case 02 fault-injection & automated rollback verification
    fault_demo = None
    if case_cfg.get("run_fault_injection_demo"):
        fault_demo = _run_fault_injection_demo(exe, eprj3, pcb_uuid, spec, profile, mated, coord_lock, base_out)

    return {
        "case_id": case_id,
        "eprj3": str(eprj3),
        "mating_summary": {
            "core_board": spec.name,
            "mount": mount,
            "locked_pin_count": coord_lock["locked_pin_count"],
            "lock_sha256": coord_lock["sha256"][:16],
            "mechanical_interference_count": len(mech_issues),
        },
        "wiring_audit": orch["audit"],
        "onboard_bom": orch["onboard_bom"],
        "build_info": build_info,
        "true_gate": gate_report,
        "fault_injection_demo": fault_demo,
    }


def _run_fault_injection_demo(exe, eprj3, pcb_uuid, spec, profile, mated, coord_lock, base_out) -> dict[str, Any]:
    """Inject 4 real engineering faults (mirror swap, USB blockage, TX-TX/5V hazard, live +5 mil header drift) and verify interception + rollback."""
    # Fault A: Bottom-plug un-mirrored socket check
    bot_mated = solve_mating(spec, mated["origin_mil"][0], mated["origin_mil"][1], 0.0, mount="bottom_plug")
    mirror_catch = verify_lock_guard(bot_mated["lock_guard"], mated["pins"])

    # Fault B: Tall part colliding under core body + blocking USB corridor
    usb_k = mated["usb_keepout"]
    mech_catch = check_component_interference(
        mated,
        [
            {"ref": "EC_TALL", "x_mil": mated["origin_mil"][0], "y_mil": mated["origin_mil"][1], "height_mm": 10.5, "layer": mated["carrier_layer"]},
            {"ref": "J_BLOCK_USB", "x_mil": usb_k["center_x_mil"], "y_mil": usb_k["center_y_mil"], "height_mm": 8.0, "layer": mated["carrier_layer"]},
        ],
    )

    # Fault C: Electrical Dupont mistakes (TX-TX, 5V into non-FT PA0, SWD hijack)
    elec_catch = audit_wiring(
        profile,
        [
            {"module": "FAULT_UART", "module_pin": "TXD", "module_domain": "3V3", "core_pin": "PA9", "net": "BAD_TX"},
            {"module": "FAULT_5V", "module_pin": "OUT", "module_domain": "5V", "core_pin": "PA0", "net": "BAD_5V"},
            {"module": "FAULT_SWD", "module_pin": "SIG", "module_domain": "3V3", "core_pin": "PA13", "net": "BAD_SWD"},
        ],
    )

    # Fault D: Live PCB mutation -> nudge locked H_LEFT by +5.0 mil -> TrueGate MUST fail -> Roll back -5.0 mil -> TrueGate MUST pass!
    js_nudge = r"""
    const req = __CLI__.args;
    const sleep = ms => new Promise(r => setTimeout(r, ms));
    for (let i = 0; i < 40; i++) {
      await eda.dmt_Project.waitForReady();
      const b = await eda.dmt_Board.getAllBoardsInfo();
      if (b?.length && b[0].pcb?.uuid === req.pcb) break;
      await sleep(250);
    }
    const tab = await eda.dmt_EditorControl.openDocument(req.pcb);
    await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000);
    const comps = await eda.pcb_PrimitiveComponent.getAll();
    const h = comps.find(c => c.getState_Designator() === "H_LEFT");
    await eda.pcb_PrimitiveComponent.modify(h.getState_PrimitiveId(), { x: Number((h.getState_X() + req.dx).toFixed(3)) });
    await eda.pcb_Document.save();
    return { newX: h.getState_X() + req.dx };
    """
    with headless_session(exe, eprj3) as sid:
        invoke_js(exe, sid, js_nudge, {"pcb": pcb_uuid, "dx": 5.0}, timeout_sec=60)
    drifted_gate = run_true_gate(eprj3, lock_guard_baseline=coord_lock, eda_exe=exe, work_dir=base_out)

    # Automated rollback of unauthorized locked header drift
    with headless_session(exe, eprj3) as sid:
        invoke_js(exe, sid, js_nudge, {"pcb": pcb_uuid, "dx": -5.0}, timeout_sec=60)
    recovered_gate = run_true_gate(eprj3, lock_guard_baseline=coord_lock, eda_exe=exe, work_dir=base_out)

    return {
        "fault_A_mirror_swap_blocked": not mirror_catch["passed"],
        "fault_A_violations": mirror_catch["violation_count"],
        "fault_B_mech_collisions_caught": [m["type"] for m in mech_catch],
        "fault_C_electrical_faults_caught": sorted({e["code"] for e in elec_catch["errors"]}),
        "fault_D_live_drift_blocked": not drifted_gate["gate_passed"] and not drifted_gate["software_verified_checks"]["lock_guard"]["passed"],
        "fault_D_detected_delta_mil": drifted_gate["software_verified_checks"]["lock_guard"]["max_delta_mil"],
        "fault_D_rollback_recovered_pass": recovered_gate["gate_passed"] and recovered_gate["software_verified_checks"]["lock_guard"]["max_delta_mil"] == 0.0,
    }
