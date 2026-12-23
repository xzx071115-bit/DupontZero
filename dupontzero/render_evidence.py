"""Headless JLCEDA Pro native image evidence exporter (Schematic PNG + PCB Editor / 2D / 3D renders)."""
from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from .eda_cli import find_cli, headless_session, invoke_js

JS_EXPORT_EVIDENCE = r"""
const cfg = __CLI__.args;
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function blobToB64(blob) {
  if (!blob) return null;
  const ab = await blob.arrayBuffer();
  const bytes = new Uint8Array(ab);
  let bin = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  }
  return { mime: blob.type || "image/png", size: bytes.length, b64: btoa(bin) };
}

for (let i = 0; i < 60; i++) {
  await eda.dmt_Project.waitForReady();
  const info = await eda.dmt_Project.getCurrentProjectInfo();
  if (info?.friendlyName) break;
  await sleep(300);
}

const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const out = {};

if (cfg.includeSch !== false) {
  for (let i = 0; i < pages.length; i++) {
    const tab = await eda.dmt_EditorControl.openDocument(pages[i].uuid);
    await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000);
    await sleep(500);
    let img = null;
    try {
      const f = await eda.sch_ManufactureData.getExportDocumentFile(`sch_p${i + 1}.png`, "PNG", {}, "Current Schematic Page");
      img = await blobToB64(f);
    } catch {}
    if (!img || img.size < 2000) {
      try { await eda.dmt_EditorControl.zoomToAllPrimitives(tab); } catch {}
      await sleep(500);
      img = await blobToB64(await eda.dmt_EditorControl.getCurrentRenderedAreaImage(tab));
    }
    out[`sch_p${i + 1}`] = img;
  }
}

if (pcbs.length) {
  const pcbTab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
  await eda.dmt_EditorControl.waitForDocumentReady(pcbTab, 20000);
  try { await eda.dmt_EditorControl.zoomToAllPrimitives(pcbTab); } catch {}
  await sleep(700);
  out.pcb_editor = await blobToB64(await eda.dmt_EditorControl.getCurrentRenderedAreaImage(pcbTab));

  if (cfg.include2d !== false) {
    const tab2d = await eda.dmt_EditorControl.openPcb2DPreview(pcbTab);
    if (tab2d) {
      await eda.dmt_EditorControl.waitForDocumentReady(tab2d, 25000);
      await sleep(2000);
      out.pcb_2d = await blobToB64(await eda.dmt_EditorControl.getCurrentRenderedAreaImage(tab2d));
    }
  }

  if (cfg.include3d !== false) {
    const tab3d = await eda.dmt_EditorControl.openPcb3DPreview(pcbTab);
    if (tab3d) {
      await eda.dmt_EditorControl.waitForDocumentReady(tab3d, 25000);
      await sleep(3500);
      out.pcb_3d = await blobToB64(await eda.dmt_EditorControl.getCurrentRenderedAreaImage(tab3d));
    }
  }
}

return out;
"""


def export_project_evidence(
    project_eprj3: Path,
    out_dir: Path,
    prefix: str | None = None,
    include_sch: bool = True,
    include_2d: bool = True,
    include_3d: bool = True,
    eda_exe: str | None = None,
) -> dict[str, Any]:
    """Export real native JLCEDA Pro PNG evidence (schematic sheets + PCB editor / 2D / 3D previews)."""
    src = project_eprj3.resolve()
    if not src.is_file() or src.suffix.lower() != ".eprj3":
        raise FileNotFoundError(f"Expected existing .eprj3 project file, got: {src}")
    out_dir.mkdir(parents=True, exist_ok=True)
    tag = prefix or src.stem
    exe = find_cli(eda_exe)
    saved: dict[str, dict[str, Any]] = {}
    with headless_session(exe, src) as sid:
        res = invoke_js(
            exe,
            sid,
            JS_EXPORT_EVIDENCE,
            {"includeSch": include_sch, "include2d": include_2d, "include3d": include_3d},
            timeout_sec=120,
        )
    for key, item in (res or {}).items():
        if isinstance(item, dict) and item.get("b64"):
            raw = base64.b64decode(item["b64"])
            ext = "zip" if raw[:2] == b"PK" else "png"
            dest = out_dir / f"{tag}_{key}.{ext}"
            dest.write_bytes(raw)
            saved[key] = {"path": str(dest), "bytes": len(raw), "mime": item.get("mime", "image/png")}
    return {"project": str(src), "prefix": tag, "exported": saved}
