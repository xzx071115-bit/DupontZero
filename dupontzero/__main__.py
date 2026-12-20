"""CLI entry point: python -m dupontzero [doctor|selftest]."""
from __future__ import annotations

import argparse
import json
import sys

from .eda_cli import doctor
from .mate_solver import run_selftest as mate_selftest
from .pin_orchestrator import run_selftest as pin_selftest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dupontzero", description="DupontZero: JLCEDA Pro core-board carrier/shield Agent")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_doc = sub.add_parser("doctor", help="Probe local JLCEDA Pro CLI installation and run mode")
    p_doc.add_argument("--eda", default=None, help="Explicit path to lceda-pro.exe")

    sub.add_parser("selftest", help="Run deterministic mating mirror, LockGuard, and wiring audit self-tests")

    args = parser.parse_args(argv)
    if args.cmd == "doctor":
        print(json.dumps(doctor(args.eda), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "selftest":
        out = {"mate_solver": mate_selftest(), "pin_orchestrator": pin_selftest()}
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
