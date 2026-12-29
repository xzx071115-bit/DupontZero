# 立项目标验收表与能力边界（DupontZero v0.2.0）

> `#嘉立创EDA AI生态热身赛` · **AI Agent 赛道** · 返回 [主 README](../README.md)

## 一、逐项立项目标验收表

| 序号 | 立项目标项 | 验收判据 | 当前状态 | 源码与实测依据 |
|---|---|---|---|---|
| 1 | 嘉立创EDA后台 CLI 与 `.eprj3` 深度接入 | 无头会话私有副本、`invoke` 读写、`format validate --lenient true`、原生 2D/3D/原理图导图及实产 Gerber/CPL/BOM 导出 | **已通过实测** | [eda_cli.py](../dupontzero/eda_cli.py)、[render_evidence.py](../dupontzero/render_evidence.py)、[fab_exporter.py](../dupontzero/fab_exporter.py)（实测 `JLCEDA Pro 4.1.128`） |
| 2 | 核心板顶/底叠插刚体镜像与 `0.00 mil` 求解 | 顶插与底插脚序 X 轴镜像零误差，导出投影限高、USB 插拔走廊与 **RF 天线全层净空区** | **已通过实测** | [mate_solver.py](../dupontzero/mate_solver.py)（Case 01/02 40针、Case 03/04 44针 `max_delta_mil = 0.0`） |
| 3 | 对插母座几何指纹锁（`LockGuard`） | 母座坐标/旋转/焊盘发生 `> 0.1 mil` 漂移立即阻断并自动回滚 | **已通过实测** | Case 02 实时注入 `+5.0 mil` 漂移拦截并自动回滚恢复 `0.000 mil` + 严格 DRC 通过 |
| 4 | 去杜邦线无冲突引脚编排、协议防呆与 **`BOMGuard` 选型门禁** | 拦截 Boot/SWD/Strapping/PSRAM 误占、`TX-TX` 同向、5V 跨域混接；强制 **嘉立创基础库优先 + X7R/C0G + 电容耐压 `≥2×` 降额 + BOM 100% 实板对账** | **已通过实测** | [pin_orchestrator.py](../dupontzero/pin_orchestrator.py) + [true_gate.py](../dupontzero/true_gate.py)（4 案 100% 基础库阻容，C 号零差异） |
| 5 | **自适应 2/4/6/8 层叠层与物理优先策略** | 拒绝一刀切模板：支持 2/4/6/8 层真实内信号走线（`L16/L17/L19`）、`planes_only/solid` 铺铜策略防绿油介质耦合、`round/chamfer/square` 板角、`grid/minimal` 丝印与精确排针中缝直穿路由 | **已通过实测** | [carrier_builder.py](../dupontzero/carrier_builder.py)（4 案全实现 `0.0 mm` 近距 `<3W` 串扰，面积缩减 `-25% ~ -28%`） |
| 6 | **双锁严格 DRC 重开网关 & FabGuard 制造包交叉核验** | 同时核验 `pcb_Drc.checkDetailed().violations` + `check(true,false,false)===true`、双会话重开验铜、分页飞线、`SilkGuard S1–S6`，并解析实产 `Gerber.zip` 验证 100% `GTS/GBS` 阻焊开窗（0 绿油盖盘）、100% `GTP` 钢网与 `DRL` 钻孔对账 | **已通过实测** | [true_gate.py](../dupontzero/true_gate.py) + [fab_exporter.py](../dupontzero/fab_exporter.py)（4 案全部 `strict DRC=0 / ratline=0 / mask=100% / paste=100%`） |
| 7 | 4 个真实 `.eprj3` 可运行测试案例 + 同尺对比离线工作台 | Case 01 / 02 / 03 / 04 一键复现，产出 `.eprj3`、`Gerber.zip`、`PickAndPlace.csv`、`BOM_JLC.csv`、`Pinout.csv`、`DRC.json`、原生 2D/3D 图与 N 层同尺对比 HTML | **已全部跑通** | [cases/](../cases/)、[report_html.py](../dupontzero/report_html.py)、[evidence/](assets/evidence/) |
| 8 | 标准化通用 Agent Skill 与跨 10 家模型兼容评测台 | 通用 2–8 层物理优先 Skill + 防跑偏规则 + 统一 3 任务多协议评测台 | **Skill 已完成 / 评测台就绪** | [SKILL.md](../skills/dupontzero/SKILL.md)、[AGENTS.md](../AGENTS.md)、[vendor_bench.py](../dupontzero/vendor_bench.py) |

