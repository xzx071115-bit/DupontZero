"""CLI entry point: python -m dupontzero [doctor|selftest|true-gate]."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .carrier_builder import build_and_verify_case
from .core_extractor import extract_core_board_spec
from .eda_cli import doctor
from .fab_exporter import export_and_verify_fab
from .fab_exporter import run_selftest as fab_selftest
from .mate_solver import run_selftest as mate_selftest
from .mate_solver import solve_mating
from .pin_orchestrator import run_selftest as pin_selftest
from .render_evidence import export_project_evidence
from .report_html import generate_html_report
from .true_gate import run_selftest as gate_selftest
from .true_gate import run_true_gate
from .vendor_bench import run_vendor_benchmark


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dupontzero", description="DupontZero: JLCEDA Pro core-board carrier/shield Agent")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_doc = sub.add_parser("doctor", help="Probe local JLCEDA Pro CLI installation and run mode")
    p_doc.add_argument("--eda", default=None, help="Explicit path to lceda-pro.exe")

    sub.add_parser("selftest", help="Run deterministic mating mirror, LockGuard, wiring audit, and DFM unit tests")

    p_gate = sub.add_parser("true-gate", help="Run two-session reopen true-connectivity & DFM gate on a .eprj3 project")
    p_gate.add_argument("project", type=Path, help="Path to target .eprj3 file")
    p_gate.add_argument("--lock", type=Path, default=None, help="Optional LockGuard baseline JSON file")
    p_gate.add_argument("--eda", default=None, help="Explicit path to lceda-pro.exe")
    p_gate.add_argument("--out", type=Path, default=None, help="Optional path to save JSON report")

    p_case = sub.add_parser("run-case", help="Build and verify a carrier board .eprj3 from cases/<name>.json")
    p_case.add_argument("case", help="Case name (e.g. case01_stm32_carrier) or path to JSON")
    p_case.add_argument("--core-eprj3", type=Path, default=None, help="Optional external core-board .eprj3 to extract exact headers from")
    p_case.add_argument("--eda", default=None, help="Explicit path to lceda-pro.exe")
    p_case.add_argument("--out", type=Path, default=None, help="Output work directory")
    p_case.add_argument("--html", type=Path, default=None, help="Optional path to write offline HTML/SVG interactive report")

    p_bench = sub.add_parser("bench", help="Run standardized 4-task benchmark (T1-T4 + self-heal) across LLM vendors")
    p_bench.add_argument("--config", type=Path, default=Path("benchmarks/vendors.local.json"), help="Vendor config JSON")
    p_bench.add_argument("--out", type=Path, default=Path("benchmarks/latest_results.json"), help="Output report JSON")
    p_bench.add_argument("--md-out", type=Path, default=None, help="Optional Markdown leaderboard output path")
    p_bench.add_argument("--dry-run", action="store_true", help="Zero-cost offline mock run exercising all 4 protocols, parsers & self-heal loop")

    p_ext = sub.add_parser("extract-core", help="Extract CoreBoardSpec & LockGuard directly from any external .eprj3/.epcb2")
    p_ext.add_argument("source", type=Path, help="Path to external core-board .eprj3 or .epcb2")
    p_ext.add_argument("--headers", default=None, help="Optional comma-separated header refs, e.g. H_LEFT,H_RIGHT")
    p_ext.add_argument("--mount", choices=["top_plug", "bottom_plug"], default="top_plug")
    p_ext.add_argument("--out", type=Path, default=None, help="Optional JSON output path")

    p_ren = sub.add_parser("render-evidence", help="Export native JLCEDA Pro schematic & PCB 2D/3D PNG renders")
    p_ren.add_argument("project", type=Path, help="Path to target .eprj3 file")
    p_ren.add_argument("--out", type=Path, default=Path("docs/assets/evidence"), help="Output directory for PNG renders")
    p_ren.add_argument("--prefix", default=None, help="Filename prefix (defaults to project stem)")
    p_ren.add_argument("--no-sch", action="store_true", help="Skip schematic sheet exports")
    p_ren.add_argument("--eda", default=None, help="Explicit path to lceda-pro.exe")

    p_fab = sub.add_parser("export-fab", help="Export JLCPCB-ready Gerber.zip + PickAndPlace CPL + Official BOM and cross-verify soldermask/drills")
    p_fab.add_argument("project", type=Path, help="Path to target .eprj3 file")
    p_fab.add_argument("--out", type=Path, default=Path("work/fab"), help="Output directory for fabrication files")
    p_fab.add_argument("--prefix", default=None, help="Filename prefix (defaults to project stem)")
    p_fab.add_argument("--layers", type=int, default=None, help="Expected copper layer count (2/4/6/8)")
    p_fab.add_argument("--eda", default=None, help="Explicit path to lceda-pro.exe")

    args = parser.parse_args(argv)
    if args.cmd == "doctor":
        print(json.dumps(doctor(args.eda), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "selftest":
        out = {
            "mate_solver": mate_selftest(),
            "pin_orchestrator": pin_selftest(),
            "true_gate": gate_selftest(),
            "fab_exporter": fab_selftest(),
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "true-gate":
        lock_data = json.loads(args.lock.read_text("utf-8-sig")) if args.lock else None
        if isinstance(lock_data, dict) and "lock_guard" in lock_data:
            lock_data = lock_data["lock_guard"]
        report = run_true_gate(args.project, lock_guard_baseline=lock_data, eda_exe=args.eda)
        text = json.dumps(report, ensure_ascii=False, indent=2)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(text, encoding="utf-8")
        print(text)
        return 0 if report["gate_passed"] else 2
    if args.cmd == "run-case":
        cpath = Path(args.case)
        if not cpath.is_file():
            cpath = Path("cases") / (args.case if args.case.endswith(".json") else f"{args.case}.json")
        report = build_and_verify_case(cpath, out_dir=args.out, eda_exe=args.eda, core_eprj3=args.core_eprj3)
        if args.html:
            html_path = generate_html_report(report, args.html)
            report["html_report"] = str(html_path)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        ok = report["true_gate"]["gate_passed"]
        if report.get("fault_injection_demo"):
            fd = report["fault_injection_demo"]
            ok = ok and fd["fault_A_mirror_swap_blocked"] and fd["fault_D_live_drift_blocked"] and fd["fault_D_rollback_recovered_pass"]
        return 0 if ok else 2
    if args.cmd == "bench":
        summary = run_vendor_benchmark(args.config, out_path=args.out, md_out_path=args.md_out, dry_run=args.dry_run)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if summary["passed_vendor_count"] > 0 else 2
    if args.cmd == "extract-core":
        refs = [x.strip() for x in args.headers.split(",")] if args.headers else None
        spec = extract_core_board_spec(args.source, header_refs=refs)
        solved = solve_mating(spec, origin_x_mil=1600.0, origin_y_mil=1600.0, mount=args.mount)
        text = json.dumps(solved, ensure_ascii=False, indent=2)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(text, encoding="utf-8")
        print(text)
        return 0
    if args.cmd == "render-evidence":
        res = export_project_evidence(
            args.project,
            args.out,
            prefix=args.prefix,
            include_sch=not args.no_sch,
            eda_exe=args.eda,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["exported"] else 2
    if args.cmd == "export-fab":
        res = export_and_verify_fab(
            args.project,
            args.out,
            prefix=args.prefix,
            expected_copper_layers=args.layers,
            eda_exe=args.eda,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["fab_audit"]["passed"] else 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
