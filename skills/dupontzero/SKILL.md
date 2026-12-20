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
     - 孔到孔间距 `≥ 11.8 mil`、差分对等宽对称、丝印不压焊盘、锁定母座漂移 `≤ 0.01 mil`。
6. **诚实汇报边界**：输出签核报告时，将软件已核验项与 `PENDING_PROTOTYPE_TEST`（温升、噪声、EMI、实焊手感）显式分开。