---

## 二、4 个真实案例实测汇总（JLCEDA Pro 4.1.128）

| 指标 | Case 01（STM32 4层） | Case 02（2层拦截与回滚） | Case 03（ESP32-S3 4层） | Case 04（ESP32-S3 6层高密度） |
|---|---|---|---|---|
| 核心板与外设数 | STM32（40P · 4 模块） | STM32（40P · 2 模块） | ESP32-S3（44P · 4 模块） | ESP32-S3（44P · 5 模块） |
| 自适应策略 | `4L · planes_only · round · grid` | `2L · solid · chamfer · minimal` | `4L · planes_only · round · grid` | `6L · planes_only · round · grid` |
| GKO 外形尺寸 | `65.43 × 75.69 mm` (`4952 mm²`) | `63.50 × 75.69 mm` (`4806 mm²`) | `71.27 × 91.44 mm` (`6517 mm²`) | `70.76 × 91.44 mm` (`6470 mm²`) |
| 实铜走线层分布 | `L1:57, L2:12` (`377.4 mm`) | `L1:73, L2:20` (`643.1 mm`) | `L1:61, L2:10` (`509.6 mm`) | `L1:61, L16:3, L17:5, L2:4` (`483.1 mm`) |
| 近距平行串扰 `<3W` | **`0.0 mm`** | **`0.0 mm`** | **`0.0 mm`** | **`0.0 mm`** |
| 双锁严格 DRC / 飞线 | `0 (strict)` / `0` | `0 (strict)` / `0` | `0 (strict)` / `0` | `0 (strict)` / `0` |
| `LockGuard` 误差 | `0.000 mil` | `+5.0 mil` 拦截 → 回滚 `0.000 mil` | `0.000 mil` | `0.000 mil` |
| `SilkGuard` / RF 闯入 | `69` 条 0 错 / N/A | `60` 条 0 错 / N/A | `75` 条 0 错 / RF 4层 0 闯入 | `79` 条 0 错 / RF 6层 0 闯入 |
| `FabGuard` Gerber 核验 | 17 文件 · 阻焊 **100%** · 105 孔 | 15 文件 · 阻焊 **100%** · 89 孔 | 17 文件 · 阻焊 **100%** · 111 孔 | **19 文件 (G1..G4)** · 阻焊 **100%** · 119 孔 |

---

## 三、诚实签核原则（能力边界声明）

- **软件确定性核验已覆盖**：排母对插三维镜像零误差、指纹锁防漂移、原生网表一致性、双锁严格 ERC/DRC、全量分页飞线、独立新会话重开实铜一致性、BOM-实板 C 号 100% 对账、孔距与差分等宽对称、`SilkGuard S1–S6` 与 `FabGuard`（实产 Gerber `GTS/GBS` 100% 阻焊开窗、`GTP` 100% 钢网与 `DRL` 钻孔核验）。
- **明确单列为待实物样机实测（`PENDING_PROTOTYPE_TEST`）**：大电流持续温升（`THERMAL_RISE_UNDER_LOAD`）、模拟采样底噪（`ANALOG_NOISE_FLOOR`）、高速/射频眼图与 EMI（`HIGH_SPEED_EYE_AND_EMI`）及手工焊接返修手感（`PHYSICAL_SOLDER_REWORK_CLEARANCE`），绝不用软件检查冒充实物验证。
