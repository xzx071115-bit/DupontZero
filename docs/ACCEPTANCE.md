# 立项目标验收表与能力边界（DupontZero v0.3.0）

> `#嘉立创EDA AI生态热身赛` · **AI Agent 赛道** · 返回 [主 README](../README.md)

## 一、逐项立项目标验收表

| 序号 | 立项目标项 | 验收判据 | 当前状态 | 源码与实测依据 |
|---|---|---|---|---|
| 1 | 嘉立创EDA后台 CLI 与 `.eprj3` 深度接入 | 无头会话私有副本、`invoke` 读写、`format validate`、原生 2D/3D/原理图导图及实产 Gerber/CPL/官方 BOM 导出 | **已通过实测** | [eda_cli.py](../dupontzero/eda_cli.py)、[render_evidence.py](../dupontzero/render_evidence.py)、[fab_exporter.py](../dupontzero/fab_exporter.py) |
| 2 | 核心板顶/底叠插刚体镜像、翻层与 `0.00 mil` 求解 | 顶插与底插脚序 X 轴镜像零误差，底插自动将排母座翻转至 `BottomLayer`，同步导出投影限高、USB 走廊与 RF 全层净空区 | **已通过实测** | [mate_solver.py](../dupontzero/mate_solver.py)（Case 01–05 全项 `max_delta_mil = 0.0`；Case 05 实测 40 针底插 `BottomLayer` 零误差） |
| 3 | 对插母座几何指纹锁（`LockGuard`） | 母座坐标/旋转/所在层发生 `> 0.1 mil` 漂移或翻层错误立即阻断并自动回滚 | **已通过实测** | Case 02 实板 `+5.0 mil` 漂移拦截并自动回滚恢复 `0.000 mil`；Case 05 实测捕获并修复 `LAYER_FLIP` |
| 4 | 去杜邦线无冲突引脚编排、协议防呆与 **`BOMGuard`** | 拦截保留脚误占、`TX-TX` 同向、5V 跨域混接；强制嘉立创基础库优先 + `X7R/C0G` + 电容 `≥2×` 降额 + BOM 100% 实板对账 | **已通过实测** | [pin_orchestrator.py](../dupontzero/pin_orchestrator.py) + [true_gate.py](../dupontzero/true_gate.py)（5 案 100% 基础库阻容，C 号零差异） |
| 5 | **自适应 2 / 4 / 6 / 8 层叠层与物理优先策略** | 全部 4 种层数（`2L/4L/6L/8L`）、3 种板角（`round/chamfer/square`）、2 种铺铜（`solid/planes_only`）与 2 种丝印（`grid/minimal`）均有真实 `.eprj3` 实跑证明 | **已全部实跑对齐** | [carrier_builder.py](../dupontzero/carrier_builder.py)（Case 01–05 全系 `0.0 mm` 近距 `<3W` 串扰） |
| 6 | **双锁严格 DRC 重开网关 & `FabGuard` 制造包签核** | 同时核验 `pcb_Drc.checkDetailed().violations` + `check(true,false,false)===true`、双会话重开验铜、`SilkGuard S1–S6`，并解析实产 `Gerber.zip` 验证 100% `GTS/GBS` 阻焊开窗（0 盖油）与 `DRL` 钻孔对账 | **已通过实测** | [true_gate.py](../dupontzero/true_gate.py) + [fab_exporter.py](../dupontzero/fab_exporter.py)（5 案全过 `strict DRC=0 / ratline=0 / mask=100% / paste=100%`） |
| 7 | 5 个实跑案例 + 外部 `.eprj3` 样例 + 独立回归测试集 | Case 01–05 一键复现；`examples/external_stm32_core_40p/` 支持跨平台离线 `extract-core`；`tests/` 含 12 项 CLI 协议与几何回归单元测试 | **已全部通过** | [cases/](../cases/)、[examples/](../examples/)、[tests/](../tests/)、[ci.yml](../.github/workflows/ci.yml) |
| 8 | 标准化通用 Agent Skill 与跨 10 家模型兼容评测台 | 通用 2–8 层物理优先 Skill + 防跑偏规则 + 统一 3 任务多协议评测台 | **Skill 完成 / 评测台待实跑归档** | [SKILL.md](../skills/dupontzero/SKILL.md)、[AGENTS.md](../AGENTS.md)、[vendor_bench.py](../dupontzero/vendor_bench.py) |

