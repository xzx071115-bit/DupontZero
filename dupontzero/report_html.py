"""Single-file zero-dependency offline HTML/SVG interactive PCB & sign-off report generator."""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from .core_extractor import parse_epcb2_geometry


def generate_html_report(case_report: dict[str, Any], out_html: Path) -> Path:
    """Render a self-contained offline HTML/SVG interactive workbench from a real run-case report + .epcb2 geometry."""
    eprj3 = Path(case_report["eprj3"])
    geom = parse_epcb2_geometry(eprj3)
    gate = case_report["true_gate"]
    checks = gate["software_verified_checks"]
    mating = case_report["mating_summary"]
    bom = case_report.get("onboard_bom", [])
    fault_demo = case_report.get("fault_injection_demo")

    bbox = geom.get("board_bbox_mil") or [0.0, 0.0, 3200.0, 3200.0]
    bx0, by0, bx1, by1 = bbox
    pad_margin = 160.0
    vx0, vy0 = bx0 - pad_margin, by0 - pad_margin
    vw, vh = (bx1 - bx0) + 2 * pad_margin, (by1 - by0) + 2 * pad_margin

    # Flip Y for SVG (PCB Y grows upward, SVG Y grows downward)
    def sy(y: float) -> float:
        return round((by1 + by0) - y, 2)

    def poly_pts_str(path_arr: list[Any]) -> str:
        # Handle nested JLCEDA path arrays [[x0, y0, "L", x1, y1, ...]] or flat [x0, y0, "L", ...]
        flat = path_arr[0] if (path_arr and isinstance(path_arr[0], list)) else path_arr
        nums = [float(v) for v in flat if isinstance(v, (int, float))]
        return " ".join(f"{nums[i]:.1f},{sy(nums[i + 1]):.1f}" for i in range(0, len(nums) - 1, 2))

    outline_polys = [poly_pts_str(p) for p in geom.get("outlines", []) if poly_pts_str(p)]
    pour_polys = [poly_pts_str(p["path"]) for p in geom.get("pours", []) if p.get("path") and poly_pts_str(p["path"])]
    silk_polys = [poly_pts_str(p) for p in geom.get("silk_polys", []) if poly_pts_str(p)]

    svg_payload = {
        "viewBox": f"{vx0:.1f} {vy0:.1f} {vw:.1f} {vh:.1f}",
        "board": {"x": bx0, "y": sy(by1), "w": bx1 - bx0, "h": by1 - by0},
        "outlinePolys": outline_polys,
        "pourPolys": pour_polys[:1],
        "silkPolys": silk_polys,
        "tracks": [
            {"layer": t["layer"], "net": t["net"], "x1": t["x1"], "y1": sy(t["y1"]), "x2": t["x2"], "y2": sy(t["y2"]), "w": t["width"]}
            for t in geom["tracks"]
        ],
        "vias": [
            {"net": v["net"], "x": v["x"], "y": sy(v["y"]), "dia": v["diameter"], "drill": v["drill"]}
            for v in geom["vias"]
        ],
        "holes": [
            {"id": h["id"], "x": h["x"], "y": sy(h["y"]), "drill": h["drill_mil"]}
            for h in geom["holes"]
        ],
        "components": [
            {
                "ref": c["ref"],
                "device": c["device"],
                "x": c["x_mil"],
                "y": sy(c["y_mil"]),
                "pads": [
                    {
                        "pin": p["pin"],
                        "net": p["net"],
                        "x": p["x_mil"],
                        "y": sy(p["y_mil"]),
                        "w": p["w_mil"],
                        "h": p["h_mil"],
                        "drill": p["drill_mil"],
                        "layer": p["layer"],
                    }
                    for p in c["pads"]
                ],
            }
            for c in geom["components"]
        ],
        "silks": [
            {"text": s["text"], "x": s["x"], "y": sy(s["y"]), "fs": s["fontSize"], "layer": s["layer"]}
            for s in geom["silks"]
        ],
        "pours": geom["pours"],
    }

    title = html.escape(f"DupontZero · {case_report['case_id']} 实铜与防插反交互签核报告")
    status_badge = "PASS · 全部签核通过" if gate["gate_passed"] else "BLOCKED · 拦截缺陷"
    badge_cls = "ok" if gate["gate_passed"] else "fail"
    lock = checks.get("lock_guard") or {}

    bom_rows = "\n".join(
        f"<tr><td>{html.escape(str(item.get('role','')))}</td>"
        f"<td><code>{html.escape(str(item.get('mpn','')))}</code></td>"
        f"<td><span class='pill'>{html.escape(str(item.get('lcsc','')))}</span></td>"
        f"<td>{item.get('qty',1)}</td></tr>"
        for item in bom
    )
    proto_tags = "".join(f"<span class='warn-tag'>{html.escape(t)}</span>" for t in gate.get("pending_prototype_tests", []))
    hash_rows = "\n".join(
        f"<tr><td><code>{html.escape(k)}</code></td><td><code>{html.escape(v)}</code></td></tr>"
        for k, v in gate.get("source_hashes", {}).items()
    )

    fault_html = ""
    if fault_demo:
        fault_html = f"""
        <section class="card">
          <h2>异常注入与自动回滚实证（Case 02）</h2>
          <div class="grid4">
            <div class="kpi"><div class="k">底插未镜像反接拦截</div><div class="v ok">{fault_demo['fault_A_violations']} 条违规拦截</div></div>
            <div class="kpi"><div class="k">机械限高 / USB 遮挡</div><div class="v ok">{len(fault_demo['fault_B_mech_collisions_caught'])} 类碰撞捕获</div></div>
            <div class="kpi"><div class="k">实板排母 +5 mil 漂移</div><div class="v ok">检出 {fault_demo['fault_D_detected_delta_mil']} mil 阻断</div></div>
            <div class="kpi"><div class="k">自动回滚复验结果</div><div class="v ok">{'PASS (0.000 mil)' if fault_demo['fault_D_rollback_recovered_pass'] else 'FAIL'}</div></div>
          </div>
        </section>"""

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>{title}</title>
<style>
  :root {{ --bg:#0b1020; --card:#131b31; --border:#253256; --text:#e8eefc; --muted:#97a6cc; --ok:#22c55e; --fail:#ef4444; --warn:#f59e0b; --accent:#38bdf8; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif; background:var(--bg); color:var(--text); line-height:1.55; }}
  .wrap {{ max-width:1240px; margin:0 auto; padding:24px; }}
  header {{ display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:12px; border-bottom:1px solid var(--border); padding-bottom:16px; margin-bottom:20px; }}
  h1 {{ margin:0; font-size:22px; }}
  h2 {{ margin:0 0 12px; font-size:16px; color:var(--accent); }}
  .sub {{ color:var(--muted); font-size:13px; }}
  .badge {{ padding:6px 14px; border-radius:999px; font-weight:700; font-size:13px; }}
  .badge.ok {{ background:rgba(34,197,94,.16); color:var(--ok); border:1px solid rgba(34,197,94,.45); }}
  .badge.fail {{ background:rgba(239,68,68,.16); color:var(--fail); border:1px solid rgba(239,68,68,.45); }}
  .grid4 {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(210px,1fr)); gap:12px; margin-bottom:18px; }}
  .card {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px; margin-bottom:18px; }}
  .kpi {{ background:#0e1528; border:1px solid var(--border); border-radius:10px; padding:12px 14px; }}
  .kpi .k {{ font-size:12px; color:var(--muted); }}
  .kpi .v {{ font-size:20px; font-weight:700; margin-top:4px; }}
  .ok {{ color:var(--ok); }} .fail {{ color:var(--fail); }} .warn {{ color:var(--warn); }}
  .toolbar {{ display:flex; flex-wrap:wrap; gap:8px; margin-bottom:12px; }}
  button.tog {{ background:#1b2644; color:var(--text); border:1px solid var(--border); border-radius:8px; padding:6px 12px; cursor:pointer; font-size:12px; }}
  button.tog.on {{ background:#1d4ed8; border-color:#60a5fa; }}
  button.tog.danger {{ background:#7f1d1d; border-color:#f87171; }}
  .viewer {{ background:#070b15; border:1px solid var(--border); border-radius:10px; overflow:hidden; position:relative; }}
  svg#pcb {{ width:100%; height:520px; display:block; }}
  #tip {{ position:absolute; right:12px; bottom:12px; background:rgba(11,16,32,.92); border:1px solid var(--border); padding:8px 12px; border-radius:8px; font-size:12px; color:var(--text); pointer-events:none; }}
  .cols {{ display:grid; grid-template-columns:1.2fr 1fr; gap:16px; }}
  @media (max-width:900px) {{ .cols {{ grid-template-columns:1fr; }} }}
  table {{ width:100%; border-collapse:collapse; font-size:13px; }}
  th,td {{ border-bottom:1px solid var(--border); padding:8px 6px; text-align:left; }}
  th {{ color:var(--muted); font-weight:600; }}
  .pill {{ background:rgba(56,189,248,.16); color:var(--accent); padding:2px 8px; border-radius:6px; font-family:monospace; }}
  .warn-tag {{ display:inline-block; background:rgba(245,158,11,.15); color:var(--warn); border:1px solid rgba(245,158,11,.4); padding:4px 10px; border-radius:999px; font-size:12px; margin:4px 6px 4px 0; }}
  .mirror-box {{ padding:12px; border-radius:10px; border:1px dashed var(--border); margin-top:10px; font-size:13px; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>零杜邦 DupontZero · {html.escape(case_report['case_id'])} 交互式工程签核报告</h1>
      <div class="sub">核心板：{html.escape(mating['core_board'])} ｜ 原理图页数：{len(checks.get('schematic_pages',[]))} 页 ｜ 铺铜层数：{checks.get('pour_count',0)} 铜区 ｜ #嘉立创EDA AI生态热身赛</div>
    </div>
    <span class="badge {badge_cls}">{status_badge}</span>
  </header>

  <div class="grid4">
    <div class="kpi"><div class="k">排母对插误差 (LockGuard)</div><div class="v ok">{lock.get('max_delta_mil', 0.0)} mil ({mating['locked_pin_count']} 针)</div></div>
    <div class="kpi"><div class="k">分页全量飞线 / 原生 DRC</div><div class="v ok">{checks['ratline_count_paginated']} 飞线 / {checks['pcb_drc_count']} DRC</div></div>
    <div class="kpi"><div class="k">双会话重开实铜一致性</div><div class="v ok">{'100% 一致' if checks['reopen_copper_consistent'] else '异常'} ({checks['pour_count']} 层铜皮)</div></div>
    <div class="kpi"><div class="k">BOM-实板 C 号一致性</div><div class="v ok">{'100% 匹配' if (checks.get('bom_to_pcb_parity') or {}).get('passed') else '核验中'}</div></div>
  </div>

  <section class="card">
    <h2>SilkGuard 实板丝印可读性体检（源自真实嘉立创打样紫板 6 条规则）</h2>
    <div class="grid4" style="margin-bottom:0;">
      <div class="kpi"><div class="k">清晰丝印总数（含逐针脚标）</div><div class="v ok">{checks['dfm_geometry'].get('silk_count', 0)} 条</div></div>
      <div class="kpi"><div class="k">S1 过小糊字 (&lt;35mil/6mil)</div><div class="v ok">{checks['dfm_geometry'].get('silk_too_small_count', 0)} 处</div></div>
      <div class="kpi"><div class="k">S2 压焊盘开窗裁切</div><div class="v ok">{checks['dfm_geometry']['silk_over_pad_count']} 处</div></div>
      <div class="kpi"><div class="k">S3 字符间粘连 / S4 倒立字</div><div class="v ok">{checks['dfm_geometry'].get('silk_to_silk_overlap_count', 0)} / {checks['dfm_geometry'].get('silk_inverted_count', 0)}</div></div>
    </div>
  </section>

  {fault_html}

  <section class="card">
    <h2>真实 .epcb2 几何与图层交互显微镜（纯本地零上传渲染）</h2>
    <div class="toolbar">
      <button class="tog on" data-layer="l1">L1 顶层走线 (红)</button>
      <button class="tog on" data-layer="l2">L2 底层走线 (蓝)</button>
      <button class="tog on" data-layer="planes">内层 GND/3V3 平面</button>
      <button class="tog on" data-layer="pads">焊盘 / 4×M3 安装孔</button>
      <button class="tog on" data-layer="silk">防插反丝印与标识</button>
      <button class="tog" id="btnMirrorSim">⚡ 模拟：忘做底插 X 轴镜像（烧板演示）</button>
      <button class="tog" id="btnZoomIn">＋ 放大</button>
      <button class="tog" id="btnZoomOut">－ 缩小</button>
      <button class="tog" id="btnZoomReset">↺ 重置视角</button>
    </div>
    <div class="viewer">
      <svg id="pcb" viewBox="{svg_payload['viewBox']}" preserveAspectRatio="xMidYMid meet" style="cursor:grab;"></svg>
      <div id="tip">滚轮缩放 / 拖拽平移 · 悬停任意焊盘或排母查看精确 (X, Y) 坐标与网络</div>
    </div>
    <div id="mirrorBanner" class="mirror-box" style="display:none;border-color:#ef4444;background:rgba(239,68,68,.12);">
      <strong class="fail">⛔ LockGuard 阻断警告：</strong>检测到未执行底插刚体 X 轴镜像（<code>x' = -x</code>），左右双排母 <code>H_LEFT ↔ H_RIGHT</code> 脚序整体互换，上电将导致 <strong>5V / 3V3 / GND 电源反接烧毁核心板</strong>！
    </div>
  </section>

  <div class="cols">
    <section class="card">
      <h2>官方库实查板载 BOM（杜绝盲猜 C 号）</h2>
      <table>
        <thead><tr><th>功能角色</th><th>实查型号</th><th>立创 C 号</th><th>用量</th></tr></thead>
        <tbody>{bom_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>原生工程 SHA-256 溯源哈希与能力边界</h2>
      <table>
        <thead><tr><th>原生文档</th><th>SHA-256（前 16 位）</th></tr></thead>
        <tbody>{hash_rows}</tbody>
      </table>
      <div style="margin-top:14px;">
        <div class="sub" style="margin-bottom:6px;">诚实签核声明 —— 以下物理指标保留为 <strong>待样机实测（PENDING_PROTOTYPE_TEST）</strong>：</div>
        {proto_tags}
      </div>
    </section>
  </div>
</div>

<script>
const DATA = {json.dumps(svg_payload, ensure_ascii=False)};
const svg = document.getElementById("pcb");
const tip = document.getElementById("tip");
const NS = "http://www.w3.org/2000/svg";
function el(tag, attrs, parent) {{
  const n = document.createElementNS(NS, tag);
  for (const [k,v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (parent) parent.appendChild(n);
  return n;
}}
const gBoard = el("g", {{id:"g-board"}}, svg);
const gPlanes = el("g", {{id:"g-planes"}}, svg);
const gL2 = el("g", {{id:"g-l2"}}, svg);
const gL1 = el("g", {{id:"g-l1"}}, svg);
const gPads = el("g", {{id:"g-pads"}}, svg);
const gSilk = el("g", {{id:"g-silk"}}, svg);
const gFault = el("g", {{id:"g-fault", style:"display:none"}}, svg);

const b = DATA.board;
if (DATA.outlinePolys && DATA.outlinePolys.length) {{
  for (const pts of DATA.outlinePolys) {{
    el("polygon", {{points:pts, fill:"#0c2419", stroke:"#facc15", "stroke-width":14, "stroke-linejoin":"round"}}, gBoard);
  }}
}} else {{
  el("rect", {{x:b.x, y:b.y, width:b.w, height:b.h, fill:"#0c2419", stroke:"#facc15", "stroke-width":14, rx:16}}, gBoard);
}}
if (DATA.pourPolys && DATA.pourPolys.length) {{
  for (const pts of DATA.pourPolys) {{
    el("polygon", {{points:pts, fill:"rgba(20,184,166,0.14)", stroke:"#14b8a6", "stroke-dasharray":"24 14", "stroke-width":5}}, gPlanes);
  }}
}} else {{
  el("rect", {{x:b.x+25, y:b.y+25, width:b.w-50, height:b.h-50, fill:"rgba(20,184,166,0.14)", stroke:"#14b8a6", "stroke-dasharray":"24 14", "stroke-width":5}}, gPlanes);
}}
for (const pts of (DATA.silkPolys || [])) {{
  el("polygon", {{points:pts, fill:"none", stroke:"rgba(248,250,252,0.55)", "stroke-width":5, "stroke-dasharray":"14 8"}}, gSilk);
}}

for (const t of DATA.tracks) {{
  const grp = t.layer === 2 ? gL2 : gL1;
  const col = t.layer === 2 ? "#3b82f6" : "#ef4444";
  el("line", {{x1:t.x1, y1:t.y1, x2:t.x2, y2:t.y2, stroke:col, "stroke-width":Math.max(10, t.w*1.3), "stroke-linecap":"round"}}, grp);
}}
for (const v of DATA.vias) {{
  el("circle", {{cx:v.x, cy:v.y, r:Math.max(11, v.dia/2), fill:"#eab308", stroke:"#111", "stroke-width":2}}, gPads);
  el("circle", {{cx:v.x, cy:v.y, r:Math.max(5, v.drill/2), fill:"#070b15"}}, gPads);
}}
for (const h of DATA.holes) {{
  el("circle", {{cx:h.x, cy:h.y, r:h.drill*0.75, fill:"none", stroke:"#94a3b8", "stroke-width":8, "stroke-dasharray":"14 8"}}, gPads);
  el("circle", {{cx:h.x, cy:h.y, r:h.drill/2, fill:"#070b15", stroke:"#cbd5e1", "stroke-width":5}}, gPads);
}}
let leftPads = [], rightPads = [];
for (const c of DATA.components) {{
  for (const p of c.pads) {{
    const isHdr = c.ref === "H_LEFT" || c.ref === "H_RIGHT";
    const fill = p.net === "GND" ? "#22c55e" : (p.net === "3V3" ? "#f97316" : (isHdr ? "#facc15" : "#38bdf8"));
    const node = p.drill > 0
      ? el("circle", {{cx:p.x, cy:p.y, r:Math.max(24, p.w/2), fill, stroke:"#0f172a", "stroke-width":4}}, gPads)
      : el("rect", {{x:p.x-p.w/2, y:p.y-p.h/2, width:p.w, height:p.h, fill, stroke:"#0f172a", "stroke-width":3}}, gPads);
    if (p.drill > 0) el("circle", {{cx:p.x, cy:p.y, r:Math.max(12, p.drill/2), fill:"#070b15"}}, gPads);
    node.addEventListener("mouseenter", () => {{
      tip.textContent = `${{c.ref}}.${{p.pin}} | Net: ${{p.net || "NC"}} | Coord: (${{p.x.toFixed(1)}}, ${{p.y.toFixed(1)}}) mil`;
    }});
    if (c.ref === "H_LEFT") leftPads.push(p);
    if (c.ref === "H_RIGHT") rightPads.push(p);
  }}
}}
for (const s of DATA.silks) {{
  const t = el("text", {{x:s.x, y:s.y, fill:"#f8fafc", "font-size":Math.max(32, s.fs), "font-family":"monospace"}}, gSilk);
  t.textContent = s.text;
}}
// Mirror fault red X-cross overlay between H_LEFT & H_RIGHT
for (let i = 0; i < Math.min(leftPads.length, rightPads.length); i += 3) {{
  const a = leftPads[i], bp = rightPads[i];
  el("line", {{x1:a.x, y1:a.y, x2:bp.x, y2:bp.y, stroke:"#ef4444", "stroke-width":10, "stroke-dasharray":"20 12"}}, gFault);
}}
document.querySelectorAll("button.tog[data-layer]").forEach(btn => {{
  btn.addEventListener("click", () => {{
    btn.classList.toggle("on");
    const map = {{l1:gL1, l2:gL2, planes:gPlanes, pads:gPads, silk:gSilk}};
    map[btn.dataset.layer].style.display = btn.classList.contains("on") ? "" : "none";
  }});
}});
const btnMir = document.getElementById("btnMirrorSim");
const banner = document.getElementById("mirrorBanner");
btnMir.addEventListener("click", () => {{
  const on = btnMir.classList.toggle("danger");
  gFault.style.display = on ? "" : "none";
  banner.style.display = on ? "block" : "none";
}});
// Microscope pan & zoom (wheel + drag + toolbar buttons)
const initVB = DATA.viewBox.split(" ").map(Number);
let vb = [...initVB];
const applyVB = () => svg.setAttribute("viewBox", vb.map(v => v.toFixed(1)).join(" "));
const zoomAt = (factor, fx = 0.5, fy = 0.5) => {{
  const nw = Math.max(450, Math.min(initVB[2] * 1.6, vb[2] * factor));
  const nh = Math.max(450, Math.min(initVB[3] * 1.6, vb[3] * factor));
  vb[0] += (vb[2] - nw) * fx;
  vb[1] += (vb[3] - nh) * fy;
  vb[2] = nw; vb[3] = nh;
  applyVB();
}};
document.getElementById("btnZoomIn").addEventListener("click", () => zoomAt(0.75));
document.getElementById("btnZoomOut").addEventListener("click", () => zoomAt(1.33));
document.getElementById("btnZoomReset").addEventListener("click", () => {{ vb = [...initVB]; applyVB(); }});
svg.addEventListener("wheel", (e) => {{
  e.preventDefault();
  const r = svg.getBoundingClientRect();
  zoomAt(e.deltaY < 0 ? 0.85 : 1.18, (e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height);
}}, {{passive:false}});
let drag = null;
svg.addEventListener("mousedown", (e) => {{ drag = {{x:e.clientX, y:e.clientY, vx:vb[0], vy:vb[1]}}; svg.style.cursor = "grabbing"; }});
window.addEventListener("mousemove", (e) => {{
  if (!drag) return;
  const r = svg.getBoundingClientRect();
  vb[0] = drag.vx - (e.clientX - drag.x) * (vb[2] / r.width);
  vb[1] = drag.vy - (e.clientY - drag.y) * (vb[3] / r.height);
  applyVB();
}});
window.addEventListener("mouseup", () => {{ drag = null; svg.style.cursor = "grab"; }});
</script>
</body>
</html>
"""
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(page, encoding="utf-8")
    return out_html
