# 零杜邦 DupontZero

[![DupontZero CI](https://github.com/xzx071115-bit/DupontZero/actions/workflows/ci.yml/badge.svg)](https://github.com/xzx071115-bit/DupontZero/actions/workflows/ci.yml)
[![Python 3.10+ Stdlib Only](https://img.shields.io/badge/Python-3.10%2B%20Stdlib%20Only-green.svg)](pyproject.toml)
[![Release v0.3.0](https://img.shields.io/badge/Release-v0.3.0-blue.svg)](https://github.com/xzx071115-bit/DupontZero/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

> **说一句自然语言，把“核心板 + 散落杜邦线外设”直接变成可投板扩展底板（2/4/6/8 层自适应）——防插反烧板、防表层乱灌铜、防假通过、直出已核验 Gerber/CPL 制造包。**

`#嘉立创EDA AI生态热身赛` · **AI Agent 赛道** · [🌐 在线交互展台](https://xzx071115-bit.github.io/DupontZero/) · [📦 v0.3.0 成品与 Gerber 交付包](https://github.com/xzx071115-bit/DupontZero/releases) · [🛠 外部核心板与 3 步 DIY](docs/DIY_GUIDE.md) · [📋 立项目标验收表](docs/ACCEPTANCE.md)

<p align="center">
  <img src="docs/assets/dupontzero_demo.gif" alt="DupontZero 17秒全流程演示：自然语言 Agent 规划 -> 4/6/8层实跑 -> 紫板 SilkGuard 与 FabGuard 闭环" width="100%" />
</p>

> **10 秒零安装体验**：无需安装嘉立创EDA 或 Python，直接访问 [在线交互展台](https://xzx071115-bit.github.io/DupontZero/)（或下载仓库双击本地 [`docs/index.html`](docs/index.html)，**零外部 CDN、全离线秒开**），即可在线切换 **2/4/6/8 层叠层、铺铜策略（`planes_only/solid`）、板角（圆角/倒角/直角）与底插镜像**，并打开全部 5 块实跑板卡的 **同尺前后对比 & 多层铜皮交互工作台**。

---

## 1. AI Agent 在哪？怎么用自然语言干活？

DupontZero 不是“纯脚本画板工具”，而是采用 **「LLM 认知规划 + 确定性引擎零幻觉签核」** 的双层 AI Agent 架构：
- **AI Agent（LLM + [SKILL.md](skills/dupontzero/SKILL.md) + [AGENTS.md](AGENTS.md)）负责**：听懂用户自然语言硬件需求 → 自动选择核心板与外设接口 → 依据物理规则决定层数、铺铜策略与板角工艺 → 遇到 `TrueGate` / `LockGuard` / `FabGuard` 阻断时分析原因并自动回滚修复。
- **确定性 Python 引擎（零第三方依赖）负责**：把所有大模型容易产生幻觉的硬环节彻底锁死——顶/底插 X 轴刚体镜像（`0.000 mil`）、母座指纹锁防漂移、双锁原生严格 DRC、双会话重开验铜、RS-274X 阻焊开窗核验。

> **主流 AI 编程/Agent 宿主零配置接入**：在 **Cursor / Claude Code / Codex / Google Antigravity** 中直接打开本仓库，宿主会自动加载 [`AGENTS.md`](AGENTS.md) 与 [`skills/dupontzero/SKILL.md`](skills/dupontzero/SKILL.md)。直接发送一句自然语言即可触发全流程出板，例如：  
> *「按 DupontZero 规范，帮我把 ESP32-S3 核心板做成一块 6 层底插扩展底板（V-Cut 90° 直角、表层不盲灌铜、带 RF 全层净空），接入 OLED、GPS 串口、TB6612 与电池分压 ADC，并跑通双锁严格 DRC 与 Gerber 阻焊核验。」*

<details>
<summary>💬 展开查看端到端自然语言 Agent 执行实录（自然语言 → 抓出底层排母翻层与漂移缺陷 → 自动修复通过）</summary>

```text
👤 用户（自然语言）：
   “帮我把 STM32F103C8T6 核心板做成一块能 V-Cut 拼板的 8 层工业底插扩展底板，
    接 OLED、MPU6050、蓝牙串口、TB6612 电机驱动和 NTC 温度采集，
    别在表层乱灌碎铜影响性能，导出能直接发嘉立创的 Gerber 并帮我检查别漏开阻焊。”

🤖 AI Agent（自动加载 skills/dupontzero/SKILL.md 与 AGENTS.md）：
   [思考与规划]
   1. 识别核心板 STM32F103C8T6_Core_40P，姿态 mount="bottom_plug"（必须执行 X 轴刚体镜像并将排母座翻转至 BottomLayer）；
   2. 识别 V-Cut 拼板要求 → corner_style="square" (R=0)；拒绝表层碎铜 → pour_policy="planes_only"；
   3. 8 层叠层规划 → L1(Top) / L15(GND) / L16(InSig1) / L17(GND) / L18(3V3) / L19(InSig2) / L20(GND) / L2(Bot)；
   4. 生成 cases/case05_8layer_vcut_carrier.json → 调用 dupontzero run-case 执行无头建板与签核。

🛡️ 自动门禁与异常自愈回环（真实发生于 v0.3 开发实测）：
   - LockGuard 首轮拦截：检测到 40 根底插排母焊盘坐标已镜像，但排母封装仍停留在 TopLayer（LAYER_FLIP × 40）→ 门禁阻断！
   - AI Agent 定位根因：修改 placeExactHeader() 在底插模式下先将排母切至 layer=2 (BottomLayer) 再做双遍坐标对齐，并修复 true_gate.py 按器件层判定底插面。
   - 重跑签核全部通过：
     ✅ 8 层实铜重开一致（4 完整内平面）｜ 严格双锁 DRC = 0 ｜ 分页飞线 = 0 ｜ 近距串扰 = 0.0 mm
     ✅ LockGuard = 0.000 mil (40 针全在 BottomLayer，PIN1/VBAT 自动镜像至右侧)
     ✅ FabGuard = PASS（21 份 Gerber 含 .G1..G6，GTS/GBS 阻焊开窗 100.0%，114+4=118 钻孔一致，64.9×80.0 mm）
```

</details>

```mermaid
flowchart LR
    U["用户一句自然语言需求<br/>或外部核心板 .eprj3"] --> A["AI Agent (LLM + SKILL.md)<br/>需求拆解 / 外设规划 / 自适应物理策略"]
    A --> B["MateSolver & BOMGuard<br/>顶/底 X 镜像 0.00 mil + 指纹锁<br/>100% 嘉立创基础库 + 2x 耐压降额"]
    B --> C["CarrierBuilder (2/4/6/8L)<br/>双页原理图 / 内层分流 / 中缝直穿<br/>planes_only 防表层绿油介质耦合"]
    C --> D["TrueGate (双锁严格 DRC)<br/>checkDetailed.violations + check()===true<br/>双会话重开验铜 / SilkGuard S1-S6"]
    D --> E["FabGuard (RS-274X / DRL)<br/>真实 Gerber.zip + CPL + 官方 BOM<br/>GTS/GBS 阻焊 100% 开窗 + 钻孔对账"]
    E -->|"漂移 / DRC / 盖油违规"| F["阻断 + Agent 定位回滚修复"]
    F -.-> A
    E -->|"全项 0 错通过"| G["可投板交付包<br/>.eprj3 + Gerber/CPL/BOM<br/>2D/3D图 + 同尺对比离线工作台"]
```

---

## 2. 5 个本机实跑案例（2L / 4L / 6L / 8L · 圆角 / 倒角 / 拼板直角 · 顶插 / 底插镜像全覆盖）

> 全部 5 个案例均在本机 **嘉立创EDA专业版 `4.1.128`** 真实建板、双锁严格 DRC 签核并导出真实 `Gerber_*.zip` + `PickAndPlace_*.csv` + `BOM_JLC_*.csv`，**宣传的每一项层数、板角、铺铜与镜像能力均有实跑工程证据**。未安装 EDA 的评审可在 [Releases v0.3.0](https://github.com/xzx071115-bit/DupontZero/releases) 下载完整压缩包核验。

| 案例 | 自适应物理策略 & 姿态 | GKO 尺寸 & 面积 | 走线层 & `<3W` 串扰 | 双锁严格 DRC / 飞线 / 丝印 | FabGuard 实产制造包 | 同尺对比工作台 |
|---|---|---|---|---|---|---|
| **Case 01 · STM32 4层** | `4L · planes_only · round · grid · 顶插` | `65.43 × 75.69 mm` (**-28.0%**) | `L1/L2` · `377.4 mm` · **`0.0 mm`** | `0 (strict)` / `0` / `0` 错 | 17 文件 · 阻焊 **100%** · 105 孔 | [在线打开](https://xzx071115-bit.github.io/DupontZero/case01_report.html) |
| **Case 02 · 2层回滚基准** | `2L · solid · chamfer · minimal · 顶插` | `63.50 × 75.69 mm` | `L1/L2` · `643.1 mm` · **`0.0 mm`** | `0 (strict)` · **+5mil 漂移回滚 `0.0`** | 15 文件 · 阻焊 **100%** · 89 孔 | [在线打开](https://xzx071115-bit.github.io/DupontZero/case02_report.html) |
| **Case 03 · ESP32-S3 4层** | `4L · planes_only · round · grid · 顶插` | `71.27 × 91.44 mm` (**-25.0%**) | `L1/L2` · `509.6 mm` · **`0.0 mm`** | `0 (strict)` · **RF 4层 0 闯入** | 17 文件 · 阻焊 **100%** · 111 孔 | [在线打开](https://xzx071115-bit.github.io/DupontZero/case03_report.html) |
| **Case 04 · ESP32-S3 6层** | `6L · planes_only · round · grid · 顶插` | `70.76 × 91.44 mm` (**-25.5%**) | `L1/L16/L17/L2` · `483.1 mm` · **`0.0 mm`** | `0 (strict)` · **RF 6层 0 闯入** | **19 文件 (G1..G4)** · 阻焊 **100%** · 119 孔 | [在线打开](https://xzx071115-bit.github.io/DupontZero/case04_report.html) |
| **Case 05 · STM32 8层底插** | `8L · planes_only · square(90°) · grid · 底插镜像` | `64.92 × 80.01 mm` | `L1/L16/L19/L2` · `522.7 mm` · **`0.0 mm`** | `0 (strict)` · **底插排母 `0.0 mil`** | **21 文件 (G1..G6)** · 阻焊 **100%** · 118 孔 | [在线打开](https://xzx071115-bit.github.io/DupontZero/case05_report.html) |

<details>
<summary>🏛️ 展开查看全部 4L / 6L / 8L 原生 2D / 3D / 编辑器与双页原理图高清证据图</summary>

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case01_pcb_2d.png" alt="Case 01 STM32 4层 2D" width="100%" /><br/>
      <b>Case 01 · STM32 4层（平滑圆角 + 40P 网格丝印）</b>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case03_pcb_2d.png" alt="Case 03 ESP32-S3 4层 2D" width="100%" /><br/>
      <b>Case 03 · ESP32-S3 4层（北侧 RF 4层全净空 + 中缝直穿）</b>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case04_pcb_2d.png" alt="Case 04 ESP32-S3 6层 2D" width="100%" /><br/>
      <b>Case 04 · ESP32-S3 6层 5模块（L16/L17 内层走线）</b>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case05_pcb_3d.png" alt="Case 05 STM32 8层底插 3D" width="100%" /><br/>
      <b>Case 05 · STM32 8层底插（90° V-Cut 直角 + 排母物理翻底层）</b>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case01_sch_p1.png" alt="双页原理图 P1" width="100%" /><br/>
      <b>双页原理图 P1：核心板排母、显式 NC 与实查极性供电指示</b>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case01_sch_p2.png" alt="双页原理图 P2" width="100%" /><br/>
      <b>双页原理图 P2：外设接口、每模块就近 100nF 去耦与 I2C 上拉</b>
    </td>
  </tr>
</table>

</details>

---

## 3. 安装、离线复现与外部任意 `.eprj3` 核心板导入

DupontZero **100% 纯 Python 3.10+ 标准库、零第三方依赖**（CI 内置 AST 审计 + 12 项独立单元测试）：

```bash
git clone https://github.com/xzx071115-bit/DupontZero.git
cd DupontZero
pip install --no-deps -e .
```

| 运行模式 | 支持平台 | 是否需要嘉立创EDA | 立即可用命令 |
|---|---|---|---|
| **离线轻量模式** | **Windows / macOS / Linux** | **不需要** | `dupontzero selftest`、`python -m unittest discover -s tests -v`、`dupontzero extract-core examples/external_stm32_core_40p/external_stm32_core_40p.eprj3 --mount bottom_plug`、双击 [`docs/index.html`](docs/index.html) |
| **完整无头签核模式** | Windows 10/11 x64 | 需要 **嘉立创EDA专业版**（实测 `4.1.128`） | `dupontzero doctor`、`dupontzero run-case case05_8layer_vcut_carrier --html docs/case05_report.html`、`dupontzero export-fab`、`dupontzero render-evidence` |

### 打破“写死模板”：直接导入任意异构第三方 `.eprj3` 核心板

仓库内置两套完全不同排针规格的真实外部工程样例（可直接跨平台离线验证，打破“只特化 40P”质疑）：
- **异构 30P · 900 mil 排距 + Type-C（ESP32-DevKit-30P 规格，非内置针数/排距）**：[`examples/external_esp32_30p_900mil/`](examples/external_esp32_30p_900mil/) — 自动过滤 16 脚 Type-C 连接器、提取 `J_L15/J_R15` 共 30 针与真实网络名，自动识别南侧 USB 插拔净空区。
- **标准 40P · 600 mil 排距（STM32 规格）**：[`examples/external_stm32_core_40p/`](examples/external_stm32_core_40p/)。

```bash
# ① 纯离线 5ms 提取异构 30P · 900mil 外部核心板真实排针、USB 净空与底插 X 镜像指纹锁（Windows/macOS/Linux 通用）
dupontzero extract-core examples/external_esp32_30p_900mil/external_esp32_30p_900mil.eprj3 --mount bottom_plug

# ② 直接以外部 .eprj3 为物理母版，一键生成 0.000 mil 对插底板 + 生产 Gerber 包（单行命令，Bash / PowerShell 通用）
dupontzero run-case cases/case01_stm32_carrier.json --core-eprj3 examples/external_stm32_core_40p/external_stm32_core_40p.eprj3 --out work/from_external --html work/from_external_report.html
```
完整字段表与自定义配置指南见 [docs/DIY_GUIDE.md](docs/DIY_GUIDE.md)。

---

## 4. 源码架构与防退化回归体系

<details>
<summary>展开查看源码模块、独立回归测试集（tests/）与核心物理原则</summary>

- **拒绝一刀切物理策略**：4/6/8 层板默认 `planes_only`（独立完整内电层、表层不盲灌碎铜，避免死铜天线效应与绿油介质电容加载），2 层板保留 `solid` 表底铺地保回流；板角支持 `round / chamfer / square`；丝印按净空与间距自适应 `grid / minimal`。
- **独立单元测试与 JLCEDA CLI 回归保护（[`tests/`](tests/)）**：覆盖 `pcb_Drc.checkDetailed()` 的 `violations/state/totalCount` 及未来版本未知结构失败闭锁回归（`test_true_gate_drc_schema.py`）、RS-274X `G36/G37` 与 8 层 Gerber 核验（`test_fab_guard.py`）、顶底镜像/指纹锁/`BOMGuard`/自适应策略（`test_mate_and_orchestrator.py`）与外部 `.eprj3` 解析（`test_core_extractor.py`）。

| 模块 | 路径 | 核心职责 |
|---|---|---|
| **CLI 底座** | `dupontzero/eda_cli.py` | 自动发现 `lceda-pro.exe`、私有副本、无头重连、`format validate` |
| **外部解析 & SI 指标** | `dupontzero/core_extractor.py` | 离线解析 `.epcb2` 多层铜皮、外部核心板排针及板面积/串扰/去耦指标 |
| **对插与指纹锁** | `dupontzero/mate_solver.py` | 顶/底刚体 X 轴镜像、USB/RF 净空区、SHA-256 排母坐标指纹锁 |
| **电气防呆 & BOMGuard** | `dupontzero/pin_orchestrator.py` | 避保留脚、UART 交叉、100% 嘉立创基础库与 2× 耐压降额审计 |
| **自适应 2–8L 成板引擎** | `dupontzero/carrier_builder.py` | 双页原理图、2/4/6/8L 内层分流、AABB 椭圆焊盘避碰 + 排针中缝直穿路由 |
| **双锁严格 DRC 门禁** | `dupontzero/true_gate.py` | 双会话重开验铜、`checkDetailed().violations` + `check()===true`、`SilkGuard S1–S6` |
| **实产 Gerber 核验** | `dupontzero/fab_exporter.py` | 导出并交叉校验真实 `Gerber.zip`、`PickAndPlace.csv`、`BOM_JLC.csv` |
| **导图 / 对比工作台 / 评测** | `render_evidence.py` · `report_html.py` · `vendor_bench.py` | 原生 2D/3D/原理图导图、同尺 N 层离线工作台、跨 10 家模型评测台 |

</details>

---

## 5. 实物紫板反哺 `SilkGuard` & 诚实签核边界

<table>
  <tr>
    <td width="34%">
      <img src="docs/assets/real_board_v1_audit.jpg" alt="真实打样紫板复盘" width="100%" />
    </td>
    <td valign="top">
      <b>真实打样紫板复盘 → 沉淀 SilkGuard S1–S6 + FabGuard 双层实板护栏</b><br/><br/>
      前期真板打样（<code>15101913A_Y1_261218</code>）尽管软件 DRC 全为 0，实物仍暴露糊字、<code>RST→RS</code> 压开窗切字、字符粘连与排针缺标四大硬伤。现已将其固化进 <a href="skills/dupontzero/SKILL.md">通用 2–8 层 Agent Skill</a>、<code>TrueGate</code> 与 <code>FabGuard</code>，5 块实板全部达到 <b>0 糊字 / 0 切字 / 0 粘连 / 0 绿油盖盘</b>。<br/><br/>
      👉 <a href="docs/SILKGUARD.md">查看完整紫板取证与 SilkGuard S1–S6 细则</a><br/>
      👉 <a href="docs/ACCEPTANCE.md">查看完整《立项目标验收表 v0.3.0》与 5 案例汇总</a>
    </td>
  </tr>
</table>

- **软件与制造包确定性核验已覆盖**：2/4/6/8 层自适应叠层、顶/底 X 镜像与底插翻层、指纹锁防漂移、双锁严格 DRC、分页飞线、双会话重开验铜、BOM 100% 实板对账、`SilkGuard S1–S6` 与 `FabGuard`（Gerber 阻焊/钢网 100% 开窗 + DRL 钻孔对账）。
- **明确保留为待实物样机实测（`PENDING_PROTOTYPE_TEST`）**：大电流持续温升、模拟采样底噪、高速/射频 EMI 及手工焊接返修手感（5 块板卡均在 `≤100×100 mm` 免费/特价打样范围内，后续将用已核验 Gerber 实打新板补齐实物微距对比）。

---

## 6. 跨 10 家模型厂商统一 4 任务评测台（含端到端出板、门禁自愈与自动榜单）

DupontZero 内置纯标准库多协议评测台（[vendor_bench.py](dupontzero/vendor_bench.py)，支持 OpenAI 兼容 / Anthropic / Gemini / 本地 Ollama，兼容 DeepSeek-R1/QwQ 等 `<think>` 推理标签），用**同一作品版本 + 同一组 4 项确定性任务**自动判分、自动记录**首轮通过率 vs 门禁拦截后自愈通过率、平均耗时与 Token 消耗**，并一键导出可直接贴入 README 的 Markdown 榜单：

- **4 项统一标准任务**：`T1` STM32 冲突检测与引脚编排 · `T2` 底插镜像/电气故障诊断 + `10 mil` 单位校准 · `T3` ESP32-S3 避 Strapping/PSRAM 编排 · **`T4` 端到端自然语言需求 → 完整 `case.json` → 离线通过 `MateSolver + BoardProfile + BOMGuard` 全门禁**。
- **零费用回归校验与一键出榜**：
  ```bash
  # 零 API 费用验证 10 家协议解析、门禁自愈闭环与 Markdown 榜单导出（已纳入 CI）
  dupontzero bench --config benchmarks/vendors.example.json --dry-run --out work/bench_dry.json --md-out work/DRYRUN_BOARD.md
  # 配置任意多家 API Key 或本地 Ollama 后实跑直出正式榜单：
  dupontzero bench --config benchmarks/vendors.local.json --out benchmarks/latest_results.json --md-out benchmarks/LEADERBOARD.md
  ```
- **当前状态（诚实口径）**：4 任务引擎、自动自愈判分器、16 项回归测试（含 [test_vendor_bench.py](tests/test_vendor_bench.py)）与 10 家原厂模板（`Google` / `OpenAI` / `DeepSeekAI` / `字节跳动` / `阿里巴巴` / `腾讯` / `小米` / `Anthropic` / `智谱` / `MiniMax`，见 [vendors.example.json](benchmarks/vendors.example.json)）均已就绪并通过 CI；坚持零编造跑分原则，待统一实跑云端/本地模型后直接归档 `LEADERBOARD.md` 实测表。

---

## 7. 开源许可与社区共建

本项目采用 [MIT License](LICENSE) 开源。欢迎通过仓库结构化 Issue 表单参与共建：
- 🔌 [提交你常用的核心板档案（.eprj3 / 引脚定义）](https://github.com/xzx071115-bit/DupontZero/issues/new?template=submit_core_board.yml)
- 🧩 [申请新增外设模块模板（CAN / RS485 / LoRa / 舵机等）](https://github.com/xzx071115-bit/DupontZero/issues/new?template=add_peripheral_module.yml)
