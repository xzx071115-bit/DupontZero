"""Minimal stdlib wrapper for JLCEDA Pro headless CLI (open / invoke / session / format validate)."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from typing import Any, Iterator
import uuid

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
    sid = None
    for attempt in range(2):
        try:
            sid = run_cli(exe, *open_args, timeout=timeout)["sessionId"]
            break
        except RuntimeError as exc:
            if "REQUEST_TIMEOUT" not in str(exc) or attempt == 1:
                raise
            # Clean up any half-opened headless CLI session for this exact path before retrying
            target = str(project_eprj3.resolve()) if project_eprj3 else None
            try:
                for s in run_cli(exe, "session", "list", timeout=15):
                    if s.get("origin") == "cli" and s.get("status") == "alive" and (target is None or s.get("path") == target):
                        run_cli(exe, "session", "abort", "--session", s["sessionId"], timeout=15)
            except Exception:
                pass
            time.sleep(1.5)
    assert sid is not None
    try:
        yield sid
    finally:
        try:
            run_cli(exe, "session", "close", "--session", sid, "--destroy", "true", timeout=30)
        except Exception:
            try:
                run_cli(exe, "session", "abort", "--session", sid, timeout=15)
            except Exception:
                pass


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


def validate_source(exe: str, doc_path: Path, lenient: bool = True) -> Any:
    args = ["format", "validate", "--file", str(doc_path.resolve())]
    if lenient:
        args.extend(["--lenient", "true"])
    return run_cli(exe, *args, timeout=30)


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


JS_INIT_BLANK_PROJECT = r"""
const name = __CLI__.args.name;
const sleep = ms => new Promise(r => setTimeout(r, ms));
let info;
for (let i = 0; i < 80; i++) {
  await eda.dmt_Project.waitForReady();
  info = await eda.dmt_Project.getCurrentProjectInfo();
  if (info?.friendlyName === name) break;
  await sleep(300);
}
if (info?.friendlyName !== name) throw Error("Project did not load: " + name);
let boards = [], pcbs = [], schs = [], pages = [];
for (let i = 0; i < 20; i++) {
  [boards, pcbs, schs, pages] = await Promise.all([
    eda.dmt_Board.getAllBoardsInfo(),
    eda.dmt_Pcb.getAllPcbsInfo(),
    eda.dmt_Schematic.getAllSchematicsInfo(),
    eda.dmt_Schematic.getAllSchematicPagesInfo(),
  ]);
  if (boards.length && pcbs.length && schs.length && pages.length) break;
  await sleep(300);
}
let board = boards[0]?.name;
const sch = schs[0]?.uuid || await eda.dmt_Schematic.createSchematic(board);
await eda.dmt_Project.waitForReady();
const pcb = pcbs[0]?.uuid || await eda.dmt_Pcb.createPcb(board);
await eda.dmt_Project.waitForReady();
if (!board) {
  board = await eda.dmt_Board.createBoard(sch, pcb);
  await eda.dmt_Project.waitForReady();
}
pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
if (!pages.length) {
  await eda.dmt_Schematic.createSchematicPage(sch);
  await eda.dmt_Project.waitForReady();
  pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
}
for (const [docId, saveFn] of [[pages[0].uuid, () => eda.sch_Document.save()], [pcb, () => eda.pcb_Document.save()]]) {
  const tab = await eda.dmt_EditorControl.openDocument(docId);
  await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000);
  await saveFn();
}
return { board, schematic: sch, pcb, pages: pages.map(p => p.uuid) };
"""


def create_blank_project(target_dir: Path, eda_exe: str | None = None) -> Path:
    """Create and disk-sync a valid folder-format .eprj3 project via headless JLCEDA Pro."""
    dest = target_dir.resolve()
    if dest.exists():
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    exe = find_cli(eda_exe)
    owner = uuid.uuid4().hex
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    profile: dict[str, Any] = {k: {} for k in ("boards", "schematics", "sheets", "pcbs", "panels", "blockSymbols", "simSchematics", "simulations")}
    profile["owner"] = {"uuid": owner}
    index = {
        "name": dest.name, "owner_uuid": owner, "creator_uuid": owner, "modifier_uuid": owner,
        "created_at": now, "updated_at": now, "content": "", "archive": False,
        "cbb_project": 0, "thumb": "", "ticket": 1, "g_ticket": 1, "boards": [],
        "block_symbol_attrs_groups": {}, "default_sheet": "", "branch_uuid": "",
        "pcb_count": 0, "format": "folder", "profile": profile,
        "config": {"defaultSheet": "", "settings": {}},
    }
    for attempt in range(2):
        with tempfile.TemporaryDirectory(prefix=".dz-new-", dir=dest.parent) as tmp:
            stage = Path(tmp) / dest.name
            (stage / "sch").mkdir(parents=True)
            (stage / "pcb").mkdir(parents=True)
            eprj = stage / f"{dest.name}.eprj3"
            eprj.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                with headless_session(exe, eprj) as sid:
                    invoke_js(exe, sid, JS_INIT_BLANK_PROJECT, {"name": dest.name}, timeout_sec=75)
                    for _ in range(40):
                        if list(stage.rglob("*.esch2")) and list(stage.rglob("*.epcb2")):
                            break
                        time.sleep(0.25)
                if not list(stage.rglob("*.esch2")) or not list(stage.rglob("*.epcb2")):
                    raise RuntimeError("JLCEDA Pro did not flush .esch2/.epcb2 to disk")
                shutil.copytree(stage, dest)
                return dest / f"{dest.name}.eprj3"
            except RuntimeError as exc:
                if "REQUEST_TIMEOUT" not in str(exc) or attempt == 1:
                    raise
                time.sleep(1.5)
    raise RuntimeError("Unreachable")