---

## 二、5 个真实案例实测汇总（JLCEDA Pro 4.1.128）

| 指标 | Case 01（4L STM32） | Case 02（2L 回滚基准） | Case 03（4L ESP32-S3） | Case 04（6L ESP32-S3） | Case 05（8L V-Cut 底插） |
|---|---|---|---|---|---|
| 核心板 & 姿态 | STM32 (40P · 顶插) | STM32 (40P · 顶插) | ESP32-S3 (44P · 顶插) | ESP32-S3 (44P · 顶插) | STM32 (40P · **底插 X 镜像**) |
| 物理策略 | `4L · planes_only · round · grid` | `2L · solid · chamfer · minimal` | `4L · planes_only · round · grid` | `6L · planes_only · round · grid` | `8L · planes_only · square(90°) · grid` |
| GKO 尺寸 | `65.43 × 75.69 mm` | `63.50 × 75.69 mm` | `71.27 × 91.44 mm` | `70.76 × 91.44 mm` | `64.92 × 80.01 mm` |
| 走线层分布 | `L1:57, L2:12` | `L1:73, L2:20` | `L1:61, L2:10` | `L1:61, L16:3, L17:5, L2:4` | `L1:72, L16:10, L19:5, L2:2` |
| 总长 / `<3W` 串扰 | `377.4 mm` / **`0.0 mm`** | `643.1 mm` / **`0.0 mm`** | `509.6 mm` / **`0.0 mm`** | `483.1 mm` / **`0.0 mm`** | `522.7 mm` / **`0.0 mm`** |
| 双锁 DRC / 飞线 | `0 (strict)` / `0` | `0 (strict)` / `0` | `0 (strict)` / `0` | `0 (strict)` / `0` | `0 (strict)` / `0` |
| 重开实铜 / `LockGuard` | 2 平面一致 / `0.0 mil` | 2 层一致 / `+5→0.0 mil` | 2 平面一致 / `0.0 mil` | 2 平面一致 / `0.0 mil` | **4 平面一致** / `0.0 mil` (底面) |
| `SilkGuard` / RF 闯入 | `69` 条 0 错 / N/A | `60` 条 0 错 / N/A | `75` 条 0 错 / RF 0 闯入 | `79` 条 0 错 / RF 0 闯入 | `74` 条 0 错 / N/A |
| `FabGuard` Gerber | 17 文件 · 阻焊 **100%** · 105 孔 | 15 文件 · 阻焊 **100%** · 89 孔 | 17 文件 · 阻焊 **100%** · 111 孔 | 19 文件 (G1..G4) · **100%** · 119 孔 | **21 文件 (G1..G6)** · **100%** · 118 孔 |

---

## 三、诚实签核原则（能力边界声明）

- **软件与制造包确定性核验已覆盖**：2/4/6/8 层叠层与内层走线、顶/底镜像坐标与器件层校验、指纹锁防漂移、双锁严格 ERC/DRC、分页飞线、双会话重开验铜、BOM-实板 C 号对账、`SilkGuard S1–S6`、`FabGuard` 阻焊/钢网 100% 开窗与钻孔对账。
- **明确保留为待实物样机实测（`PENDING_PROTOTYPE_TEST`）**：`THERMAL_RISE_UNDER_LOAD`、`ANALOG_NOISE_FLOOR`、`HIGH_SPEED_EYE_AND_EMI`、`PHYSICAL_SOLDER_REWORK_CLEARANCE`。
