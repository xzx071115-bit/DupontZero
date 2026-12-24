"""Dupont-wire / peripheral-module pin orchestrator, electrical hazard auditor, and verified onboard BOM builder."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

# Verified LCSC parts from本机 JLCEDA Pro 4.1.128 live CLI queries (see specs/stm32_min_system_spec.md)
# Includes BOMGuard cost-performance, electrical quality, and durability derating metadata.
VERIFIED_ONBOARD_PARTS: dict[str, dict[str, Any]] = {
    "LDO_3V3": {"mpn": "AMS1117-3.3", "lcsc": "C6186", "uuid": "9f9c6cb41c7449fd8acf96aceed2661a", "libraryUuid": "0819f05c4eef4c71ace90d822a990e87", "tier": "JLC_BASIC", "kind": "LDO", "dropout_v": 1.1, "rated_v": 15.0, "temp_c": "-40~125"},
    "USBC_16P": {"mpn": "TYPE-C-31-M-12", "lcsc": "C165948", "uuid": "74d31c19993b4b9581f3175a7da4b280", "libraryUuid": "0819f05c4eef4c71ace90d822a990e87", "tier": "JLC_EXTENDED", "kind": "CONN", "temp_c": "-30~85"},
    "RES_5K1": {"mpn": "0603WAF5101T5E", "lcsc": "C23186", "uuid": "b5d09b57bc354a60b86d6a6308651647", "libraryUuid": "0819f05c4eef4c71ace90d822a990e87", "tier": "JLC_BASIC", "kind": "RES", "pkg": "0603", "tol_pct": 1.0, "rated_mw": 100, "temp_c": "-55~155"},
    "RES_10K": {"mpn": "0603WAF1002T5E", "lcsc": "C25804", "uuid": "b948db94476e4027ac8953235755ec96", "libraryUuid": "0819f05c4eef4c71ace90d822a990e87", "tier": "JLC_BASIC", "kind": "RES", "pkg": "0603", "tol_pct": 1.0, "rated_mw": 100, "temp_c": "-55~155"},
    "RES_1K": {"mpn": "0603WAF1001T5E", "lcsc": "C21190", "uuid": "18db11499a04403ba8c98e2f7a687fbc", "libraryUuid": "0819f05c4eef4c71ace90d822a990e87", "tier": "JLC_BASIC", "kind": "RES", "pkg": "0603", "tol_pct": 1.0, "rated_mw": 100, "temp_c": "-55~155"},
    "CAP_100NF": {"mpn": "CL10B104KB8NNNC", "lcsc": "C1591", "uuid": "ac7072e4a0764739a31216c96ed3c9cc", "libraryUuid": "0819f05c4eef4c71ace90d822a990e87", "tier": "JLC_BASIC", "kind": "CAP", "pkg": "0603", "dielectric": "X7R", "rated_v": 50.0, "temp_c": "-55~125"},
    "CAP_10UF": {"mpn": "CL10A106KP8NNNC", "lcsc": "C19702", "uuid": "80646d555bcf4558bdde69f7f0e5dc8d", "libraryUuid": "0819f05c4eef4c71ace90d822a990e87", "tier": "JLC_BASIC", "kind": "CAP", "pkg": "0603", "dielectric": "X5R", "rated_v": 10.0, "temp_c": "-55~85"},
    "CAP_22UF": {"mpn": "CL21A226MQQNNNE", "lcsc": "C5674", "uuid": "bd7fb2878742413681bf9078e92c4e10", "libraryUuid": "0819f05c4eef4c71ace90d822a990e87", "tier": "JLC_BASIC", "kind": "CAP", "pkg": "0805", "dielectric": "X5R", "rated_v": 10.0, "temp_c": "-55~85"},
    "LED_GREEN": {"mpn": "KT-0603G", "lcsc": "C12624", "uuid": "17e44128d9844dfbbaa973c52676ba94", "libraryUuid": "0819f05c4eef4c71ace90d822a990e87", "tier": "JLC_BASIC", "kind": "LED", "pkg": "0603", "temp_c": "-40~85"},
    "SW_RESET": {"mpn": "TS-1187A-B-A-B", "lcsc": "C318884", "uuid": "9b1d934c3e3a4920af227bab22a915b2", "libraryUuid": "0819f05c4eef4c71ace90d822a990e87", "tier": "JLC_BASIC", "kind": "SW", "temp_c": "-30~85"},
}


@dataclass(frozen=True)
class PinCap:
    name: str
    domain: str = "3V3"          # 3V3, 5V, GND
    ft_5v: bool = False          # 5V-tolerant digital input
    reserved: str | None = None  # e.g., SWD, NRST, USB, STRAP, PSRAM
    funcs: tuple[str, ...] = ("GPIO",)


@dataclass(frozen=True)
class CorePinoutProfile:
    board_name: str
    logic_domain: str
    base_current_ma: float
    ldo_max_continuous_ma: float
    pins: dict[str, PinCap]


def stm32f103c8t6_profile() -> CorePinoutProfile:
    """Electrical capability table for STM32F103C8T6 BluePill 40P core board."""
    entries = [
        PinCap("5V", "5V", True, "POWER", ("PWR_5V",)),
        PinCap("3V3", "3V3", False, "POWER", ("PWR_3V3",)),
        PinCap("GND", "GND", True, "POWER", ("GND",)),
        PinCap("NRST", "3V3", False, "NRST", ("RESET",)),
        PinCap("PA0", "3V3", False, None, ("GPIO", "ADC", "PWM", "UART2_CTS")),
        PinCap("PA1", "3V3", False, None, ("GPIO", "ADC", "PWM")),
        PinCap("PA2", "3V3", False, None, ("GPIO", "ADC", "PWM", "UART2_TX")),
        PinCap("PA3", "3V3", False, None, ("GPIO", "ADC", "PWM", "UART2_RX")),
        PinCap("PA4", "3V3", False, None, ("GPIO", "ADC", "SPI1_CS")),
        PinCap("PA5", "3V3", False, None, ("GPIO", "ADC", "SPI1_SCK")),
        PinCap("PA6", "3V3", False, None, ("GPIO", "ADC", "PWM", "SPI1_MISO")),
        PinCap("PA7", "3V3", False, None, ("GPIO", "ADC", "PWM", "SPI1_MOSI")),
        PinCap("PB0", "3V3", False, None, ("GPIO", "ADC", "PWM")),
        PinCap("PB1", "3V3", False, None, ("GPIO", "ADC", "PWM")),
        PinCap("PA8", "3V3", True, None, ("GPIO", "PWM")),
        PinCap("PA9", "3V3", True, None, ("GPIO", "PWM", "UART1_TX")),
        PinCap("PA10", "3V3", True, None, ("GPIO", "UART1_RX")),
        PinCap("PA11", "3V3", True, "USB", ("USB_DM", "GPIO")),
        PinCap("PA12", "3V3", True, "USB", ("USB_DP", "GPIO")),
        PinCap("PA15", "3V3", True, "JTAG", ("GPIO",)),
        PinCap("PB3", "3V3", True, "SWD_SWO", ("GPIO",)),
        PinCap("PB4", "3V3", True, "JTAG", ("GPIO",)),
        PinCap("PB5", "3V3", False, None, ("GPIO",)),
        PinCap("PB6", "3V3", True, None, ("GPIO", "PWM", "I2C1_SCL")),
        PinCap("PB7", "3V3", True, None, ("GPIO", "PWM", "I2C1_SDA")),
        PinCap("PB8", "3V3", True, None, ("GPIO", "PWM", "I2C1_SCL")),
        PinCap("PB9", "3V3", True, None, ("GPIO", "PWM", "I2C1_SDA")),
        PinCap("PB10", "3V3", True, None, ("GPIO", "I2C2_SCL", "UART3_TX")),
        PinCap("PB11", "3V3", True, None, ("GPIO", "I2C2_SDA", "UART3_RX")),
        PinCap("PB12", "3V3", True, None, ("GPIO", "SPI2_CS")),
        PinCap("PB13", "3V3", True, None, ("GPIO", "SPI2_SCK")),
        PinCap("PB14", "3V3", True, None, ("GPIO", "SPI2_MISO")),
        PinCap("PB15", "3V3", True, None, ("GPIO", "SPI2_MOSI")),
        PinCap("PC13", "3V3", False, "ONBOARD_LED", ("GPIO",)),
        PinCap("PA13", "3V3", True, "SWD", ("SWDIO",)),
        PinCap("PA14", "3V3", True, "SWD", ("SWCLK",)),
    ]
    return CorePinoutProfile("STM32F103C8T6_Core_40P", "3V3", 60.0, 500.0, {p.name: p for p in entries})


def esp32s3_devkitc1_profile() -> CorePinoutProfile:
    """Electrical capability table for ESP32-S3-DevKitC-1 (N16R8 Octal PSRAM) 44P core board."""
    entries = [
        PinCap("5V", "5V", True, "POWER", ("PWR_5V",)),
        PinCap("3V3", "3V3", False, "POWER", ("PWR_3V3",)),
        PinCap("GND", "GND", True, "POWER", ("GND",)),
        PinCap("EN", "3V3", False, "NRST", ("RESET",)),
        # Strapping & Octal PSRAM/USB reserved pins (common student pitfalls!)
        PinCap("GPIO0", "3V3", False, "STRAP_BOOT", ("GPIO",)),
        PinCap("GPIO3", "3V3", False, "STRAP_JTAG", ("GPIO",)),
        PinCap("GPIO19", "3V3", False, "USB", ("USB_DM", "GPIO")),
        PinCap("GPIO20", "3V3", False, "USB", ("USB_DP", "GPIO")),
        PinCap("GPIO35", "3V3", False, "OCTAL_PSRAM", ("GPIO",)),
        PinCap("GPIO36", "3V3", False, "OCTAL_PSRAM", ("GPIO",)),
        PinCap("GPIO37", "3V3", False, "OCTAL_PSRAM", ("GPIO",)),
        PinCap("GPIO45", "3V3", False, "STRAP_VDD_SPI", ("GPIO",)),
        PinCap("GPIO46", "3V3", False, "STRAP_ROM_LOG", ("GPIO",)),
        PinCap("GPIO43", "3V3", False, "UART0_CONSOLE", ("UART0_TX", "GPIO")),
        PinCap("GPIO44", "3V3", False, "UART0_CONSOLE", ("UART0_RX", "GPIO")),
        # Clean general-purpose / ADC / Matrix-routable pins (ESP32-S3 GPIO Matrix)
        PinCap("GPIO1", "3V3", False, None, ("GPIO", "ADC", "PWM", "I2C1_SCL", "UART1_TX")),
        PinCap("GPIO2", "3V3", False, None, ("GPIO", "ADC", "PWM", "I2C1_SDA", "UART1_RX")),
        PinCap("GPIO4", "3V3", False, None, ("GPIO", "ADC", "PWM", "I2C1_SCL")),
        PinCap("GPIO5", "3V3", False, None, ("GPIO", "ADC", "PWM", "I2C1_SDA")),
        PinCap("GPIO6", "3V3", False, None, ("GPIO", "ADC", "PWM", "SPI1_SCK")),
        PinCap("GPIO7", "3V3", False, None, ("GPIO", "ADC", "PWM", "SPI1_MOSI")),
        PinCap("GPIO8", "3V3", False, None, ("GPIO", "ADC", "PWM", "I2C1_SDA")),
        PinCap("GPIO9", "3V3", False, None, ("GPIO", "ADC", "PWM", "I2C1_SCL")),
        PinCap("GPIO10", "3V3", False, None, ("GPIO", "ADC", "PWM", "SPI1_CS")),
        PinCap("GPIO11", "3V3", False, None, ("GPIO", "PWM", "SPI1_MOSI")),
        PinCap("GPIO12", "3V3", False, None, ("GPIO", "PWM", "SPI1_SCK")),
        PinCap("GPIO13", "3V3", False, None, ("GPIO", "PWM", "SPI1_MISO")),
        PinCap("GPIO14", "3V3", False, None, ("GPIO", "PWM", "GPIO")),
        PinCap("GPIO15", "3V3", False, None, ("GPIO", "PWM", "UART1_TX")),
        PinCap("GPIO16", "3V3", False, None, ("GPIO", "PWM", "UART1_RX")),
        PinCap("GPIO17", "3V3", False, None, ("GPIO", "PWM", "UART2_TX")),
        PinCap("GPIO18", "3V3", False, None, ("GPIO", "PWM", "UART2_RX")),
        PinCap("GPIO21", "3V3", False, None, ("GPIO", "PWM")),
        PinCap("GPIO38", "3V3", False, None, ("GPIO", "PWM")),
        PinCap("GPIO39", "3V3", False, None, ("GPIO", "PWM")),
        PinCap("GPIO40", "3V3", False, None, ("GPIO", "PWM")),
        PinCap("GPIO41", "3V3", False, None, ("GPIO", "PWM")),
        PinCap("GPIO42", "3V3", False, None, ("GPIO", "PWM")),
    ]
    return CorePinoutProfile("ESP32S3_DevKitC1_44P", "3V3", 180.0, 600.0, {p.name: p for p in entries})


def _infer_signal_role(label: str) -> str:
    up = label.upper()
    if up in ("GND", "VSS", "PGND"):
        return "GND"
    if up in ("5V", "VBUS", "VCC5", "+5V"):
        return "PWR_5V"
    if up in ("3V3", "VCC3V3", "+3V3", "VDD"):
        return "PWR_3V3"
    if "TX" in up and "RX" not in up:
        return "TX"
    if "RX" in up and "TX" not in up:
        return "RX"
    if "SCL" in up:
        return "I2C_SCL"
    if "SDA" in up:
        return "I2C_SDA"
    if "ADC" in up or "AIN" in up:
        return "ADC"
    return "SIGNAL"


def audit_wiring(
    profile: CorePinoutProfile,
    connections: Iterable[dict[str, Any]],
    modules: Iterable[dict[str, Any]] = (),
    has_i2c_pullups: bool = False,
) -> dict[str, Any]:
    """
    Deterministic electrical hazard audit on a proposed carrier wiring list.
    Each connection item: {"module": str, "module_pin": str, "module_domain": "3V3"|"5V"|"GND",
                           "core_pin": str, "net": str, "allow_reserved": bool (optional)}
    """
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    used_by_pin: dict[str, list[dict[str, Any]]] = {}
    i2c_present = False

    for conn in connections:
        core_pin_name = conn["core_pin"]
        mod = conn["module"]
        mod_pin = conn["module_pin"]
        mod_dom = conn.get("module_domain", "3V3").upper()
        cap = profile.pins.get(core_pin_name)

        if cap is None:
            errors.append({"code": "UNKNOWN_CORE_PIN", "module": mod, "core_pin": core_pin_name})
            continue

        # 1. Power-to-ground short check
        mod_role = _infer_signal_role(mod_pin)
        if (cap.domain == "GND" and mod_role in ("PWR_5V", "PWR_3V3")) or (
            cap.domain in ("5V", "3V3") and mod_role == "GND"
        ):
            errors.append({
                "code": "POWER_TO_GROUND_SHORT",
                "module": mod,
                "module_pin": mod_pin,
                "core_pin": core_pin_name,
            })
            continue

        # 2. Cross-voltage rail direct short (5V <-> 3V3)
        if (cap.domain == "5V" and mod_role == "PWR_3V3") or (cap.domain == "3V3" and mod_role == "PWR_5V"):
            errors.append({
                "code": "POWER_RAIL_CONFLICT",
                "module": mod,
                "module_pin": mod_pin,
                "core_pin": core_pin_name,
                "detail": f"Cannot directly tie {mod_pin} to {core_pin_name}",
            })

        # 3. 5V logic driven into non-5V-tolerant 3.3V core pin
        if mod_dom == "5V" and cap.domain == "3V3" and not cap.ft_5v and mod_role not in ("GND", "PWR_5V"):
            errors.append({
                "code": "VOLTAGE_DOMAIN_HAZARD",
                "module": mod,
                "module_pin": mod_pin,
                "core_pin": core_pin_name,
                "detail": f"{core_pin_name} is strictly 3.3V (not 5V-tolerant); 5V module signal needs level shift/divider",
            })

        # 4. Reserved Boot/Strapping/SWD/PSRAM/USB hijack check
        if cap.reserved and cap.reserved != "POWER" and not conn.get("allow_reserved", False):
            errors.append({
                "code": "RESERVED_PIN_CONFLICT",
                "module": mod,
                "module_pin": mod_pin,
                "core_pin": core_pin_name,
                "reserved_reason": cap.reserved,
            })

        # 5. UART TX-to-TX or RX-to-RX crossover check
        core_uart_tx = any(f.endswith("_TX") for f in cap.funcs)
        core_uart_rx = any(f.endswith("_RX") for f in cap.funcs)
        if mod_role == "TX" and core_uart_tx and not core_uart_rx:
            errors.append({
                "code": "UART_TX_TO_TX_MISSING_CROSSOVER",
                "module": mod,
                "module_pin": mod_pin,
                "core_pin": core_pin_name,
                "fix": "Connect module TX to core UART RX (and module RX to core UART TX)",
            })
        if mod_role == "RX" and core_uart_rx and not core_uart_tx:
            errors.append({
                "code": "UART_RX_TO_RX_MISSING_CROSSOVER",
                "module": mod,
                "module_pin": mod_pin,
                "core_pin": core_pin_name,
                "fix": "Connect module RX to core UART TX",
            })

        # 6. Track I2C & shared-bus / single-owner pin collisions
        if mod_role in ("I2C_SCL", "I2C_SDA"):
            i2c_present = True
            if mod_role == "I2C_SCL" and not any("SCL" in f for f in cap.funcs):
                errors.append({"code": "PERIPHERAL_MISMATCH", "module": mod, "module_pin": mod_pin, "core_pin": core_pin_name})
            if mod_role == "I2C_SDA" and not any("SDA" in f for f in cap.funcs):
                errors.append({"code": "PERIPHERAL_MISMATCH", "module": mod, "module_pin": mod_pin, "core_pin": core_pin_name})

        if cap.domain not in ("GND", "5V") and core_pin_name != "3V3":
            used_by_pin.setdefault(core_pin_name, []).append({"module": mod, "module_pin": mod_pin, "role": mod_role})

    for pin_name, owners in used_by_pin.items():
        if len(owners) > 1:
            roles = {o["role"] for o in owners}
            if roles <= {"I2C_SCL"} or roles <= {"I2C_SDA"}:
                continue  # Valid shared I2C bus
            errors.append({"code": "PIN_MULTI_ASSIGNMENT_CONFLICT", "core_pin": pin_name, "owners": owners})

    if i2c_present and not has_i2c_pullups:
        warnings.append({
            "code": "MISSING_I2C_PULLUP",
            "detail": "I2C bus detected without onboard pull-up resistors to 3V3; auto-inject 2x pull-up resistors.",
        })

    # 7. 3.3V current budget check
    total_3v3_ma = profile.base_current_ma + sum(float(m.get("current_3v3_ma", 0.0)) for m in modules)
    if total_3v3_ma > profile.ldo_max_continuous_ma:
        errors.append({
            "code": "POWER_BUDGET_EXCEEDED",
            "total_3v3_ma": round(total_3v3_ma, 1),
            "limit_ma": profile.ldo_max_continuous_ma,
            "fix": "Add dedicated onboard 3.3V regulator/buck for external peripherals",
        })
    elif total_3v3_ma > profile.ldo_max_continuous_ma * 0.8:
        warnings.append({
            "code": "POWER_BUDGET_TIGHT",
            "total_3v3_ma": round(total_3v3_ma, 1),
            "limit_ma": profile.ldo_max_continuous_ma,
        })

    return {
        "passed": len(errors) == 0,
        "board": profile.board_name,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "total_3v3_ma": round(total_3v3_ma, 1),
        "errors": errors,
        "warnings": warnings,
    }


def audit_bom_reliability(
    bom_items: Iterable[dict[str, Any]],
    rail_voltage_v: float = 3.3,
    battery_powered: bool = False,
) -> dict[str, Any]:
    """
    BOMGuard B1-B5: Enforce cost-performance (JLC Basic preference), electrical quality (no Y5V/Z5U, 1% resistors),
    and durability derating (capacitor rated_v >= 2x operating rail, no high-dropout LDO on battery).
    """
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    basic_count = 0
    total_count = 0

    for item in bom_items:
        total_count += 1
        mpn = str(item.get("mpn") or item.get("role") or "UNKNOWN")
        kind = str(item.get("kind") or "").upper()
        tier = str(item.get("tier") or "").upper()
        if tier == "JLC_BASIC":
            basic_count += 1
        elif tier == "EOL":
            errors.append({"code": "OBSOLETE_EOL_PART", "mpn": mpn, "detail": "Replace EOL/NRND component with active stocked part"})

        if kind == "CAP":
            diel = str(item.get("dielectric") or "").upper()
            if diel in ("Y5V", "Z5U"):
                errors.append({"code": "POOR_CAP_DIELECTRIC", "mpn": mpn, "dielectric": diel, "fix": "Use X7R/X5R for decoupling or C0G/NP0 for precision"})
            rated_v = float(item.get("rated_v") or 0.0)
            op_v = float(item.get("rail_v") or rail_voltage_v)
            if rated_v > 0 and rated_v < op_v * 2.0:
                errors.append({
                    "code": "CAP_VOLTAGE_DERATING_VIOLATION",
                    "mpn": mpn,
                    "rated_v": rated_v,
                    "operating_v": op_v,
                    "min_required_v": round(op_v * 2.0, 1),
                })

        if kind == "RES":
            tol = float(item.get("tol_pct") or 1.0)
            if tol > 1.0:
                warnings.append({"code": "LOW_PRECISION_RESISTOR", "mpn": mpn, "tol_pct": tol, "fix": "Prefer 1% 0603 JLC Basic resistors"})

        if kind == "LDO" and battery_powered and float(item.get("dropout_v") or 0.0) >= 0.8:
            errors.append({
                "code": "HIGH_DROPOUT_LDO_ON_BATTERY",
                "mpn": mpn,
                "dropout_v": item.get("dropout_v"),
                "fix": "Use low-dropout (<250mV) LDO or high-efficiency buck/buck-boost for battery supply",
            })

    basic_ratio = round(basic_count / total_count, 3) if total_count else 1.0
    return {
        "passed": len(errors) == 0,
        "total_bom_lines": total_count,
        "jlc_basic_lines": basic_count,
        "jlc_basic_ratio": basic_ratio,
        "errors": errors,
        "warnings": warnings,
    }


def orchestrate_modules(profile: CorePinoutProfile, modules: list[dict[str, Any]]) -> dict[str, Any]:
    """Deterministically assign conflict-free pins for common I2C/UART/ADC/PWM/GPIO modules and emit verified onboard BOM."""
    taken: set[str] = set()
    i2c_scl_pin: str | None = None
    i2c_sda_pin: str | None = None
    connections: list[dict[str, Any]] = []
    onboard_bom: list[dict[str, Any]] = []

    def alloc(func_tag: str, shared_key: str | None = None) -> str:
        nonlocal i2c_scl_pin, i2c_sda_pin
        if shared_key == "I2C_SCL" and i2c_scl_pin:
            return i2c_scl_pin
        if shared_key == "I2C_SDA" and i2c_sda_pin:
            return i2c_sda_pin
        for name, cap in profile.pins.items():
            if cap.reserved is not None or name in taken:
                continue
            if any(func_tag in f for f in cap.funcs):
                taken.add(name)
                if shared_key == "I2C_SCL":
                    i2c_scl_pin = name
                elif shared_key == "I2C_SDA":
                    i2c_sda_pin = name
                return name
        raise RuntimeError(f"No free pin on {profile.board_name} supporting {func_tag}")

    for mod in modules:
        mname = mod["name"]
        mtype = mod["type"].upper()
        dom = mod.get("domain", "3V3").upper()
        connections.append({"module": mname, "module_pin": "GND", "module_domain": "GND", "core_pin": "GND", "net": "GND"})
        if dom in ("3V3", "5V"):
            connections.append({"module": mname, "module_pin": dom, "module_domain": dom, "core_pin": dom, "net": dom})

        if mtype == "I2C":
            scl = alloc("I2C1_SCL", "I2C_SCL")
            sda = alloc("I2C1_SDA", "I2C_SDA")
            connections.append({"module": mname, "module_pin": "SCL", "module_domain": "3V3", "core_pin": scl, "net": "I2C1_SCL"})
            connections.append({"module": mname, "module_pin": "SDA", "module_domain": "3V3", "core_pin": sda, "net": "I2C1_SDA"})
        elif mtype == "UART":
            # Enforce TX <-> RX crossover automatically!
            uart_idx = next(
                (
                    idx
                    for idx in ("UART1", "UART2", "UART3")
                    if any(f"{idx}_TX" in c.funcs and c.reserved is None and n not in taken for n, c in profile.pins.items())
                    and any(f"{idx}_RX" in c.funcs and c.reserved is None and n not in taken for n, c in profile.pins.items())
                ),
                None,
            )
            if not uart_idx:
                raise RuntimeError(f"No free UART pair on {profile.board_name}")
            core_tx = alloc(f"{uart_idx}_TX")
            core_rx = alloc(f"{uart_idx}_RX")
            connections.append({"module": mname, "module_pin": "RXD", "module_domain": "3V3", "core_pin": core_tx, "net": f"{mname}_RX_FROM_MCU_TX"})
            connections.append({"module": mname, "module_pin": "TXD", "module_domain": "3V3", "core_pin": core_rx, "net": f"{mname}_TX_TO_MCU_RX"})
        elif mtype == "PWM_MOTOR":
            for sig in ("PWMA", "AIN1", "AIN2"):
                tag = "PWM" if "PWM" in sig else "GPIO"
                pin = alloc(tag)
                connections.append({"module": mname, "module_pin": sig, "module_domain": "3V3", "core_pin": pin, "net": f"{mname}_{sig}"})
        elif mtype == "ADC":
            pin = alloc("ADC")
            connections.append({"module": mname, "module_pin": "AIN", "module_domain": "3V3", "core_pin": pin, "net": f"{mname}_AIN"})
        else:
            pin = alloc("GPIO")
            connections.append({"module": mname, "module_pin": "SIG", "module_domain": "3V3", "core_pin": pin, "net": f"{mname}_SIG"})

    # Auto-add verified onboard support BOM (I2C pull-ups + decoupling + power LED; all JLC Basic 0603)
    has_i2c = i2c_scl_pin is not None
    if has_i2c:
        onboard_bom.append({"role": "I2C1_SCL/SDA pull-ups (2x)", "qty": 2, **VERIFIED_ONBOARD_PARTS["RES_10K"]})
    onboard_bom.extend([
        {"role": "Per-module decoupling (100nF X7R 50V)", "qty": max(1, len(modules)), **VERIFIED_ONBOARD_PARTS["CAP_100NF"]},
        {"role": "Carrier bulk filter (10uF X5R 10V)", "qty": 1, **VERIFIED_ONBOARD_PARTS["CAP_10UF"]},
        {"role": "Power indicator LED (green 0603)", "qty": 1, **VERIFIED_ONBOARD_PARTS["LED_GREEN"]},
        {"role": "Power LED current limit (1k 1%)", "qty": 1, **VERIFIED_ONBOARD_PARTS["RES_1K"]},
    ])

    audit = audit_wiring(profile, connections, modules=modules, has_i2c_pullups=has_i2c)
    bom_guard = audit_bom_reliability(onboard_bom, rail_voltage_v=3.3 if profile.logic_domain == "3V3" else 5.0)
    return {
        "board": profile.board_name,
        "connections": connections,
        "onboard_bom": onboard_bom,
        "audit": audit,
        "bom_guard": bom_guard,
    }


def run_selftest() -> dict[str, Any]:
    stm = stm32f103c8t6_profile()
    esp = esp32s3_devkitc1_profile()
    demo_mods = [
        {"name": "OLED_096", "type": "I2C", "domain": "3V3", "current_3v3_ma": 25},
        {"name": "MPU6050", "type": "I2C", "domain": "3V3", "current_3v3_ma": 5},
        {"name": "BT_UART", "type": "UART", "domain": "3V3", "current_3v3_ma": 40},
        {"name": "MOTOR_A", "type": "PWM_MOTOR", "domain": "3V3", "current_3v3_ma": 10},
        {"name": "NTC_ADC", "type": "ADC", "domain": "3V3", "current_3v3_ma": 2},
    ]

    stm_plan = orchestrate_modules(stm, demo_mods)
    assert stm_plan["audit"]["passed"], stm_plan["audit"]
    esp_plan = orchestrate_modules(esp, demo_mods)
    assert esp_plan["audit"]["passed"], esp_plan["audit"]
    # Verify ESP32-S3 avoided all strapping & Octal PSRAM pins
    esp_used = {c["core_pin"] for c in esp_plan["connections"]}
    assert esp_used.isdisjoint({"GPIO0", "GPIO3", "GPIO35", "GPIO36", "GPIO37", "GPIO45", "GPIO46"})

    # Fault injection: TX-to-TX, 5V into non-5V-tolerant PA0, SWDIO hijack, missing I2C pullups, power short
    bad_audit = audit_wiring(
        stm,
        [
            {"module": "BAD_UART", "module_pin": "TXD", "module_domain": "3V3", "core_pin": "PA9", "net": "BAD_TX"},
            {"module": "BAD_5V", "module_pin": "OUT", "module_domain": "5V", "core_pin": "PA0", "net": "BAD_5V"},
            {"module": "BAD_SWD", "module_pin": "SIG", "module_domain": "3V3", "core_pin": "PA13", "net": "BAD_SWD"},
            {"module": "BAD_SHORT", "module_pin": "5V", "module_domain": "5V", "core_pin": "GND", "net": "SHORT"},
            {"module": "BAD_I2C", "module_pin": "SCL", "module_domain": "3V3", "core_pin": "PB6", "net": "SCL"},
        ],
        has_i2c_pullups=False,
    )
    caught = {e["code"] for e in bad_audit["errors"]}
    assert caught == {
        "UART_TX_TO_TX_MISSING_CROSSOVER",
        "VOLTAGE_DOMAIN_HAZARD",
        "RESERVED_PIN_CONFLICT",
        "POWER_TO_GROUND_SHORT",
    }, caught
    assert any(w["code"] == "MISSING_I2C_PULLUP" for w in bad_audit["warnings"])

    # BOMGuard selftest: valid onboard BOM must be 100% JLC_BASIC & pass derating; bad BOM must be blocked
    assert stm_plan["bom_guard"]["passed"] and stm_plan["bom_guard"]["jlc_basic_ratio"] == 1.0
    bad_bom = audit_bom_reliability(
        [
            {"mpn": "CHEAP_Y5V_6V3", "kind": "CAP", "dielectric": "Y5V", "rated_v": 6.3, "rail_v": 5.0},
            {"mpn": "AMS1117-3.3", "kind": "LDO", "dropout_v": 1.1},
        ],
        rail_voltage_v=5.0,
        battery_powered=True,
    )
    bom_caught = {e["code"] for e in bad_bom["errors"]}
    assert bom_caught == {"POOR_CAP_DIELECTRIC", "CAP_VOLTAGE_DERATING_VIOLATION", "HIGH_DROPOUT_LDO_ON_BATTERY"}, bom_caught

    return {
        "selftest": "PASSED",
        "stm32_connections": len(stm_plan["connections"]),
        "esp32s3_connections": len(esp_plan["connections"]),
        "caught_fault_codes": sorted(caught),
        "caught_warning_codes": [w["code"] for w in bad_audit["warnings"]],
        "caught_bom_guard_codes": sorted(bom_caught),
    }
