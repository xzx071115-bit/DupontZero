"""End-to-end headless JLCEDA Pro carrier-board (.eprj3) builder with exact 0.00-mil header alignment & HV routing."""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from .core_extractor import extract_core_board_spec
from .eda_cli import create_blank_project, find_cli, headless_session, invoke_js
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

  // Add clear Chinese module banner text on each schematic page (inside A4 sheet header)
  const bannerText = pageNum === 1
    ? `【第1页】${cfg.caseId} 核心板排母对插与供电指示电路（DupontZero 自动生成）`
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

    // Pass 1 (Editor API only): keep EVERY coordinate on the 10-unit schematic grid (signals=20, 3V3=40, GND=60/80)
    // Pass empty wire net "" when attaching Power/Ground NetFlag so JLCEDA never warns ONENETNAME or NETOBJECTONGRID.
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

  // Draw explicit intra-module solid entity wires (e.g. R_LED.2 -> D_PWR.2 on Page 1)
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

// ==================== 3. CHAMFERED BOARD OUTLINE (Layer 11) + 4x M3 MOUNTING HOLES ====================
phase = "boardOutline";
const [bx0, by0, bx1, by1] = cfg.boardRect;
const cornerCh = Math.max(0, Number(cfg.cornerChamferMil ?? 100));
function buildOctagonPts(x0, y0, x1, y1, ch, antKeepout) {
  const c = Math.max(0, ch);
  // Walk CCW from bottom-left chamfer start; optionally notch around RF antenna keepout on north or south edge
  const pts = [x0 + c, y0, "L"];
  if (antKeepout && antKeepout.edge === "south") {
    const ax0 = Math.max(x0 + c + 20, antKeepout.min_x_mil);
    const ax1 = Math.min(x1 - c - 20, antKeepout.max_x_mil);
    const ay1 = Math.max(y0 + 20, antKeepout.max_y_mil);
    pts.push(ax0, y0, ax0, ay1, ax1, ay1, ax1, y0);
  }
  pts.push(x1 - c, y0);
  if (c > 0) pts.push(x1, y0 + c);
  pts.push(x1, y1 - c);
  if (c > 0) pts.push(x1 - c, y1);
  if (antKeepout && antKeepout.edge === "north") {
    const ax0 = Math.max(x0 + c + 20, antKeepout.min_x_mil);
    const ax1 = Math.min(x1 - c - 20, antKeepout.max_x_mil);
    const ay0 = Math.min(y1 - 20, antKeepout.min_y_mil);
    pts.push(ax1, y1, ax1, ay0, ax0, ay0, ax0, y1);
  }
  pts.push(x0 + c, y1);
  if (c > 0) pts.push(x0, y1 - c);
  pts.push(x0, y0 + c);
  pts.push(x0 + c, y0);
  return pts;
}
const outlinePoly = eda.pcb_MathPolygon.createPolygon(buildOctagonPts(bx0, by0, bx1, by1, cornerCh, null));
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
      // Always fan out downward (py - 50) so vias NEVER punch through top 0603 silkscreen designators!
      const vy = py - 50;
      phase = `fanout:${c.getState_Designator()}:${net}`;
      const chosen = await addSpacedVia(net, px, vy);
      await drawChamferedL(net, 1, px, py, chosen.x, chosen.y, 12);
    }
  }
}

