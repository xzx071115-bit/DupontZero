# 零杜邦 DupontZero

[![DupontZero CI](https://github.com/xzx071115-bit/DupontZero/actions/workflows/ci.yml/badge.svg)](https://github.com/xzx071115-bit/DupontZero/actions/workflows/ci.yml)
[![Python 3.10+ Stdlib Only](https://img.shields.io/badge/Python-3.10%2B%20Stdlib%20Only-green.svg)](pyproject.toml)
[![Release v0.2.0](https://img.shields.io/badge/Release-v0.2.0-blue.svg)](https://github.com/xzx071115-bit/DupontZero/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

> **告别杜邦线掉线、底插镜像反接烧板、多层板表层乱灌铜导致的绿油介质退化与“0 DRC 却糊成白点/绿油盖盘”的实板惨案。**  
> 基于 **嘉立创EDA专业版**（`.eprj3` + 后台无头 CLI）的 **2 / 4 / 6 / 8 层自适应核心板扩展底板 Agent**：排母 `0.000 mil` 几何指纹锁、物理优先自适应叠层/铺铜/板角/丝印、双锁严格 DRC、双会话重开验铜与 **FabGuard 实产 Gerber/CPL/官方 BOM 交叉签核**。

`#嘉立创EDA AI生态热身赛` · **AI Agent 赛道** · [🌐 在线交互展台](https://xzx071115-bit.github.io/DupontZero/) · [📦 v0.2.0 成品与 Gerber 交付包](https://github.com/xzx071115-bit/DupontZero/releases) · [🛠 3 步 DIY 上手](docs/DIY_GUIDE.md) · [📋 立项目标验收表](docs/ACCEPTANCE.md)

<table>
  <tr>
    <td align="center" width="33.3%">
      <img src="docs/assets/evidence/case01_pcb_2d.png" alt="Case 01 STM32 4层自适应底板 2D" width="100%" /><br/>
      <b>Case 01 · STM32 4层自适应底板</b><br/>
      <sub>65.4×75.7 mm (-28%面积) · 平滑圆角 · 40P 网格丝印 · 0 串扰 0 严格 DRC</sub>
    </td>
    <td align="center" width="33.3%">
      <img src="docs/assets/evidence/case03_pcb_2d.png" alt="Case 03 ESP32-S3 4层底板 2D" width="100%" /><br/>
      <b>Case 03 · ESP32-S3 4层 RF 底板</b><br/>
      <sub>71.3×91.4 mm · 北侧 4 层 RF 全净空 · 44P 网格丝印 · 阻焊开窗 100%</sub>
    </td>
    <td align="center" width="33.3%">
      <img src="docs/assets/evidence/case04_pcb_2d.png" alt="Case 04 ESP32-S3 6层高密度底板 2D" width="100%" /><br/>
      <b>Case 04 · ESP32-S3 6层 5模块底板</b><br/>
      <sub>70.8×91.4 mm · <code>L16/L17</code> 内层信号分流 · 19 份 Gerber 全过</sub>
    </td>
  </tr>
</table>

> **10 秒零安装体验**：无需安装嘉立创EDA 或 Python，直接访问 [在线交互展台](https://xzx071115-bit.github.io/DupontZero/)（或下载本仓库双击本地 [`docs/index.html`](docs/index.html)，**零外部 CDN、全离线秒开**），即可实时切换 **2/4/6/8 层叠层、铺铜策略（`planes_only / solid`）、板角（圆角/倒角/直角）与丝印模式**，模拟底插镜像反接烧板，并打开 4 块实跑板卡的 **同尺前后对比 & 多层铜皮交互工作台**！

---

## 1. 为什么做“物理优先自适应闭环”，而不是固定模板画板？

在真实硬核硬件开发里，把同一种“圆角 + 表层满灌铜 + 网格丝印框”硬套到所有板子上是**反工程**的：
- **多层板表层乱灌铜 + 绿油覆盖**：4/6/8 层板已有独立完整内电层，外层盲目灌大面积碎铜会产生死铜天线效应、阻焊绿油（$\varepsilon_r \approx 3.3\text{–}3.8$）介质电容加载及 0603 焊盘立碑；而 2 层板却必须保留表底 `solid` GND 保证回流。
- **板角不能一刀切**：独立手持/桌面底板适合平滑圆角（`round`），工业治具适合 45° 倒角（`chamfer`），V-Cut 拼板与滑轨插卡必须允许切回 90° 直角（`square`）。
- **原生 DRC 仍存在盲区与字段陷阱**：我们在实测中发现 JLCEDA Pro `pcb_Drc.checkDetailed()` 真实返回键为 `violations / state / totalCount`（仅读 `.list` 会静默“假通过”！），且原生 DRC 不核验导出 Gerber 中的阻焊开窗与钢网是否漏开。

DupontZero v0.2 用 **确定性几何/电气引擎 + 物理自适应策略 + 避碰多通道路由器 + 双锁严格 DRC + FabGuard RS-274X Gerber 签核** 构成真正可投板闭环：

```mermaid
flowchart LR
    A["输入: 核心板 / 外部 .eprj3<br/>+ 外设 case.json (2/4/6/8L)"] --> B["MateSolver & BoardProfile<br/>顶/底 X 镜像 0.00 mil + 指纹锁<br/>自适应 pour_policy / corner / silk"]
    B --> C["PinOrchestrator & BOMGuard<br/>避保留脚 / UART交叉 / 5V隔离<br/>100% 嘉立创基础库 + 2x 耐压降额"]
    C --> D["CarrierBuilder (AABB 避碰路由)<br/>双页原理图 / 2-8L 内层分流<br/>精确排针中缝直穿 / 0 串扰"]
    D --> E["TrueGate (双锁严格 DRC + 重开验铜)<br/>checkDetailed.violations + check()===true<br/>分页飞线 / RF 0闯入 / SilkGuard S1-S6"]
    E --> F["FabGuard 实产制造包交叉签核<br/>导出真实 Gerber.zip + CPL + 官方BOM<br/>RS-274X GTS/GBS 100%开窗 + DRL对账"]
    F -->|"任意违规或漂移 >0.1mil"| G["立即阻断 + 自动回滚"]
    G -.-> D
    F -->|"全项 0 错通过"| H["一键可投板交付包<br/>.eprj3 + Gerber/CPL/BOM<br/>2D/3D图 + 同尺对比离线工作台"]
```

<details>
<summary>展开查看源码模块速查表（纯 Python 3.10+ 标准库，零第三方依赖）</summary>

| 模块 | 路径 | 核心职责 |
|---|---|---|
| **CLI 底座** | `dupontzero/eda_cli.py` | 自动发现 `lceda-pro.exe`、私有副本管理、无头会话重连、`format validate --lenient true` |
| **外部解析 & 量化指标** | `dupontzero/core_extractor.py` | 纯离线解析 `.eprj3`/`.epcb2` 真实多层铜皮、排针坐标与 SI 量化指标（板面积、走线总长、近距 `<3W` 串扰、直角数、去耦距离） |
| **对插与指纹锁** | `dupontzero/mate_solver.py` | 顶/底刚体 X 轴镜像、USB 走廊与 RF 天线全层净空、排母 SHA-256 几何指纹锁 |
| **去杜邦线编排 & BOMGuard** | `dupontzero/pin_orchestrator.py` | 避开 Boot/SWD/Strapping/PSRAM、UART 自动交叉、100% 嘉立创基础库与耐压降额审计 |
| **自适应 2–8L 成板引擎** | `dupontzero/carrier_builder.py` | 双页原理图、2/4/6/8 层叠层与 `L16/L17/L19` 内信号分流、AABB 椭圆焊盘避碰 + 排针中缝直穿路由、自适应 `round/chamfer/square` 与 `planes_only/solid` |
| **双锁重开级门禁** | `dupontzero/true_gate.py` | 双会话重开验铜、双锁原生严格 DRC（`violations` + `check(true,false,false)`）、分页飞线、BOM 实板 C 号对账、`SilkGuard S1–S6` |
| **实产制造包签核** | `dupontzero/fab_exporter.py` | 无头导出真实 `Gerber.zip` + `PickAndPlace.csv` + `BOM_JLC.csv`，解析 RS-274X（含 `G36/G37`）与 Excellon 核验 100% 阻焊/钢网开窗与钻孔对账 |
| **原生证据导图 & 同尺工作台** | `dupontzero/render_evidence.py` · `report_html.py` · `vendor_bench.py` | 原生 2D/3D/原理图 PNG 导出、单文件离线同尺前后对比与 N 层切换工作台（零 CDN）、跨 10 家模型评测台 |

</details>

---

## 2. 安装与运行模式（跨平台离线 vs Windows 无头完整签核）

DupontZero **零第三方 Python 依赖**（`pyproject.toml` 中 `dependencies = []`），支持 `pip install --no-deps -e .` 安装全局 `dupontzero` 命令：

```bash
git clone https://github.com/xzx071115-bit/DupontZero.git
cd DupontZero
pip install --no-deps -e .
```

| 运行模式 | 支持平台 | 是否需要嘉立创EDA | 立即可用命令与能力 |
|---|---|---|---|
| **离线轻量模式** | **Windows / macOS / Linux** | **不需要** | `dupontzero selftest`（全套几何/电气/RF/SilkGuard/双锁 DRC/FabGuard 阻焊盖盘离线自检）、`dupontzero extract-core <板子.eprj3>`、双击本地 [`docs/index.html`](docs/index.html) 体验物理自适应沙盒与 4 块板卡的同尺对比工作台 |
| **完整无头签核模式** | Windows 10/11 x64 | 需要 **嘉立创EDA专业版**（已实测 `4.1.128`） | `dupontzero doctor`、`dupontzero run-case ...`（真成板 + 双锁 DRC + 双会话验铜 + Gerber/CPL 导出校验 + 离线工作台）、`dupontzero export-fab`、`dupontzero true-gate`、`dupontzero render-evidence` |

---

## 3. 4 个实跑测试案例对比（覆盖 2L / 4L / 6L 与全部自适应策略）

> 所有案例均在本机 `JLCEDA Pro 4.1.128` 真实建板并跑通双锁严格 DRC + 双会话重开验铜 + **FabGuard Gerber/CPL 制造包交叉校验**，**无任何预设结果**。未安装 EDA 的评审可直接下载 [Releases v0.2.0](https://github.com/xzx071115-bit/DupontZero/releases) 压缩包核验全部 `.eprj3`、`Gerber_*.zip`、`PickAndPlace_*.csv` 与离线工作台。

| 案例 | 自适应物理策略 | 外形尺寸 & 面积 | 走线总长 & `<3W` 串扰 | 严格 DRC / 飞线 / 丝印 | FabGuard 制造包实测 | 同尺对比工作台 |
|---|---|---|---|---|---|---|
| **Case 01 · STM32 4层** | `4L · planes_only · round · grid` | `65.43 × 75.69 mm` (`4952 mm²`, **-28.0%**) | `377.4 mm` · **`0.0 mm` 串扰** | `0 (strict)` / `0` / `0` 违规 | 17 文件 · 阻焊 **100%** (128/128) · 钢网 **100%** · 105 孔 | [在线打开](https://xzx071115-bit.github.io/DupontZero/case01_report.html) |
| **Case 02 · 2层回滚基准** | `2L · solid · chamfer · minimal` | `63.50 × 75.69 mm` (`4806 mm²`) | `643.1 mm` · **`0.0 mm` 串扰** | `0 (strict)` · **+5mil 漂移自动回滚 `0.0`** | 15 文件 · 阻焊 **100%** (110/110) · 钢网 **100%** · 89 孔 | [在线打开](https://xzx071115-bit.github.io/DupontZero/case02_report.html) |
| **Case 03 · ESP32-S3 4层** | `4L · planes_only · round · grid` | `71.27 × 91.44 mm` (`6517 mm²`, **-25.0%**) | `509.6 mm` · **`0.0 mm` 串扰** | `0 (strict)` · **RF 4层 0 闯入** | 17 文件 · 阻焊 **100%** (138/138) · 钢网 **100%** · 111 孔 | [在线打开](https://xzx071115-bit.github.io/DupontZero/case03_report.html) |
| **Case 04 · ESP32-S3 6层** | `6L · planes_only · round · grid` | `70.76 × 91.44 mm` (`6470 mm²`, **-25.5%**) | `483.1 mm` (`L16/L17` 内信号) · **`0.0 mm` 串扰** | `0 (strict)` · **RF 6层 0 闯入** | **19 文件 (G1..G4)** · 阻焊 **100%** (148/148) · 钢网 **100%** · 119 孔 | [在线打开](https://xzx071115-bit.github.io/DupontZero/case04_report.html) |

复现命令示例（全系均支持 `≤100×100 mm` 嘉立创免费/特价打样）：
```powershell
dupontzero run-case case01_stm32_carrier --html docs/case01_report.html
dupontzero run-case case02_fault_injection --html docs/case02_report.html
dupontzero run-case case03_esp32s3_dock --html docs/case03_report.html
dupontzero run-case case04_6layer_dense_carrier --html docs/case04_report.html
# 也可对任意已有 .eprj3 单独导出并交叉核验 Gerber / CPL / 官方 BOM：
dupontzero export-fab path/to/project.eprj3 --out work/fab --layers 6
```

<details>
<summary>展开查看原生导出的双页原理图、3D 实体与 6 层编辑器证据图（JLCEDA Pro 4.1.128）</summary>

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case01_pcb_3d.png" alt="Case 01 3D 渲染" width="100%" /><br/>
      <b>Case 01 · STM32 4层 3D 实体渲染（平滑圆角 + 40P 网格丝印）</b>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case04_pcb_3d.png" alt="Case 04 6层 3D 渲染" width="100%" /><br/>
      <b>Case 04 · ESP32-S3 6层 5模块 3D 实体渲染</b>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case01_pcb_editor.png" alt="Case 01 PCB 编辑器" width="100%" /><br/>
      <b>Case 01 · 编辑器视图（45° 避碰走线 + 排针中缝直穿）</b>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case04_pcb_editor.png" alt="Case 04 6层 PCB 编辑器" width="100%" /><br/>
      <b>Case 04 · 6层编辑器视图（北侧黑色 RF 全层挖空 + L16/L17 内层走线）</b>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case01_sch_p1.png" alt="原理图 P1" width="100%" /><br/>
      <b>双页原理图 P1：核心板排母、显式 NC 与实查极性电源指示</b>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case01_sch_p2.png" alt="原理图 P2" width="100%" /><br/>
      <b>双页原理图 P2：外设接口、每模块就近 100nF 去耦与 I2C 上拉</b>
    </td>
  </tr>
</table>

</details>

---

## 4. 3 步自定义你的扩展底板（DIY 上手）

详细配置表与环境变量说明见 [docs/DIY_GUIDE.md](docs/DIY_GUIDE.md)：

```json
{
  "case_id": "my_6l_robot_carrier",
  "core_board": "ESP32S3_DevKitC1_44P",
  "layers": 6,
  "corner_style": "round",
  "corner_radius_mil": 120,
  "pour_policy": "auto",
  "silk_style": "adaptive",
  "mount": "top_plug",
  "modules": [
    { "ref": "J_OLED",  "name": "OLED_096", "type": "I2C",       "domain": "3V3", "current_3v3_ma": 25 },
    { "ref": "J_UART",  "name": "GPS_UART", "type": "UART",      "domain": "3V3", "current_3v3_ma": 35 },
    { "ref": "J_MOTOR", "name": "TB6612_A", "type": "PWM_MOTOR", "domain": "3V3", "current_3v3_ma": 10 },
    { "ref": "J_ADC",   "name": "BAT_DIV",  "type": "ADC",       "domain": "3V3", "current_3v3_ma": 2 }
  ]
}
```
> 只需执行 `dupontzero run-case my_board.json --html work/my_report.html`（或加 `--core-eprj3 your_core.eprj3` 适配任意外部核心板），即可一键产出 `.eprj3` + `Gerber.zip` + `PickAndPlace.csv` + `BOM_JLC.csv` + 同尺对比离线工作台！

---

## 5. 实物紫板反哺 `SilkGuard` & 诚实签核边界

<table>
  <tr>
    <td width="34%">
      <img src="docs/assets/real_board_v1_audit.jpg" alt="真实打样紫板复盘" width="100%" />
    </td>
    <td valign="top">
      <b>真实打样紫板复盘 → 沉淀 SilkGuard S1–S6 + FabGuard 双层实板护栏</b><br/><br/>
      前期真板打样（<code>15101913A_Y1_261218</code>）尽管软件 DRC 全为 0，实物仍暴露出蚂蚁糊字、<code>RST→RS</code> 压开窗切字、字符粘连及排针缺逐脚标识四大硬伤。我们已将其固化进 <a href="skills/dupontzero/SKILL.md">通用 2–8 层 Agent Skill</a>、<code>TrueGate</code>（双锁严格 DRC + SilkGuard）与 <code>FabGuard</code>（RS-274X 阻焊开窗核验），实现 4 块实板全部 <b>0 糊字 / 0 切字 / 0 粘连 / 0 绿油盖盘</b>。<br/><br/>
      👉 <a href="docs/SILKGUARD.md">查看完整实物复盘与 SilkGuard S1–S6 细则</a><br/>
      👉 <a href="docs/ACCEPTANCE.md">查看完整《立项目标验收表 v0.2.0》与诚实签核能力边界</a>
    </td>
  </tr>
</table>

- **软件确定性核验已覆盖**：2–8 层自适应叠层、排母三维镜像零误差、指纹锁防漂移、原生网表、双锁严格 DRC（`violations` + `check(true,false,false)`）、分页飞线、双会话重开验铜、BOM-实板 C 号 100% 对账、`SilkGuard S1–S6` 与 `FabGuard`（Gerber 阻焊/钢网 100% 开窗 + DRL 钻孔对账）。
- **明确单列为待实物样机实测（`PENDING_PROTOTYPE_TEST`）**：大电流持续温升、模拟采样底噪、高频/射频眼图与 EMI、手工焊接返修手感，绝不用软件检查冒充实物验证。

---

## 6. 多厂商大模型兼容评测（同一版本 · 统一 3 任务）

DupontZero 内置零依赖多协议评测台（[vendor_bench.py](dupontzero/vendor_bench.py)，支持 OpenAI 兼容 / Anthropic / Gemini / 本地 Ollama），用**同一作品版本 + 同一组 3 项标准任务**自动判分并留存可复现日志：

- **规划与适配 10 家全球厂商**：`Google` · `OpenAI` · `DeepSeekAI` · `字节跳动` · `阿里巴巴` · `腾讯` · `小米` · `Anthropic` · `智谱` · `MiniMax`（模板见 [benchmarks/vendors.example.json](benchmarks/vendors.example.json)，运行方式见 [DIY 指南第 3 步](docs/DIY_GUIDE.md#第-3-步配置大模型-api-key-运行多厂商兼容评测可选)）。

---

## 7. 开源许可

本项目采用 [MIT License](LICENSE) 开源。欢迎高校同学、创客与硬件开发者提交 Issue、分享你的核心板 `.eprj3` 或补充外设模板！
