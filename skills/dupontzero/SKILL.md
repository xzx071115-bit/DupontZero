---
name: dupontzero
description: >
  零杜邦 DupontZero：面向嘉立创EDA专业版（.eprj3 + 后台无头 CLI）的核心板扩展底板（Carrier/Shield）
  空间对插生成、母座几何指纹锁防漂移与重开级真连通签核 Agent Skill。
  当用户需要把 STM32、ESP32-S3 等核心板与外设模块/杜邦线原型转成可打样扩展底板，或需要拦截镜像反插、
  核查真飞线与重开实铜时使用。
---

# DupontZero Agent Skill

## 强制执行流程（严禁跳步或自由发挥）

1. **环境预检**：先运行 `python -m dupontzero doctor`，确认本机 `lceda-pro.exe` 可用。
2. **禁止盲猜 C 号与封装**：仅使用 [specs/stm32_min_system_spec.md](../../specs/stm32_min_system_spec.md) 和 `dupontzero/carrier_builder.py` 中经官方库实查验证的 C 号与 UUID；新增物料必须先通过 `eda.lib_Device.search` / `getByLcscIds` 查证。
3. **空间对插与指纹锁**：调用 `dupontzero.mate_solver.solve_mating()` 求解顶插（`top_plug`）或底插（`bottom_plug`，自动执行 X 轴镜像变换）的 `0.00 mil` 母座坐标，导出投影限高与 USB 插拔口禁布区，并保存 `LockGuard` SHA-256 指纹。
4. **电气防呆编排**：调用 `dupontzero.pin_orchestrator.orchestrate_modules()` 或 `audit_wiring()`，确保：
   - 无 Boot/SWD/Strapping/Octal-PSRAM 脚冲突；
   - UART 自动执行 `TX↔RX` 交叉；
   - 5V 信号绝不直灌非 5V 耐压引脚；
   - I2C 总线自动补齐上拉电阻；
   - 3.3V 总电流不超过稳压安全预算。
5. **无头成板与重开签核**：
   - 使用 `python -m dupontzero run-case <case>` 生成原生 `.eprj3` 工程；
   - 必须通过 `python -m dupontzero true-gate <eprj3> --lock <lock.json>` 双会话重开签核：
     - `format validate --lenient true` 源码 0 错误；
     - 原理图严格 ERC 0 错误 0 警告（闲置排母脚通过 `sch_SourcePin.setNoConnect` 显式标 `NC`）；
     - 私有副本重铺保存 → 独立新会话重开验证实铜一致；
     - 飞线引擎严格走 `startCalculatingRatline()` → 轮询 `active` → `cursor` 分页拉全；
     - `pcb_Drc.checkDetailed()` 距离单位显式按 `×10` 换算为 `mil`；
     - 孔到孔间距 `≥ 11.8 mil`、差分对等宽对称、锁定母座漂移 `≤ 0.1 mil`。
6. **实板丝印可读性铁律（SilkGuard — 源自真实嘉立创打样紫板复盘，严禁糊字/切字/粘连）**：
   - **S1 最小可读字号与线宽**：器件位号 `fontSize ≥ 40 mil`（1.0 mm）、`lineWidth ≥ 6 mil`（0.15 mm）；排针引脚功能标 `fontSize ≥ 35 mil`、`lineWidth ≥ 6 mil`；板名标题 `fontSize ≥ 50 mil`、`lineWidth ≥ 7 mil`；**严禁 `< 32 mil` 蚂蚁字**。
   - **S2 禁压焊盘与器件本体框**：丝印包围盒距焊盘/阻焊开窗 `≥ 6 mil`，且不得落在按键/排母/IC 塑料本体外框内（防止焊接后遮挡或被裁切）。
   - **S3 禁止字符间重叠粘连**：任意两条丝印文本包围盒净距 `≥ 8 mil`（杜绝 `RST/SW2` 或 `LED1/USB1/PWR` 挤成一团）。
   - **S4 统一正读朝向与就近归属**：全板文字统一 `0°`（正横）或 `90°`（右读），严禁 `180°` 倒立，且贴近对应器件外侧无遮挡处。
   - **S5 接插件强制逐针脚功能丝印**：外设排针旁必须标清 `3V3 / GND / SCL / SDA / TX / RX` 与 `PIN1`，插线无需翻原理图。
   - **S6 极性件本体外极性标**：LED、二极管、电容、IC 1 脚必须有焊后可见的本体外极性标记。
7. **诚实汇报边界**：输出签核报告时，将软件已核验项与 `PENDING_PROTOTYPE_TEST`（温升、噪声、EMI、实焊手感）显式分开。