// Perimeter GND stitching vias (uniform ring around board, safely clear of M3 holes, pads, tracks, and RF antenna keepout!)
phase = "stitchVias";
const allCompPadsPre = [];
for (const c of (await eda.pcb_PrimitiveComponent.getAll()) || []) {
  for (const p of (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId())) || []) {
    allCompPadsPre.push({ x: p.getState_X(), y: p.getState_Y() });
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
let stitchViaCount = 0;
async function tryStitchGnd(vx, vy) {
  if (inAnt(vx, vy, 80)) return;
  if (m3Coords.some(([, mx, my]) => Math.hypot(mx - vx, my - vy) < 165)) return;
  if (allCompPadsPre.some(p => Math.hypot(p.x - vx, p.y - vy) < 95)) return;
  if (placedVias.some(v => Math.hypot(v.x - vx, v.y - vy) < 55)) return;
  await addSpacedVia("GND", vx, vy);
  stitchViaCount++;
}
for (let i = 1; i <= 5; i++) {
  const sx = Math.round(bx0 + (bx1 - bx0) * (i / 6));
  await tryStitchGnd(sx, by0 + 155);
  await tryStitchGnd(sx, by1 - 155);
}
for (let j = 1; j <= 4; j++) {
  const sy = Math.round(by0 + (by1 - by0) * (j / 5));
  await tryStitchGnd(bx0 + 75, sy);
  await tryStitchGnd(bx1 - 75, sy);
}

// ==================== 5. 4-LAYER / 2-LAYER SOLID COPPER POURS (CHAMFERED + RF ANTENNA CUTOUT) ====================
phase = "gndPour";
const pourInset = 25;
const pourCh = Math.max(0, Math.round(cornerCh - 0.586 * pourInset));
const pourPoly = eda.pcb_MathPolygon.createPolygon(
  buildOctagonPts(bx0 + pourInset, by0 + pourInset, bx1 - pourInset, by1 - pourInset, pourCh, antK)
);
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

// ==================== 6. SILKGUARD S1-S6: ANTI-REVERSE + OUTER CORE PINOUT + PERIPHERAL PIN LABELS + POLARITY ====================
phase = "antiReverseSilk";
let topCorePinY = cfg.projBox ? cfg.projBox[3] - 100 : by1 - 200;
const corePinLabels = cfg.corePinLabels || {};
if (cfg.projBox) {
  const [px0, py0, px1, py1] = cfg.projBox;
  // Core-board footprint courtyard outline on TopSilk (Layer 3)
  const coreSilkPoly = eda.pcb_MathPolygon.createPolygon([px0, py0, "L", px1, py0, px1, py1, px0, py1, px0, py0]);
  await eda.pcb_PrimitivePolyline.create("", 3, coreSilkPoly, 6);
  // Anti-reverse USB direction marker (>= 42 mil, 6 mil stroke, safely clear of pads & RF zone)
  const usbLabelY = cfg.usbEdge === "south" ? py0 - 125 : py1 + 75;
  const usbText = `USB SIDE (${(cfg.usbEdge || "NORTH").toUpperCase()}) - DO NOT REVERSE`;
  await eda.pcb_PrimitiveString.create(3, (px0 + px1) / 2 - 440, usbLabelY, usbText, "default", 45, 6, 3, 0, false, 0, false, false);
  // RF Antenna Keepout box + warning silkscreen when core board has an onboard RF antenna
  if (antK) {
    const ay0 = Math.max(by0 + 30, antK.min_y_mil);
    const ay1 = Math.min(by1 - 30, antK.edge === "north" ? (by1 - 30) : antK.max_y_mil);
    const rfPoly = eda.pcb_MathPolygon.createPolygon([antK.min_x_mil, ay0, "L", antK.max_x_mil, ay0, antK.max_x_mil, ay1, antK.min_x_mil, ay1, antK.min_x_mil, ay0]);
    await eda.pcb_PrimitivePolyline.create("", 3, rfPoly, 6);
    const rfMidX = (antK.min_x_mil + antK.max_x_mil) / 2;
    await eda.pcb_PrimitiveString.create(3, rfMidX - 360, ay0 + 180, "RF ANTENNA KEEPOUT - NO COPPER", "default", 38, 6, 3, 0, false, 0, false, false);
  }
}
const titleText = `DUPONTZERO ${cfg.caseId.toUpperCase()} ${cfg.copperLayers}L V1.0`;
const logicSpec = `${(cfg.logicDomain || "3V3").toUpperCase()} LOGIC / REV 1.0`;
await eda.pcb_PrimitiveString.create(3, bx0 + 380, by0 + 55, titleText, "default", 46, 7, 3, 0, false, 0, false, false);
await eda.pcb_PrimitiveString.create(3, bx1 - 920, by0 + 55, logicSpec, "default", 42, 6, 3, 0, false, 0, false, false);

// Rule S5: Per-pin legible silkscreen labels on BOTH Core Sockets (outer gutter visible when plugged!) AND Peripheral Headers
phase = "perPinSilk";
const midBoardXSilk = (bx0 + bx1) / 2;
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
for (const c of (await eda.pcb_PrimitiveComponent.getAll()) || []) {
  const ref = c.getState_Designator();
  if (!ref) continue;
  const pins = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId())) || [];
  // Core board sockets H_LEFT / H_RIGHT: print compact 35-mil pinout labels in OUTER gutter (visible even AFTER core board is plugged in!)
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
      const onLeft = px < midBoardXSilk;
      if (ref === "H_LEFT" && pnum === "1") {
        pin1Anchor = { px, py, onLeft };
      }
      const estW = Math.max(20, lbl.length * 35 * 0.58);
      const lx = onLeft
        ? Math.round((Math.min(px0 - 20, px - 105) - estW) * 10) / 10
        : Math.round(Math.max(px1 + 20, px + 105) * 10) / 10;
      const ly = Math.round((py - 17) * 10) / 10;
      await eda.pcb_PrimitiveString.create(3, lx, ly, lbl, "default", 35, 6, 3, 0, false, 0, false, false);
      addedCorePinSilks++;
    }
    continue;
  }
  // Rule S6: Explicit external polarity marker "+A" outside D_PWR anode
  if (ref === "D_PWR") {
    const anode = pins.find(p => String(p.getState_PadNumber()) === "2");
    if (anode) {
      const ax = anode.getState_X() >= c.getState_X() ? (anode.getState_X() + 45) : (anode.getState_X() - 95);
      await eda.pcb_PrimitiveString.create(3, ax, anode.getState_Y() - 18, "+A", "default", 38, 6, 3, 0, false, 0, false, false);
      addedPinSilks++;
    }
    continue;
  }
  if (!ref.startsWith("J")) continue;
  const xs = pins.map(p => p.getState_X());
  const ys = pins.map(p => p.getState_Y());
  const isHoriz = (Math.max(...xs) - Math.min(...xs)) >= (Math.max(...ys) - Math.min(...ys));
  const onLeftWing = c.getState_X() < midBoardXSilk;
  // Component designator (J_OLED, J_IMU, ...) is already rendered by JLCEDA at 45 mil above the header — do not duplicate it.
  for (const p of pins) {
    const lbl = shortPinLabel(p.getState_Net());
    if (!lbl) continue;
    const estW = Math.max(20, lbl.length * 36 * 0.58);
    const lx = isHoriz ? Math.round((p.getState_X() - estW / 2) * 10) / 10 : (onLeftWing ? (p.getState_X() - 185) : (p.getState_X() + 75));
    const ly = isHoriz ? (p.getState_Y() - 105) : (p.getState_Y() - 18);
    await eda.pcb_PrimitiveString.create(3, lx, ly, lbl, "default", 36, 6, 3, 0, false, 0, false, false);
    addedPinSilks++;
  }
}
if (cfg.projBox) {
  const [px0, , px1] = cfg.projBox;
  // Place PIN1 dynamically on whichever side H_LEFT.1 actually sits (handles both top_plug and X-mirrored bottom_plug!)
  const pin1X = pin1Anchor
    ? (pin1Anchor.onLeft ? Math.min(px0 - 20, pin1Anchor.px - 105) - 96 : Math.max(px1 + 20, pin1Anchor.px + 105))
    : (px0 - 125);
  const pin1Y = (pin1Anchor ? pin1Anchor.py : topCorePinY) + 75;
  await eda.pcb_PrimitiveString.create(3, Math.round(pin1X * 10) / 10, pin1Y, "PIN1", "default", 40, 6, 3, 0, false, 0, false, false);
}

