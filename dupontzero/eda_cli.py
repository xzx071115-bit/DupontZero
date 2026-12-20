"""Minimal stdlib wrapper for JLCEDA Pro headless CLI (open / invoke / session / format validate)."""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Any, Iterator

CANDIDATE_PATHS = (
    r"%LOCALAPPDATA%\Programs\lceda-pro\lceda-pro.exe",
    r"C:\Program Files\lceda-pro\lceda-pro.exe",
    r"D:\嘉立创\lceda-pro\lceda-pro.exe",
)


def find_cli(explicit: str | None = None) -> str:
    raw = explicit or os.getenv("LCEDA_CLI")
    if raw:
        p = Path(os.path.expandvars(raw)).expanduser()
        if p.is_file():
            return str(p.resolve())
        raise FileNotFoundError(f"LCEDA_CLI does not exist: {p}")
    if hit := shutil.which("lceda-pro.exe"):
        return str(Path(hit).resolve())
    for tmpl in CANDIDATE_PATHS:
        p = Path(os.path.expandvars(tmpl))
        if p.is_file():
            return str(p.resolve())
    raise FileNotFoundError("Cannot locate lceda-pro.exe; set LCEDA_CLI or add JLCEDA Pro to PATH.")


def run_cli(exe: str, *args: str, stdin_text: str | None = None, timeout: int = 120) -> Any:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(
        [exe, *args],
        input=None if stdin_text is None else stdin_text.encode("utf-8"),
        capture_output=True,
        timeout=timeout,
        creationflags=flags,
    )
    out = proc.stdout.decode("utf-8-sig", errors="replace").strip()
    err = proc.stderr.decode("utf-8-sig", errors="replace").strip()
    try:
        payload = json.loads(out)
    except ValueError as exc:
        detail = err[-800:] or out[-800:] or f"exit={proc.returncode}"
        raise RuntimeError(f"Non-JSON CLI reply from {' '.join(args[:2])}: {detail}") from exc
    if not payload.get("ok") or proc.returncode != 0:
        raise RuntimeError(f"JLCEDA CLI error ({' '.join(args[:2])}): {json.dumps(payload.get('error'), ensure_ascii=False)}")
    return payload.get("value")


def doctor(explicit: str | None = None) -> dict[str, Any]:
    exe = find_cli(explicit)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    help_proc = subprocess.run([exe, "--help"], capture_output=True, timeout=15, creationflags=flags)
    banner = (help_proc.stdout.decode("utf-8-sig", errors="replace") + "\n" + help_proc.stderr.decode("utf-8-sig", errors="replace")).strip().splitlines()
    version_line = next((ln.strip() for ln in banner if "JLCEDA Pro" in ln), "unknown")
    probe = run_cli(exe, "doctor", timeout=30)
    mode = run_cli(exe, "mode", "query", timeout=15)
    return {"executable": exe, "version": version_line, "doctor": probe, "mode": mode}


@contextmanager
def headless_session(exe: str, project_eprj3: Path | None = None, timeout: int = 120) -> Iterator[str]:
    open_args = ["open", "--headless", "true"]
    if project_eprj3 is not None:
        open_args.extend(["--path", str(project_eprj3.resolve())])
    sid = run_cli(exe, *open_args, timeout=timeout)["sessionId"]
    try:
        yield sid
    finally:
        try:
            run_cli(exe, "session", "close", "--session", sid, "--destroy", "true", timeout=30)
        except Exception:
            run_cli(exe, "session", "abort", "--session", sid, timeout=15)


def invoke_js(exe: str, session_id: str, js_code: str, args: dict[str, Any] | None = None, timeout_sec: int = 120) -> Any:
    return run_cli(
        exe,
        "invoke",
        "--session",
        session_id,
        "--code-file",
        "-",
        "--args",
        json.dumps(args or {}, ensure_ascii=False),
        "--timeout",
        str(timeout_sec * 1000),
        stdin_text=js_code,
        timeout=timeout_sec + 15,
    )


def validate_source(exe: str, doc_path: Path) -> Any:
    return run_cli(exe, "format", "validate", "--path", str(doc_path.resolve()), timeout=30)


@contextmanager
def private_project_copy(source_eprj3: Path, parent_dir: Path | None = None) -> Iterator[Path]:
    src = source_eprj3.resolve()
    if not src.is_file() or src.suffix.lower() != ".eprj3":
        raise ValueError(f"Expected an existing .eprj3 file, got: {src}")
    base = (parent_dir or Path.cwd() / "work").resolve()
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".dz-copy-", dir=base) as tmp:
        dst_dir = Path(tmp) / src.parent.name
        shutil.copytree(src.parent, dst_dir)
        yield dst_dir / src.name
