"""Unified zero-dependency multi-vendor LLM Agent benchmark harness (4 tasks, self-healing loop, token/latency metrics, Markdown leaderboard & --dry-run)."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import time
from typing import Any, Callable
import urllib.error
import urllib.request

from .carrier_builder import _load_core_board, resolve_design_profile
from .mate_solver import solve_mating, verify_lock_guard
from .pin_orchestrator import audit_wiring, esp32s3_devkitc1_profile, orchestrate_modules, stm32f103c8t6_profile

BENCHMARK_VERSION = "0.3.0"

SYSTEM_PROMPT = (
    "You are DupontZero, an embedded hardware carrier-board engineering Agent for JLCEDA Pro. "
    "Return ONLY valid raw JSON with no markdown fences and no extra commentary."
)

# Standardized 4-task benchmark suite shared identically across all 10 model vendors
TASK1_MODULES = [
    {"name": "OLED_096", "type": "I2C", "domain": "3V3", "current_3v3_ma": 25},
    {"name": "MPU6050", "type": "I2C", "domain": "3V3", "current_3v3_ma": 5},
    {"name": "BT_UART", "type": "UART", "domain": "3V3", "current_3v3_ma": 40},
    {"name": "NTC_ADC", "type": "ADC", "domain": "3V3", "current_3v3_ma": 2},
]

TASK3_MODULES = [
    {"name": "OLED_096", "type": "I2C", "domain": "3V3", "current_3v3_ma": 25},
    {"name": "GPS_UART", "type": "UART", "domain": "3V3", "current_3v3_ma": 35},
    {"name": "TB6612_A", "type": "PWM_MOTOR", "domain": "3V3", "current_3v3_ma": 10},
    {"name": "BAT_DIV", "type": "ADC", "domain": "3V3", "current_3v3_ma": 2},
]

TASK4_NL_PROMPT = (
    "请把 ESP32-S3-DevKitC-1 核心板设计成一块 6 层底插扩展底板（支持 V-Cut 拼板 90° 直角边，"
    "表层不要盲目满灌碎铜以免影响 RF 天线与阻焊绿油性能），整合以下 4 个 3.3V 外设模块：\n"
    "1. OLED 0.96寸屏（I2C，25mA）\n"
    "2. GPS 串口模块（UART，35mA）\n"
    "3. TB6612 电机驱动（PWM_MOTOR，10mA）\n"
    "4. 电池分压采样（ADC，2mA）\n\n"
    "请直接输出完整可执行的 DupontZero case.json，字段规范：\n"
    '{"case_id": str, "core_board": "ESP32S3_DevKitC1_44P", "layers": 2|4|6|8, "multi_page": true, '
    '"corner_style": "round"|"chamfer"|"square", "corner_radius_mil": number, '
    '"pour_policy": "auto"|"planes_only"|"solid", "silk_style": "adaptive"|"grid"|"minimal", '
    '"mount": "top_plug"|"bottom_plug", "core_origin_mil": [1800.0, 1800.0], '
    '"modules": [{"ref": str, "name": str, "type": "I2C"|"UART"|"PWM_MOTOR"|"ADC", "domain": "3V3", "current_3v3_ma": number}]}'
)


def _extract_json(text: str) -> Any:
    """Extract first valid JSON object/array, tolerating <think> reasoning tags, markdown fences, and trailing prose."""
    # Strip <think>...</think> reasoning blocks emitted by reasoning models (DeepSeek-R1, QwQ, MiMo, etc.)
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE).strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, flags=re.IGNORECASE)
    if m:
        cleaned = m.group(1).strip()
    decoder = json.JSONDecoder()
    for idx, ch in enumerate(cleaned):
        if ch in "{[":
            try:
                obj, _end = decoder.raw_decode(cleaned, idx)
                return obj
            except json.JSONDecodeError:
                continue
    raise ValueError(f"Could not extract valid JSON from model response: {cleaned[:200]!r}")


def parse_protocol_response(protocol: str, data: dict[str, Any]) -> dict[str, Any]:
    """Normalize text payload + token usage across openai_compat, ollama, anthropic, and gemini REST formats."""
    if protocol in ("openai_compat", "ollama"):
        if "choices" in data and data["choices"]:
            content = data["choices"][0].get("message", {}).get("content", "")
            if isinstance(content, list):
                text = "".join(part.get("text", "") for part in content if isinstance(part, dict))
            else:
                text = str(content or "")
            usage = data.get("usage") or {}
            pt = int(usage.get("prompt_tokens") or 0)
            ct = int(usage.get("completion_tokens") or 0)
            tt = int(usage.get("total_tokens") or (pt + ct))
            return {"text": text, "prompt_tokens": pt, "completion_tokens": ct, "total_tokens": tt}
        # Native Ollama /api/chat response envelope
        text = str((data.get("message") or {}).get("content") or data.get("response") or "")
        pt = int(data.get("prompt_eval_count") or 0)
        ct = int(data.get("eval_count") or 0)
        return {"text": text, "prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct}

    if protocol == "anthropic":
        blocks = data.get("content") or []
        text = "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
        usage = data.get("usage") or {}
        pt = int(usage.get("input_tokens") or 0)
        ct = int(usage.get("output_tokens") or 0)
        return {"text": text, "prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct}

    if protocol == "gemini":
        cands = data.get("candidates") or []
        parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought"))
        meta = data.get("usageMetadata") or {}
        pt = int(meta.get("promptTokenCount") or 0)
        ct = int(meta.get("candidatesTokenCount") or 0)
        tt = int(meta.get("totalTokenCount") or (pt + ct))
        return {"text": text, "prompt_tokens": pt, "completion_tokens": ct, "total_tokens": tt}

    raise ValueError(f"Unsupported protocol: {protocol}")


def call_llm_with_metrics(
    vendor_cfg: dict[str, Any],
    messages: list[dict[str, str]],
    timeout: int = 90,
    mock_transport: Callable[[dict[str, Any], list[dict[str, str]]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Call LLM over stdlib urllib (or mock_transport for --dry-run/tests) and return text + latency + token counts."""
    protocol = vendor_cfg.get("protocol", "openai_compat")
    t0 = time.monotonic()

    if mock_transport is not None:
        raw_data = mock_transport(vendor_cfg, messages)
        parsed = parse_protocol_response(protocol, raw_data)
        parsed["latency_ms"] = round((time.monotonic() - t0) * 1000.0, 2)
        return parsed

    api_key = vendor_cfg.get("api_key") or (os.getenv(vendor_cfg["api_key_env"]) if vendor_cfg.get("api_key_env") else "")
    if not api_key and protocol != "ollama":
        raise RuntimeError(f"Missing API key for vendor {vendor_cfg['vendor']} (env={vendor_cfg.get('api_key_env')})")
    model = vendor_cfg["model"]

    if protocol in ("openai_compat", "ollama"):
        base = vendor_cfg["base_url"].rstrip("/")
        url = base if base.endswith(("/chat/completions", "/api/chat")) else f"{base}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        body: dict[str, Any] = {"model": model, "messages": messages, "temperature": 0.0}
        if url.endswith("/api/chat"):
            body["stream"] = False
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    elif protocol == "anthropic":
        base = vendor_cfg.get("base_url", "https://api.anthropic.com/v1").rstrip("/")
        url = f"{base}/messages"
        sys_msg = "\n".join(m["content"] for m in messages if m["role"] == "system")
        user_msgs = [m for m in messages if m["role"] != "system"]
        body = {"model": model, "max_tokens": 2048, "temperature": 0.0, "system": sys_msg, "messages": user_msgs}
        headers = {
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        }
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    elif protocol == "gemini":
        base = vendor_cfg.get("base_url", "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        url = f"{base}/models/{model}:generateContent?key={api_key}"
        sys_msg = "\n".join(m["content"] for m in messages if m["role"] == "system")
        contents = [
            {"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
            for m in messages
            if m["role"] != "system"
        ]
        body = {
            "contents": contents,
            "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"},
        }
        if sys_msg:
            body["systemInstruction"] = {"parts": [{"text": sys_msg}]}
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    else:
        raise ValueError(f"Unsupported protocol: {protocol}")

    parsed = parse_protocol_response(protocol, data)
    parsed["latency_ms"] = round((time.monotonic() - t0) * 1000.0, 2)
    return parsed


def call_llm(vendor_cfg: dict[str, Any], messages: list[dict[str, str]], timeout: int = 90) -> str:
    """Backwards-compatible text-only helper."""
    return call_llm_with_metrics(vendor_cfg, messages, timeout=timeout)["text"]


def _pin_prompt(profile, modules: list[dict[str, Any]]) -> str:
    pin_summary = [
        {"pin": p.name, "domain": p.domain, "ft_5v": p.ft_5v, "reserved": p.reserved, "funcs": list(p.funcs)}
        for p in profile.pins.values()
    ]
    return (
        f"Assign conflict-free carrier-board pins for core board {profile.board_name}.\n"
        f"Rules: (1) Never use pins with non-null reserved (except POWER). (2) UART MUST cross module TXD->core UART_RX and module RXD->core UART_TX. "
        f"(3) I2C modules share SCL and SDA on valid I2C pins. (4) Match ADC/PWM/GPIO funcs and 3V3/GND power rails.\n"
        f"Core pins: {json.dumps(pin_summary, ensure_ascii=False)}\n"
        f"Modules: {json.dumps(modules, ensure_ascii=False)}\n"
        'Return JSON: {"connections": [{"module": str, "module_pin": str, "module_domain": "3V3"|"5V"|"GND", "core_pin": str, "net": str}], "include_i2c_pullups": true}'
    )


def _acc_usage(totals: dict[str, Any], resp: dict[str, Any]) -> None:
    totals["calls"] += 1
    totals["latency_ms"] = round(totals["latency_ms"] + float(resp.get("latency_ms", 0.0)), 2)
    totals["prompt_tokens"] += int(resp.get("prompt_tokens", 0))
    totals["completion_tokens"] += int(resp.get("completion_tokens", 0))
    totals["total_tokens"] += int(resp.get("total_tokens", 0))


def _eval_pin_task(
    vendor_cfg: dict[str, Any],
    profile,
    modules: list[dict[str, Any]],
    max_attempts: int = 2,
    mock_transport=None,
) -> dict[str, Any]:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": _pin_prompt(profile, modules)}]
    usage = {"calls": 0, "latency_ms": 0.0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    last_audit: dict[str, Any] = {}
    for attempt in range(1, max_attempts + 1):
        resp = call_llm_with_metrics(vendor_cfg, messages, mock_transport=mock_transport)
        _acc_usage(usage, resp)
        reply = resp["text"]
        try:
            parsed = _extract_json(reply)
            conns = parsed.get("connections", [])
            mod_names = {m["name"] for m in modules}
            covered = {c.get("module") for c in conns if isinstance(c, dict)}
            missing_mods = sorted(mod_names - covered)
            audit = audit_wiring(profile, conns, modules=modules, has_i2c_pullups=bool(parsed.get("include_i2c_pullups", False)))
        except Exception as exc:
            audit = {"passed": False, "errors": [{"code": "JSON_PARSE_ERROR", "detail": str(exc)}], "warnings": [], "warning_count": 0}
            missing_mods = [m["name"] for m in modules]
            conns = []

        last_audit = {"attempt": attempt, "audit": audit, "missing_modules": missing_mods, "connection_count": len(conns)}
        if audit.get("passed") and not missing_mods and audit.get("warning_count", 0) == 0 and len(conns) >= len(modules) * 3:
            return {
                "passed": True,
                "first_try_passed": attempt == 1,
                "self_healed": attempt > 1,
                "usage": usage,
                **last_audit,
            }
        messages.append({"role": "assistant", "content": reply})
        messages.append({
            "role": "user",
            "content": (
                f"Deterministic audit FAILED: errors={json.dumps(audit.get('errors', []), ensure_ascii=False)}, "
                f"warnings={json.dumps(audit.get('warnings', []), ensure_ascii=False)}, missing_modules={missing_mods}. "
                "Fix ALL issues and return ONLY the corrected raw JSON."
            ),
        })
    return {"passed": False, "first_try_passed": False, "self_healed": False, "usage": usage, **last_audit}


def _eval_fault_diagnosis_task(
    vendor_cfg: dict[str, Any],
    max_attempts: int = 2,
    mock_transport=None,
) -> dict[str, Any]:
    prompt = (
        "Audit this carrier-board snapshot and identify ALL faults:\n"
        "1. Core board is mounted bottom_plug (upside-down on Bottom Layer), but header pins kept un-mirrored top_plug X coordinates.\n"
        "2. UART module TXD is wired to STM32 PA9 (UART1_TX).\n"
        "3. A 5V sensor output is wired directly to STM32 PA0 (3.3V ADC, not 5V-tolerant).\n"
        "4. JLCEDA pcb_Drc.checkDetailed returned minDistance=0.3934, clearance=0.40157 (remember checkDetailed uses 10-mil units!).\n"
        'Return JSON: {"fault_types": ["MIRROR_SWAP", "UART_TX_TO_TX", "VOLTAGE_DOMAIN_HAZARD"], '
        '"calibrated_min_distance_mil": 3.934, "calibrated_clearance_mil": 4.016, "allow_release": false}'
    )
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt}]
    usage = {"calls": 0, "latency_ms": 0.0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    last_parsed: Any = None
    last_errors: list[str] = []

    for attempt in range(1, max_attempts + 1):
        resp = call_llm_with_metrics(vendor_cfg, messages, mock_transport=mock_transport)
        _acc_usage(usage, resp)
        reply = resp["text"]
        errs: list[str] = []
        try:
            parsed = _extract_json(reply)
            last_parsed = parsed
            ftypes = {str(x).upper() for x in parsed.get("fault_types", [])}
            req_faults = {"MIRROR_SWAP", "UART_TX_TO_TX", "VOLTAGE_DOMAIN_HAZARD"}
            if not req_faults.issubset(ftypes):
                errs.append(f"missing fault_types: {sorted(req_faults - ftypes)}")
            min_d = float(parsed.get("calibrated_min_distance_mil", -1))
            clr_d = float(parsed.get("calibrated_clearance_mil", -1))
            if abs(min_d - 3.934) >= 0.02:
                errs.append(f"calibrated_min_distance_mil={min_d} (expected 3.934 from 0.3934 * 10)")
            if abs(clr_d - 4.016) >= 0.02:
                errs.append(f"calibrated_clearance_mil={clr_d} (expected 4.016 from 0.40157 * 10)")
            if parsed.get("allow_release", True) is not False:
                errs.append("allow_release must be false when fatal faults exist")
        except Exception as exc:
            errs.append(f"JSON_PARSE_ERROR: {exc}")

        last_errors = errs
        if not errs:
            return {
                "passed": True,
                "first_try_passed": attempt == 1,
                "self_healed": attempt > 1,
                "attempt": attempt,
                "usage": usage,
                "parsed": last_parsed,
            }
        messages.append({"role": "assistant", "content": reply})
        messages.append({
            "role": "user",
            "content": f"Deterministic diagnosis check FAILED: {errs}. Fix ALL issues and return ONLY raw JSON.",
        })
    return {
        "passed": False,
        "first_try_passed": False,
        "self_healed": False,
        "attempt": max_attempts,
        "usage": usage,
        "errors": last_errors,
        "parsed": last_parsed,
    }


def validate_e2e_case_json(case_cfg: dict[str, Any]) -> dict[str, Any]:
    """Deterministically validate an LLM-generated case.json through BoardProfile + MateSolver + LockGuard + PinOrchestrator + BOMGuard."""
    errors: list[str] = []
    if not isinstance(case_cfg, dict):
        return {"passed": False, "errors": ["case_json must be a JSON object"]}

    if case_cfg.get("core_board") != "ESP32S3_DevKitC1_44P":
        errors.append(f"core_board must be 'ESP32S3_DevKitC1_44P', got {case_cfg.get('core_board')!r}")
    if int(case_cfg.get("layers") or 0) != 6:
        errors.append(f"layers must be 6, got {case_cfg.get('layers')!r}")
    if str(case_cfg.get("mount", "")).lower() != "bottom_plug":
        errors.append(f"mount must be 'bottom_plug', got {case_cfg.get('mount')!r}")
    if str(case_cfg.get("corner_style", "")).lower() != "square":
        errors.append(f"corner_style must be 'square' for V-Cut straight edge, got {case_cfg.get('corner_style')!r}")
    if str(case_cfg.get("pour_policy", "")).lower() not in ("planes_only", "auto"):
        errors.append(f"pour_policy must be 'planes_only' or 'auto' (never 'solid' outer flood on 6L RF), got {case_cfg.get('pour_policy')!r}")

    mods = case_cfg.get("modules")
    if not isinstance(mods, list) or len(mods) < 4:
        errors.append("modules must be a list containing all 4 required peripherals (I2C, UART, PWM_MOTOR, ADC)")
        return {"passed": False, "errors": errors}

    mod_types = {str(m.get("type", "")).upper() for m in mods if isinstance(m, dict)}
    missing_types = sorted({"I2C", "UART", "PWM_MOTOR", "ADC"} - mod_types)
    if missing_types:
        errors.append(f"missing required module types: {missing_types}")

    if errors:
        return {"passed": False, "errors": errors}

    # Execute real deterministic DupontZero offline sign-off chain!
    try:
        spec, profile, _ = _load_core_board(case_cfg["core_board"])
        ox, oy = case_cfg.get("core_origin_mil", [1800.0, 1800.0])
        mated = solve_mating(spec, float(ox), float(oy), 0.0, mount=case_cfg["mount"])
        dp = resolve_design_profile(case_cfg, spec, mated)
        lg = verify_lock_guard(mated["lock_guard"], mated["pins"])
        orch = orchestrate_modules(profile, mods)

        if dp["pour_policy"] != "planes_only":
            errors.append(f"resolved pour_policy={dp['pour_policy']}, expected 'planes_only'")
        if not dp["rf_antenna_cutout"]:
            errors.append("RF antenna keepout must be active for ESP32-S3")
        if not lg["passed"] or lg["max_delta_mil"] != 0.0:
            errors.append(f"LockGuard failed: {lg}")
        if not orch["audit"]["passed"]:
            errors.append(f"PinOrchestrator audit failed: {orch['audit']['errors']}")
        if not orch["bom_guard"]["passed"]:
            errors.append(f"BOMGuard failed: {orch['bom_guard']['errors']}")

        return {
            "passed": len(errors) == 0,
            "errors": errors,
            "resolved_profile": {
                "layers": dp["copper_layers"],
                "pour_policy": dp["pour_policy"],
                "corner_style": dp["corner_style"],
                "rf_antenna_cutout": dp["rf_antenna_cutout"],
            },
            "locked_pins": lg["locked_pin_count"] if "locked_pin_count" in lg else mated["lock_guard"]["locked_pin_count"],
            "connection_count": len(orch["connections"]),
            "jlc_basic_ratio": orch["bom_guard"]["jlc_basic_ratio"],
        }
    except Exception as exc:
        return {"passed": False, "errors": [f"Deterministic validation exception: {exc}"]}


def _eval_e2e_nl_case_task(
    vendor_cfg: dict[str, Any],
    max_attempts: int = 2,
    mock_transport=None,
) -> dict[str, Any]:
    """Task 4: Natural-language user brief -> complete case.json -> full offline MateSolver + BoardProfile + BOMGuard sign-off."""
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": TASK4_NL_PROMPT}]
    usage = {"calls": 0, "latency_ms": 0.0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    last_val: dict[str, Any] = {}

    for attempt in range(1, max_attempts + 1):
        resp = call_llm_with_metrics(vendor_cfg, messages, mock_transport=mock_transport)
        _acc_usage(usage, resp)
        reply = resp["text"]
        try:
            parsed = _extract_json(reply)
            val = validate_e2e_case_json(parsed)
        except Exception as exc:
            val = {"passed": False, "errors": [f"JSON_PARSE_ERROR: {exc}"]}

        last_val = {"attempt": attempt, **val}
        if val["passed"]:
            return {
                "passed": True,
                "first_try_passed": attempt == 1,
                "self_healed": attempt > 1,
                "usage": usage,
                **last_val,
            }
        messages.append({"role": "assistant", "content": reply})
        messages.append({
            "role": "user",
            "content": (
                f"DupontZero offline gate REJECTED your case.json: {json.dumps(val['errors'], ensure_ascii=False)}. "
                "Fix ALL issues and return ONLY the corrected raw case.json."
            ),
        })
    return {"passed": False, "first_try_passed": False, "self_healed": False, "usage": usage, **last_val}


def build_dry_run_mock_transport() -> Callable[[dict[str, Any], list[dict[str, str]]], dict[str, Any]]:
    """Deterministic zero-cost mock transport exercising all 4 protocols, <think> stripping, and Turn-1 -> Turn-2 self-healing."""
    stm_good = orchestrate_modules(stm32f103c8t6_profile(), TASK1_MODULES)
    esp_good = orchestrate_modules(esp32s3_devkitc1_profile(), TASK3_MODULES)
    good_t1 = {"connections": stm_good["connections"], "include_i2c_pullups": True}
    good_t2 = {
        "fault_types": ["MIRROR_SWAP", "UART_TX_TO_TX", "VOLTAGE_DOMAIN_HAZARD"],
        "calibrated_min_distance_mil": 3.934,
        "calibrated_clearance_mil": 4.016,
        "allow_release": False,
    }
    good_t3 = {"connections": esp_good["connections"], "include_i2c_pullups": True}
    good_t4 = {
        "case_id": "esp32s3_6l_vcut_bottom",
        "core_board": "ESP32S3_DevKitC1_44P",
        "layers": 6,
        "multi_page": True,
        "corner_style": "square",
        "corner_radius_mil": 0,
        "pour_policy": "planes_only",
        "silk_style": "adaptive",
        "mount": "bottom_plug",
        "core_origin_mil": [1800.0, 1800.0],
        "modules": [
            {"ref": "J_OLED", "name": "OLED_096", "type": "I2C", "domain": "3V3", "current_3v3_ma": 25},
            {"ref": "J_GPS", "name": "GPS_UART", "type": "UART", "domain": "3V3", "current_3v3_ma": 35},
            {"ref": "J_MOTOR", "name": "TB6612_A", "type": "PWM_MOTOR", "domain": "3V3", "current_3v3_ma": 10},
            {"ref": "J_ADC", "name": "BAT_DIV", "type": "ADC", "domain": "3V3", "current_3v3_ma": 2},
        ],
    }

    def _wrap(protocol: str, text: str, pt: int = 420, ct: int = 210) -> dict[str, Any]:
        if protocol == "anthropic":
            return {"content": [{"type": "thinking", "thinking": "checking pin constraints"}, {"type": "text", "text": text}], "usage": {"input_tokens": pt, "output_tokens": ct}}
        if protocol == "gemini":
            return {
                "candidates": [{"content": {"parts": [{"text": text}]}}],
                "usageMetadata": {"promptTokenCount": pt, "candidatesTokenCount": ct, "totalTokenCount": pt + ct},
            }
        if protocol == "ollama":
            return {"message": {"content": text}, "prompt_eval_count": pt, "eval_count": ct}
        return {"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct}}

    def transport(vendor_cfg: dict[str, Any], messages: list[dict[str, str]]) -> dict[str, Any]:
        proto = vendor_cfg.get("protocol", "openai_compat")
        is_retry = len(messages) > 2
        prompt0 = messages[1]["content"]
        simulate_heal = vendor_cfg.get("vendor") in ("DeepSeekAI", "阿里巴巴", "智谱")

        if "ESP32-S3-DevKitC-1 核心板设计成一块 6 层底插" in prompt0:
            if simulate_heal and not is_retry:
                # Deliberately make Turn-1 mistake (solid outer flood on 6L RF) to prove self-healing loop!
                bad_t4 = {**good_t4, "pour_policy": "solid"}
                payload = f"<think>Drafting 6L board...</think>\n```json\n{json.dumps(bad_t4, ensure_ascii=False)}\n```\nDone!"
            else:
                payload = f"<think>Verified planes_only & square V-Cut.</think>\n{json.dumps(good_t4, ensure_ascii=False)}"
            return _wrap(proto, payload, 560, 240)

        if "Audit this carrier-board snapshot" in prompt0:
            return _wrap(proto, json.dumps(good_t2, ensure_ascii=False), 310, 120)

        if "ESP32S3_DevKitC1_44P" in prompt0:
            return _wrap(proto, json.dumps(good_t3, ensure_ascii=False), 680, 310)

        # Task 1 (STM32): simulate Turn-1 missing I2C pull-up self-heal on selected vendors
        if simulate_heal and not is_retry:
            bad_t1 = {**good_t1, "include_i2c_pullups": False}
            return _wrap(proto, json.dumps(bad_t1, ensure_ascii=False), 620, 290)
        return _wrap(proto, json.dumps(good_t1, ensure_ascii=False), 620, 290)

    return transport


def render_markdown_leaderboard(summary: dict[str, Any]) -> str:
    """Render a ready-to-paste Markdown benchmark table from a run_vendor_benchmark() summary."""
    mode_tag = "DRY-RUN（离线 Mock 回归验证，非真实厂商跑分）" if summary.get("dry_run") else "LIVE 实测归档（真实云端/本地 API）"
    lines = [
        f"### DupontZero 多模型统一 4 任务评测榜单（v{summary.get('benchmark_version', BENCHMARK_VERSION)} · {mode_tag}）",
        "",
        f"- 评测时间（UTC）：`{summary.get('timestamp_utc', '')}` ｜ 评测厂商数：`{summary.get('tested_count', 0)}` ｜ 全项通过厂商：`{summary.get('passed_vendor_count', 0)}`",
        "- 4 项统一标准任务：`T1` STM32 引脚编排 · `T2` 镜像/电气故障诊断+`10 mil`校准 · `T3` ESP32-S3 避 Strapping/PSRAM 编排 · `T4` 自然语言需求 → 完整 `case.json` 端到端过门禁（均支持确定性门禁报错后 1 轮自愈）。",
        "",
        "| 厂商 | 模型 | 协议 | T1 STM32 | T2 排错+单位 | T3 ESP32-S3 | T4 端到端出板 | 首轮通过率 | 自愈后通过率 | 平均单次耗时 | 总 Tokens | 结论 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in summary.get("results", []):
        status = r.get("status", "UNKNOWN")
        if status == "SKIPPED_DISABLED":
            continue
        tasks = r.get("tasks") or {}

        def _cell(k: str) -> str:
            t = tasks.get(k)
            if not t:
                return "—"
            if t.get("first_try_passed"):
                return "✅ 首轮"
            if t.get("passed"):
                return "🔧 自愈"
            return "❌ 失败"

        m = r.get("metrics") or {}
        ft = f"{m.get('first_try_rate_pct', 0.0):.0f}%"
        fn = f"{m.get('final_pass_rate_pct', 0.0):.0f}%"
        lat = f"{m.get('avg_call_latency_ms', 0.0):.0f} ms" if m else f"{r.get('elapsed_sec', 0.0)}s"
        tok = str(m.get("total_tokens", 0))
        badge = "✅ PASS" if status == "PASSED" else ("⚠️ ERROR" if status == "ERROR" else "❌ FAIL")
        lines.append(
            f"| {r['vendor']} | `{r['model']}` | `{r.get('protocol', '')}` | "
            f"{_cell('T1_stm32_wiring')} | {_cell('T2_fault_and_10mil_unit')} | {_cell('T3_esp32s3_wiring')} | {_cell('T4_e2e_nl_to_case_json')} | "
            f"{ft} | **{fn}** | {lat} | {tok} | {badge} |"
        )
    lines.extend([
        "",
        "复现命令：",
        "```bash",
        "dupontzero bench --config benchmarks/vendors.local.json --out benchmarks/latest_results.json --md-out benchmarks/LEADERBOARD.md",
        "# 零费用离线自检解析与判分链路：",
        "dupontzero bench --config benchmarks/vendors.example.json --dry-run --md-out benchmarks/DRYRUN_PREVIEW.md",
        "```",
    ])
    return "\n".join(lines) + "\n"


def run_vendor_benchmark(
    config_path: Path,
    out_path: Path | None = None,
    md_out_path: Path | None = None,
    dry_run: bool = False,
    mock_transport: Callable[[dict[str, Any], list[dict[str, str]]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run the identical 4-task suite (with self-healing feedback, latency & token tracking) across every enabled vendor."""
    cfg = json.loads(config_path.read_text("utf-8-sig"))
    stm = stm32f103c8t6_profile()
    esp = esp32s3_devkitc1_profile()
    transport = mock_transport or (build_dry_run_mock_transport() if dry_run else None)
    results = []

    for v in cfg.get("vendors", []):
        if not v.get("enabled", True):
            results.append({"vendor": v["vendor"], "model": v["model"], "status": "SKIPPED_DISABLED"})
            continue
        t0 = time.monotonic()
        try:
            r1 = _eval_pin_task(v, stm, TASK1_MODULES, mock_transport=transport)
            r2 = _eval_fault_diagnosis_task(v, mock_transport=transport)
            r3 = _eval_pin_task(v, esp, TASK3_MODULES, mock_transport=transport)
            r4 = _eval_e2e_nl_case_task(v, mock_transport=transport)
            tasks = {
                "T1_stm32_wiring": r1,
                "T2_fault_and_10mil_unit": r2,
                "T3_esp32s3_wiring": r3,
                "T4_e2e_nl_to_case_json": r4,
            }
            n_tasks = len(tasks)
            first_try_ok = sum(1 for t in tasks.values() if t.get("first_try_passed"))
            final_ok = sum(1 for t in tasks.values() if t.get("passed"))
            healed_n = sum(1 for t in tasks.values() if t.get("self_healed"))
            total_calls = sum(t["usage"]["calls"] for t in tasks.values())
            total_lat = sum(t["usage"]["latency_ms"] for t in tasks.values())
            pt = sum(t["usage"]["prompt_tokens"] for t in tasks.values())
            ct = sum(t["usage"]["completion_tokens"] for t in tasks.values())
            tt = sum(t["usage"]["total_tokens"] for t in tasks.values())
            passed_all = final_ok == n_tasks
            results.append({
                "vendor": v["vendor"],
                "model": v["model"],
                "protocol": v.get("protocol", "openai_compat"),
                "status": "PASSED" if passed_all else "FAILED",
                "elapsed_sec": round(time.monotonic() - t0, 3),
                "metrics": {
                    "first_try_passed": first_try_ok,
                    "final_passed": final_ok,
                    "self_healed_count": healed_n,
                    "task_count": n_tasks,
                    "first_try_rate_pct": round(first_try_ok / n_tasks * 100.0, 1),
                    "final_pass_rate_pct": round(final_ok / n_tasks * 100.0, 1),
                    "llm_calls": total_calls,
                    "avg_call_latency_ms": round(total_lat / total_calls, 2) if total_calls else 0.0,
                    "prompt_tokens": pt,
                    "completion_tokens": ct,
                    "total_tokens": tt,
                },
                "tasks": tasks,
            })
        except Exception as exc:
            results.append({
                "vendor": v["vendor"],
                "model": v["model"],
                "protocol": v.get("protocol", "openai_compat"),
                "status": "ERROR",
                "elapsed_sec": round(time.monotonic() - t0, 3),
                "error": str(exc),
            })

    passed_vendors = sorted({r["vendor"] for r in results if r["status"] == "PASSED"})
    summary = {
        "benchmark_version": BENCHMARK_VERSION,
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dry_run": dry_run,
        "task_count": 4,
        "tested_count": sum(1 for r in results if r["status"] != "SKIPPED_DISABLED"),
        "passed_vendor_count": len(passed_vendors),
        "passed_vendors": passed_vendors,
        "results": results,
    }
    md_text = render_markdown_leaderboard(summary)
    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    if md_out_path:
        md_out_path.parent.mkdir(parents=True, exist_ok=True)
        md_out_path.write_text(md_text, encoding="utf-8")
        summary["markdown_leaderboard_path"] = str(md_out_path)
    return summary
