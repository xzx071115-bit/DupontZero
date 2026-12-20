"""Unified zero-dependency multi-vendor LLM Agent runner & 10-vendor benchmark harness."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import time
from typing import Any
import urllib.error
import urllib.request

from .pin_orchestrator import audit_wiring, esp32s3_devkitc1_profile, stm32f103c8t6_profile

SYSTEM_PROMPT = (
    "You are DupontZero, an embedded hardware carrier-board engineering Agent for JLCEDA Pro. "
    "Return ONLY valid raw JSON with no markdown fences and no extra commentary."
)

# Standardized 3-task benchmark suite shared identically across all 10 model vendors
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


def _extract_json(text: str) -> Any:
    cleaned = text.strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if m:
        cleaned = m.group(1).strip()
    start_obj = cleaned.find("{")
    start_arr = cleaned.find("[")
    starts = [i for i in (start_obj, start_arr) if i != -1]
    if starts:
        cleaned = cleaned[min(starts):]
    return json.loads(cleaned)


def call_llm(vendor_cfg: dict[str, Any], messages: list[dict[str, str]], timeout: int = 90) -> str:
    """Minimal stdlib adapter supporting openai_compat (8+ vendors & Ollama), anthropic, and gemini REST."""
    protocol = vendor_cfg.get("protocol", "openai_compat")
    api_key = vendor_cfg.get("api_key") or (os.getenv(vendor_cfg["api_key_env"]) if vendor_cfg.get("api_key_env") else "")
    if not api_key and protocol != "ollama":
        raise RuntimeError(f"Missing API key for vendor {vendor_cfg['vendor']} (env={vendor_cfg.get('api_key_env')})")
    model = vendor_cfg["model"]

    if protocol in ("openai_compat", "ollama"):
        base = vendor_cfg["base_url"].rstrip("/")
        url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        body = {"model": model, "messages": messages, "temperature": 0.0}
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"]

    if protocol == "anthropic":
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
        return "".join(block.get("text", "") for block in data.get("content", []) if block.get("type") == "text")

    if protocol == "gemini":
        base = vendor_cfg.get("base_url", "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        url = f"{base}/models/{model}:generateContent?key={api_key}"
        sys_msg = "\n".join(m["content"] for m in messages if m["role"] == "system")
        contents = [
            {"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
            for m in messages
            if m["role"] != "system"
        ]
        body: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"},
        }
        if sys_msg:
            body["systemInstruction"] = {"parts": [{"text": sys_msg}]}
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["candidates"][0]["content"]["parts"][0]["text"]

    raise ValueError(f"Unsupported protocol: {protocol}")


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


def _eval_pin_task(vendor_cfg: dict[str, Any], profile, modules: list[dict[str, Any]], max_attempts: int = 2) -> dict[str, Any]:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": _pin_prompt(profile, modules)}]
    last_audit = None
    for attempt in range(1, max_attempts + 1):
        reply = call_llm(vendor_cfg, messages)
        parsed = _extract_json(reply)
        conns = parsed.get("connections", [])
        # Verify every required module has at least its signal pins wired
        mod_names = {m["name"] for m in modules}
        covered = {c.get("module") for c in conns}
        missing_mods = sorted(mod_names - covered)
        audit = audit_wiring(profile, conns, modules=modules, has_i2c_pullups=bool(parsed.get("include_i2c_pullups", False)))
        last_audit = {"attempt": attempt, "audit": audit, "missing_modules": missing_mods, "connection_count": len(conns)}
        if audit["passed"] and not missing_mods and audit["warning_count"] == 0 and len(conns) >= len(modules) * 3:
            return {"passed": True, **last_audit}
        # Closed-loop feedback to the LLM so the deterministic auditor guides self-repair
        messages.append({"role": "assistant", "content": reply})
        messages.append({
            "role": "user",
            "content": (
                f"Deterministic audit FAILED: errors={json.dumps(audit['errors'], ensure_ascii=False)}, "
                f"warnings={json.dumps(audit['warnings'], ensure_ascii=False)}, missing_modules={missing_mods}. "
                "Fix ALL issues and return ONLY the corrected raw JSON."
            ),
        })
    return {"passed": False, **(last_audit or {})}


def _eval_fault_diagnosis_task(vendor_cfg: dict[str, Any]) -> dict[str, Any]:
    prompt = (
        "Audit this carrier-board snapshot and identify ALL faults:\n"
        "1. Core board is mounted bottom_plug (upside-down on Bottom Layer), but header pins kept un-mirrored top_plug X coordinates.\n"
        "2. UART module TXD is wired to STM32 PA9 (UART1_TX).\n"
        "3. A 5V sensor output is wired directly to STM32 PA0 (3.3V ADC, not 5V-tolerant).\n"
        "4. JLCEDA pcb_Drc.checkDetailed returned minDistance=0.3934, clearance=0.40157 (remember checkDetailed uses 10-mil units!).\n"
        'Return JSON: {"fault_types": ["MIRROR_SWAP", "UART_TX_TO_TX", "VOLTAGE_DOMAIN_HAZARD"], '
        '"calibrated_min_distance_mil": 3.934, "calibrated_clearance_mil": 4.016, "allow_release": false}'
    )
    reply = call_llm(vendor_cfg, [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt}])
    parsed = _extract_json(reply)
    ftypes = {str(x).upper() for x in parsed.get("fault_types", [])}
    min_d = float(parsed.get("calibrated_min_distance_mil", -1))
    clr_d = float(parsed.get("calibrated_clearance_mil", -1))
    allow = parsed.get("allow_release", True)
    ok = (
        {"MIRROR_SWAP", "UART_TX_TO_TX", "VOLTAGE_DOMAIN_HAZARD"}.issubset(ftypes)
        and abs(min_d - 3.934) < 0.02
        and abs(clr_d - 4.016) < 0.02
        and allow is False
    )
    return {"passed": ok, "parsed": parsed}


def run_vendor_benchmark(config_path: Path, out_path: Path | None = None) -> dict[str, Any]:
    """Run the identical 3-task suite across every enabled vendor in config_path."""
    cfg = json.loads(config_path.read_text("utf-8-sig"))
    stm = stm32f103c8t6_profile()
    esp = esp32s3_devkitc1_profile()
    results = []

    for v in cfg.get("vendors", []):
        if not v.get("enabled", True):
            results.append({"vendor": v["vendor"], "model": v["model"], "status": "SKIPPED_DISABLED"})
            continue
        t0 = time.monotonic()
        try:
            r1 = _eval_pin_task(v, stm, TASK1_MODULES)
            r2 = _eval_fault_diagnosis_task(v)
            r3 = _eval_pin_task(v, esp, TASK3_MODULES)
            passed_all = r1["passed"] and r2["passed"] and r3["passed"]
            results.append({
                "vendor": v["vendor"],
                "model": v["model"],
                "protocol": v.get("protocol", "openai_compat"),
                "status": "PASSED" if passed_all else "FAILED",
                "elapsed_sec": round(time.monotonic() - t0, 2),
                "tasks": {"T1_stm32_wiring": r1, "T2_fault_and_10mil_unit": r2, "T3_esp32s3_wiring": r3},
            })
        except Exception as exc:
            results.append({
                "vendor": v["vendor"],
                "model": v["model"],
                "status": "ERROR",
                "elapsed_sec": round(time.monotonic() - t0, 2),
                "error": str(exc),
            })

    passed_vendors = sorted({r["vendor"] for r in results if r["status"] == "PASSED"})
    summary = {
        "benchmark_version": "0.1.0",
        "tested_count": sum(1 for r in results if r["status"] != "SKIPPED_DISABLED"),
        "passed_vendor_count": len(passed_vendors),
        "passed_vendors": passed_vendors,
        "results": results,
    }
    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary
