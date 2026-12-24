# 立项目标验收表与能力边界（DupontZero v0.1.0）

> `#嘉立创EDA AI生态热身赛` · **AI Agent 赛道** · 返回 [主 README](../README.md)

## 一、逐项立项目标验收表

| 序号 | 立项目标项 | 验收判据 | 当前状态 | 源码与实测依据 |
|---|---|---|---|---|
| 1 | 嘉立创EDA后台 CLI 与 `.eprj3` 深度接入 | 支持无头会话打开私有副本、`invoke` 读写、源码 `format validate --lenient true` 与原生 2D/3D/原理图导图 | **已通过实测** | [eda_cli.py](../dupontzero/eda_cli.py)、[render_evidence.py](../dupontzero/render_evidence.py)（实测 `JLCEDA Pro 4.1.128`） |
| 2 | 核心板顶/底叠插刚体镜像与 `0.00 mil` 求解 | 顶插与底插脚序 X 轴镜像零误差，自动导出投影限高、USB 插拔走廊与 **RF 天线全层净空区** | **已通过实测** | [mate_solver.py](../dupontzero/mate_solver.py)（Case 01 40针 / Case 03 44针 `max_delta_mil = 0.0`） |
| 3 | 对插母座几何指纹锁（`LockGuard`） | 母座坐标/旋转/焊盘发生 `> 0.1 mil` 漂移立即阻断并自动回滚 | **已通过实测** | Case 02 实时注入 `+5.0 mil` 漂移拦截并自动回滚恢复 `0.0 mil` |
| 4 | 去杜邦线无冲突引脚编排、协议防呆与 **`BOMGuard` 选型门禁** | 拦截 Boot/SWD/Strapping/PSRAM 误占、`TX-TX` 同向、5V 跨域混接；强制 **嘉立创基础库优先 + X7R/C0G + 电容耐压 `≥2×` 降额 + BOM 100% 实板对账** | **已通过实测** | [pin_orchestrator.py](../dupontzero/pin_orchestrator.py) + [true_gate.py](../dupontzero/true_gate.py)（100% 基础库阻容、15/15 C 号零差异） |
| 5 | 重开级真连通网关、**RF 净空闯入门禁**与 `SilkGuard S1–S6` | 分页飞线、`mil/10 mil` 校准、双会话重铺重开验铜、RF 天线区 `0` 焊盘/过孔/走线、孔距/差分/丝印全清零（含 40P/44P 外侧丝印） | **已通过实测** | [true_gate.py](../dupontzero/true_gate.py)（3 案例全部 `ratline=0 / drc=0 / erc=0 / rf_intrude=0 / silk_defects=0`） |
| 6 | 3 个真实 `.eprj3` 可运行测试案例 + 标准化交付包 | Case 01 / 02 / 03 一键复现，生成 `.eprj3`、`Pinout.csv`、`BOM.csv`、`DRC.json`、离线交互报告与原生 2D/3D 渲染图 | **已全部跑通** | [cases/](../cases/)、[carrier_builder.py](../dupontzero/carrier_builder.py)、[evidence/](assets/evidence/) |
| 7 | 标准化通用 Agent Skill 与防跑偏规范 | 通用 6 步布局流程 + 按需功能块子规范（RF/USB-C/DC-DC/ADC）+ 45° 钝角板框，可直接挂载至主流 Agent 宿主 | **已完成** | [SKILL.md](../skills/dupontzero/SKILL.md)、[AGENTS.md](../AGENTS.md)、[stm32_min_system_spec.md](../specs/stm32_min_system_spec.md) |
| 8 | 跨 10 家全球模型厂商统一基准实测 | 同一作品版本 + 同一组 3 项标准任务输出可复现运行记录与兼容性矩阵 | **评测台与判分器已就绪（实测归档中）** | [vendor_bench.py](../dupontzero/vendor_bench.py) + [vendors.example.json](../benchmarks/vendors.example.json) |

---

## 二、3 个真实案例核心实测指标汇总（JLCEDA Pro 4.1.128）

| 指标 | Case 01（STM32 4层） | Case 02（异常拦截与回滚基准） | Case 03（ESP32-S3 4层） |
|---|---|---|---|
| 核心板与排母数 | STM32F103C8T6（40P） | STM32F103C8T6（40P） | ESP32-S3-DevKitC-1（44P） |
| 叠层与板角工艺 | 4 层（L15=GND / L16=3V3）· 100 mil 钝角 | 2 层 · 100 mil 钝角 | 4 层 + **北侧 RF 4层全铜挖空** · 100 mil 钝角 |
| 原理图页数 & 严格 ERC | 2 页 · 0 错 0 警 | 2 页 · 0 错 0 警 | 2 页 · 0 错 0 警 |
| `LockGuard` 坐标误差 | `0.000 mil` | 注入 `+5.0 mil` 拦截 → 自动回滚 `0.000 mil` | `0.000 mil` |
| 分页飞线 / 原生 DRC | `0` / `0` | `0` / `0` | `0` / `0` |
| 双会话重开实铜一致性 | 100% 一致（4 层） | 100% 一致（2 层） | 100% 一致（4 层） |
| BOM-实板立创 C 号对账 | 15/15 零差异 | 11/11 零差异 | 15/15 零差异 |
| `SilkGuard` 违规 / 主排母外侧标注 | `0` 违规 / 40 针全标 | `0` 违规 / 40 针全标 | `0` 违规 / 44 针全标 |

---

## 三、诚实签核原则（能力边界声明）

- **软件确定性核验已覆盖**：排母对插三维镜像坐标一致性、锁定图元零漂移、原理图与 PCB 原生网表一致性、严格 ERC/DRC、全量分页飞线、独立新会话重开实铜一致性、BOM-实板立创 C 号对账、孔到孔间距、差分等宽对称与 `SilkGuard S1–S6`。
- **明确单列为待实物样机实测（`PENDING_PROTOTYPE_TEST`）**：大电流持续温升（`THERMAL_RISE_UNDER_LOAD`）、模拟采样底噪（`ANALOG_NOISE_FLOOR`）、高速/射频眼图与 EMI（`HIGH_SPEED_EYE_AND_EMI`）及手工焊接返修手感（`PHYSICAL_SOLDER_REWORK_CLEARANCE`），绝不用软件规则检查冒充实物验证。