// Joint SilkGuard auto-solver: fix any tiny/inverted text & resolve pad or silk-to-silk overlaps
const allPadsNow = [];
for (const c of (await eda.pcb_PrimitiveComponent.getAll()) || []) {
  const pins = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId())) || [];
  for (const p of pins) {
    const g = p.getState_Pad ? p.getState_Pad() : null;
    const pw = (Array.isArray(g) && g.length >= 3 && g[1] > 0) ? g[1] : 60;
    const ph = (Array.isArray(g) && g.length >= 3 && g[2] > 0) ? g[2] : 60;
    allPadsNow.push({ x0: p.getState_X() - pw / 2, y0: p.getState_Y() - ph / 2, x1: p.getState_X() + pw / 2, y1: p.getState_Y() + ph / 2 });
  }
}
const boxHit = (a, b, m) => !(a.x1 + m <= b.x0 || b.x1 + m <= a.x0 || a.y1 + m <= b.y0 || b.y1 + m <= a.y0);
const placedSilkBoxes = [];
let movedSilk = 0;
for (const s of (await eda.pcb_PrimitiveString?.getAll?.()) || []) {
  const slayer = s.getState_Layer ? s.getState_Layer() : null;
  if (slayer !== 3 && slayer !== 4) continue;
  const sid = s.getState_PrimitiveId();
  const txt = String(s.getState_Text ? s.getState_Text() : "");
  let fs = Number(s.getState_FontSize ? s.getState_FontSize() : 40);
  let lw = Number(s.getState_LineWidth ? s.getState_LineWidth() : 6);
  let rot = Number(s.getState_Rotation ? s.getState_Rotation() : 0) % 360;
  if (fs < 35 || lw < 6 || rot === 180) {
    fs = Math.max(36, fs);
    lw = Math.max(6, lw);
    if (rot === 180) rot = 0;
    await eda.pcb_PrimitiveString.modify(sid, { fontSize: fs, lineWidth: lw, rotation: rot });
  }
  const sw = Math.max(20, txt.length * fs * 0.58);
  const sh = Math.max(20, fs * 0.95);
  let sx = s.getState_X();
  let sy = s.getState_Y();
  const mkBox = (x, y) => ({ x0: x, y0: y, x1: x + sw, y1: y + sh });
  const bad = (x, y) => {
    const b = mkBox(x, y);
    return allPadsNow.some(p => boxHit(b, p, 8)) || placedSilkBoxes.some(pb => boxHit(b, pb, 8));
  };
  if (bad(sx, sy)) {
    for (const [ox, oy] of [[0, 75], [0, -75], [140, 0], [-140, 0], [0, 140], [0, -140], [220, 0], [-220, 0]]) {
      if (!bad(sx + ox, sy + oy)) {
        sx += ox;
        sy += oy;
        await eda.pcb_PrimitiveString.modify(sid, { x: sx, y: sy });
        movedSilk++;
        break;
      }
    }
  }
  placedSilkBoxes.push(mkBox(sx, sy));
}

phase = "pcbSave";
await eda.pcb_Document.save();
return { imported, routedNets, addedPinSilks, addedCorePinSilks, stitchViaCount, movedSilk, cornerChamferMil: cornerCh };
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
) -> dict[str, str]:
    """Export standardized Pinout.csv, BOM.csv, and DRC.json engineering deliverables."""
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
    return {"pinout_csv": str(pinout_csv), "bom_csv": str(bom_csv), "drc_json": str(drc_json)}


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
    """Build a real .eprj3 carrier project from a case JSON spec (or external core .eprj3) and execute full TrueGate sign-off."""
    case_cfg = json.loads(case_file.read_text("utf-8-sig"))
    case_id = case_cfg["case_id"]
    spec, profile, socket_part = _load_core_board(case_cfg["core_board"])
    ext_core = core_eprj3 or (Path(case_cfg["core_eprj3"]) if case_cfg.get("core_eprj3") else None)
    extracted_from_external = None
    if ext_core is not None:
        ext_spec = extract_core_board_spec(ext_core)
        # Adopt exact physical pad (x, y) coordinates, board dimensions & holes from external .eprj3,
        # while preserving MCU electrical signal names if the external board uses custom/blank header nets.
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

    # 1. Solve exact mating coordinates & LockGuard fingerprint
    mated = solve_mating(spec, origin_x, origin_y, rotation_deg=0.0, mount=mount)

    # 2. Orchestrate conflict-free pins & verified BOMGuard-checked onboard BOM
    orch = orchestrate_modules(profile, case_cfg["modules"])
    if not orch["audit"]["passed"]:
        raise RuntimeError(f"Pin orchestration failed audit: {orch['audit']}")
    if not orch["bom_guard"]["passed"]:
        raise RuntimeError(f"BOMGuard reliability/derating audit failed: {orch['bom_guard']}")

    # 3. Map core-board signals onto H_LEFT / H_RIGHT pins (only active rails/signals with >=2 pins on carrier!)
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

    # 4. Prepare 2-page engineer-grade schematic & 100% BOM-aligned PCB placements
    # Page 1: Core sockets + Power bulk filter + Power indicator circuit (R_LED -> D_PWR with verified polarity Pin2=A, Pin1=K)
    sch_parts: list[dict[str, Any]] = [
        {"ref": "H_LEFT", "page": 1, **socket_part, "schX": 220, "schY": 420, "pinNets": hdr_pin_nets["H_LEFT"]},
        {"ref": "H_RIGHT", "page": 1, **socket_part, "schX": 520, "schY": 420, "pinNets": hdr_pin_nets["H_RIGHT"]},
        {"ref": "C_BULK", "page": 1, **VERIFIED_ONBOARD_PARTS["CAP_10UF"], "schX": 780, "schY": 520, "pinNets": {"1": "3V3", "2": "GND"}},
        # R_LED.1=3V3, R_LED.2=PWR_LED_A -> solid wire -> D_PWR.2(Anode, facing left at schRot=180), D_PWR.1(Cathode)=GND
        {"ref": "R_LED", "page": 1, **VERIFIED_ONBOARD_PARTS["RES_1K"], "schX": 780, "schY": 320, "pinNets": {"1": "3V3", "2": "PWR_LED_A"}, "directWirePins": ["2"]},
        {"ref": "D_PWR", "page": 1, **VERIFIED_ONBOARD_PARTS["LED_GREEN"], "schX": 920, "schY": 320, "schRot": 180, "pinNets": {"2": "PWR_LED_A", "1": "GND"}, "directWirePins": ["2"]},
    ]
    sch_direct_links = [
        {"page": 1, "fromRef": "R_LED", "fromPin": "2", "toRef": "D_PWR", "toPin": "2", "net": "PWR_LED_A"},
    ]

    proj = mated["projection_keepout"]
    left_wing_x = proj["min_x_mil"] - 850.0
    right_wing_x = proj["max_x_mil"] + 850.0
    left_y = proj["max_y_mil"] - 250.0
    right_y = proj["max_y_mil"] - 250.0

    # Place Page 1 power bay neatly aligned at lower-left wing
    pcb_placements: list[dict[str, Any]] = [
        {"ref": "C_BULK", "x": left_wing_x, "y": proj["min_y_mil"] + 260.0, "rot": 0},
        {"ref": "R_LED", "x": left_wing_x, "y": proj["min_y_mil"] + 110.0, "rot": 0},
        {"ref": "D_PWR", "x": left_wing_x, "y": proj["min_y_mil"] - 40.0, "rot": 0},
    ]
    placed_for_interference: list[dict[str, Any]] = []

    # Page 2: Functional-zone placement (isolate noisy PWM/motor on Left Wing vs sensitive ADC on Right Wing)
    # + dedicated 100nF decoupling capacitor directly above Pin1(3V3)/Pin2(GND) of EACH module header!
    left_count = 0
    right_count = 0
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
            wing = 0 if left_count <= right_count else 1

        if wing == 0:
            px, py = left_wing_x, left_y
            left_y -= 650.0
            left_count += 1
        else:
            px, py = right_wing_x, right_y
            right_y -= 650.0
            right_count += 1
        # Close decoupling directly over Pin 1 (3V3) & Pin 2 (GND) of the horizontal header
        dec_x = px - (n_pins - 2) * 50.0
        pcb_placements.append({"ref": ref, "x": px, "y": py, "rot": 0})
        pcb_placements.append({"ref": dec_ref, "x": dec_x, "y": py + 160.0, "rot": 0})
        placed_for_interference.append({"ref": ref, "x_mil": px, "y_mil": py, "height_mm": 8.5, "layer": mated["carrier_layer"]})

    # Add onboard verified I2C pull-ups (Page 2) aligned neatly at lower-right wing
    has_i2c = any(m["type"].upper() == "I2C" for m in case_cfg["modules"])
    if has_i2c:
        sch_parts.append({"ref": "R_SCL", "page": 2, **VERIFIED_ONBOARD_PARTS["RES_10K"], "schX": 900, "schY": 520, "pinNets": {"1": "3V3", "2": "I2C1_SCL"}})
        sch_parts.append({"ref": "R_SDA", "page": 2, **VERIFIED_ONBOARD_PARTS["RES_10K"], "schX": 900, "schY": 360, "pinNets": {"1": "3V3", "2": "I2C1_SDA"}})
        pcb_placements.append({"ref": "R_SCL", "x": right_wing_x, "y": proj["min_y_mil"] + 250.0, "rot": 0})
        pcb_placements.append({"ref": "R_SDA", "x": right_wing_x, "y": proj["min_y_mil"] + 80.0, "rot": 0})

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
    corner_chamfer_mil = float(case_cfg.get("corner_chamfer_mil", 100.0))
    board_rect = [
        round(left_wing_x - 420.0, 1),
        round(proj["min_y_mil"] - 500.0, 1),
        round(right_wing_x + 420.0, 1),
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
                "cornerChamferMil": corner_chamfer_mil,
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
                "leftCorridorX": round(proj["min_x_mil"] - 210.0, 1),
                "rightCorridorX": round(proj["max_x_mil"] + 210.0, 1),
            },
            timeout_sec=220,
        )

    # Coordinate lock across ALL mating socket pins
    coord_lock = dict(mated["lock_guard"])
    coord_lock["pins"] = [
        {**p, "signal": hdr_pin_nets[p["key"].split(".")[0]].get(p["key"].split(".")[1], "")}
        for p in mated["lock_guard"]["pins"]
    ]

    # Build expected physical PCB LCSC BOM counts for strict BOM-to-PCB reconciliation
    expected_bom_counts: dict[str, int] = {}
    for p in sch_parts:
        lcsc = p.get("lcsc")
        if lcsc:
            expected_bom_counts[lcsc] = expected_bom_counts.get(lcsc, 0) + 1

    # 6. Run real two-session reopen TrueGate + LockGuard + RF Keepout + BOM-to-PCB verification
    gate_report = run_true_gate(
        eprj3,
        lock_guard_baseline=coord_lock,
        expected_bom_lcsc=expected_bom_counts,
        rf_antenna_keepout=mated.get("antenna_keepout"),
        eda_exe=eda_exe,
        work_dir=base_out,
    )

    # 6b. Export standardized engineering deliverables (Pinout.csv, BOM.csv, DRC.json)
    deliverables = _write_deliverables(base_out, mated, hdr_pin_nets, sch_parts, gate_report)

    # 7. Optional Case 02 fault-injection & automated rollback verification
    fault_demo = None
    if case_cfg.get("run_fault_injection_demo"):
        fault_demo = _run_fault_injection_demo(exe, eprj3, pcb_uuid, spec, profile, mated, coord_lock, expected_bom_counts, base_out)

    return {
        "case_id": case_id,
        "eprj3": str(eprj3),
        "external_core_eprj3": extracted_from_external,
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

    # Automated rollback of unauthorized locked header drift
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
