# 零杜邦 DupontZero

[![DupontZero CI](https://github.com/xzx071115-bit/DupontZero/actions/workflows/ci.yml/badge.svg)](https://github.com/xzx071115-bit/DupontZero/actions/workflows/ci.yml)
[![Python 3.10+ Stdlib Only](https://img.shields.io/badge/Python-3.10%2B%20Stdlib%20Only-green.svg)](pyproject.toml)
[![Release v0.1.0](https://img.shields.io/badge/Release-v0.1.0-blue.svg)](https://github.com/xzx071115-bit/DupontZero/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

> **告别杜邦线掉线、底插镜像反接烧板与“0 DRC 却糊成白点”的丝印惨案。**  
> 基于 **嘉立创EDA专业版**（`.eprj3` + 后台无头 CLI）的核心板扩展底板（Carrier / Shield）配对生成、排母 `0.000 mil` 几何指纹锁、RF 天线全层净空、`SilkGuard` 实板丝印治理与双会话重开真连通签核 Agent。

`#嘉立创EDA AI生态热身赛` · **AI Agent 赛道** · [🌐 在线交互展台](https://xzx071115-bit.github.io/DupontZero/) · [📦 v0.1.0 成品交付包](https://github.com/xzx071115-bit/DupontZero/releases) · [🛠 3 步 DIY 上手](docs/DIY_GUIDE.md) · [📋 立项目标验收表](docs/ACCEPTANCE.md)

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case01_pcb_3d.png" alt="Case 01 STM32 4层扩展底板 3D 渲染" width="100%" /><br/>
      <b>Case 01 · STM32 4层扩展底板（JLCEDA Pro 原生 3D）</b><br/>
      <sub>45° 钝角板框 · 40 根主排母外侧逐针丝印 · 0 飞线 0 DRC · BOM 15/15 零差异</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case03_pcb_2d.png" alt="Case 03 ESP32-S3 4层底板 2D 渲染" width="100%" /><br/>
      <b>Case 03 · ESP32-S3 4层底板（JLCEDA Pro 原生 2D）</b><br/>
      <sub>北侧深蓝区 4 层 RF 天线全铜挖空 · 44 针外侧丝印 · 强弱电异侧隔离</sub>
    </td>
  </tr>
</table>

> **10 秒零安装体验**：无需安装嘉立创EDA 或 Python，直接访问 [在线交互展台](https://xzx071115-bit.github.io/DupontZero/)（或下载本仓库双击本地 [`docs/index.html`](docs/index.html)，**零外部 CDN、全离线秒开**），即可切换 STM32 / ESP32-S3、模拟 “**底插忘做 X 轴镜像（烧板演示）**”、注入杜邦线冲突并一键复制 `case.json`。

---

## 1. 解决什么痛点？闭环如何工作？

电赛、智能车、毕设与创客项目里，绝大多数人并不是从零画芯片最小系统，而是用现成的 **STM32 / ESP32-S3 / 立创开发板** 搭外设做**扩展底板**。通用 AI 画板脚本在这类场景下有三大高频翻车点：**顶底镜像插反烧板**、**改版挪偏排母与电气冲突**、以及**只看单次 API 0 报错导致的“假通过”与实物糊字**。

DupontZero 用**确定性几何/电气引擎 + 通用 6 步布局 Skill + 嘉立创EDA无头 CLI 双会话实铜签核**形成严格闭环：

```mermaid
flowchart LR
    A["输入: 核心板规格 / 外部 .eprj3<br/>+ 外设模块 case.json"] --> B["MateSolver & LockGuard<br/>顶/底 X 镜像 0.00 mil<br/>USB & RF 天线净空 + 指纹锁"]
    B --> C["PinOrchestrator<br/>LLM 编排 + 确定性电气防呆<br/>UART交叉 / 避保留脚 / 5V隔离"]
    C --> D["CarrierBuilder (通用6步)<br/>双页原理图 / 4层叠层+RF挖空<br/>45°钝角 / 40P-44P外侧丝印"]
    D --> E["TrueGate 双会话重开签核<br/>format validate / 严格ERC<br/>分页飞线 / 重开验铜 / SilkGuard"]
    E -->|"漂移 > 0.1 mil 或违规"| F["立即阻断 + 自动回滚<br/>输出图元级 Diff"]
    F -.-> D
    E -->|"全项 0 错通过"| G["标准交付包<br/>.eprj3 + Pinout/BOM CSV<br/>DRC.json + 2D/3D图 + 离线HTML"]
```

<details>
<summary>展开查看源码模块速查表（纯 Python 3.10+ 标准库，零第三方依赖）</summary>

| 模块 | 路径 | 核心职责 |
|---|---|---|
| **CLI 底座** | `dupontzero/eda_cli.py` | 自动发现 `lceda-pro.exe`、私有副本管理、无头会话重连、`format validate --lenient true` |
| **外部工程解析** | `dupontzero/core_extractor.py` | 5 ms 纯离线解析任意外部核心板 `.eprj3`/`.epcb2`，提取排针物理坐标与板框 |
| **对插与指纹锁** | `dupontzero/mate_solver.py` | 顶/底刚体 X 轴镜像、USB 走廊与 RF 天线全层净空、排母 SHA-256 几何指纹锁 |
| **去杜邦线编排** | `dupontzero/pin_orchestrator.py` | 避开 Boot/SWD/Strapping/PSRAM、UART 自动交叉、I2C 上拉与供电预算核算 |
| **通用成板引擎** | `dupontzero/carrier_builder.py` | 双页原理图、免费 4 层 + RF 铜皮挖空、45° 钝角、外侧逐针丝印、GND 缝合孔与 CSV 导出 |
| **重开级门禁** | `dupontzero/true_gate.py` | 双会话重开验铜、分页飞线、`10 mil→mil` 校准、BOM-实板 C 号对账、`SilkGuard S1–S6` |
| **原生证据导图** | `dupontzero/render_evidence.py` | 无头调用 JLCEDA Pro 导出双页原理图 PNG、PCB 编辑器与 2D/3D 预览渲染图 |
| **离线报告 & 评测** | `dupontzero/report_html.py` · `vendor_bench.py` | 单文件离线 SVG 缩放显微镜（零 CDN）+ 跨厂商大模型统一 3 任务评测台 |

</details>

---

## 2. 安装与运行模式（明确区分跨平台离线 vs 完整签核）

DupontZero **零第三方 Python 依赖**（`pyproject.toml` 中 `dependencies = []`），支持 `pip install --no-deps -e .` 安装全局 `dupontzero` 命令（也支持直接 `python -m dupontzero`）：

```bash
git clone https://github.com/xzx071115-bit/DupontZero.git
cd DupontZero
pip install --no-deps -e .
```

| 运行模式 | 支持平台 | 是否需要嘉立创EDA | 立即可用命令与能力 |
|---|---|---|---|
| **离线轻量模式** | **Windows / macOS / Linux** | **不需要** | `dupontzero selftest`（全套几何/电气/RF/SilkGuard 自检）、`dupontzero extract-core <板子.eprj3>`、本地双击 [`docs/index.html`](docs/index.html) 体验交互沙盒与 SVG 显微镜 |
| **完整无头签核模式** | Windows 10/11 x64 | 需要 **嘉立创EDA专业版**（已实测 `4.1.128`） | `dupontzero doctor`、`dupontzero run-case ...`（真成板 + 双会话重开签核 + 导出 CSV/HTML）、`dupontzero true-gate`、`dupontzero render-evidence`（导出原生 2D/3D/原理图） |

---

## 3. 3 步自定义你的扩展底板（DIY 上手）

想拿 DupontZero 画你自己的电赛/智能车/课设底板，只需 3 步（完整字段表与环境变量配置见 [docs/DIY_GUIDE.md](docs/DIY_GUIDE.md)）：

**① 写一份声明外设的 `my_board.json`**（也可在 [在线沙盒](docs/index.html#sandbox) 勾选模块一键复制）：
```json
{
  "case_id": "my_smartcar_carrier",
  "core_board": "STM32F103C8T6_Core_40P",
  "layers": 4,
  "corner_chamfer_mil": 100,
  "mount": "top_plug",
  "modules": [
    { "ref": "J_OLED",  "name": "OLED_096", "type": "I2C",       "domain": "3V3", "current_3v3_ma": 25 },
    { "ref": "J_BT",    "name": "BT_UART",  "type": "UART",      "domain": "3V3", "current_3v3_ma": 40 },
    { "ref": "J_MOTOR", "name": "TB6612_A", "type": "PWM_MOTOR", "domain": "3V3", "current_3v3_ma": 15 },
    { "ref": "J_NTC",   "name": "NTC_ADC",  "type": "ADC",       "domain": "3V3", "current_3v3_ma": 2 }
  ]
}
```
> 内置支持 `I2C` / `UART` / `PWM_MOTOR` / `ADC` / `GPIO` 外设与 `STM32F103C8T6_Core_40P` / `ESP32S3_DevKitC1_44P`，也可传 `--core-eprj3 your_core.eprj3` 直接适配任意外部核心板。

**② 一条命令生成原生 `.eprj3`、双会话签核、CSV 交付包与离线报告**：
```powershell
dupontzero run-case my_board.json --html work/my_report.html
```

**③ 一键导出嘉立创EDA原生 2D / 3D / 原理图渲染图（或配置 API Key 跑多模型评测）**：
```powershell
dupontzero render-evidence work/my_smartcar_carrier/my_smartcar_carrier/my_smartcar_carrier.eprj3 --out work/renders
```

---

## 4. 3 个可复现测试案例与原生证据图集

> 所有案例均在本机 `JLCEDA Pro 4.1.128` 私有副本中真实跑通并输出原生 `.eprj3`、`Pinout.csv`、`BOM.csv`、`DRC.json` 与离线交互报告，**无任何静态预设结果**。未安装 EDA 的评审也可直接在 [Releases v0.1.0](https://github.com/xzx071115-bit/DupontZero/releases) 下载完整成品压缩包核验。

| 案例 | 复现命令 | 本机实跑核验结果 | 离线交互显微镜 |
|---|---|---|---|
| **Case 01 · STM32 4层底板** | `dupontzero run-case case01_stm32_carrier --html docs/case01_report.html` | 40 针 `0.000 mil`；4 层重开一致；BOM 15/15；60 条丝印 0 碰撞；`0` 飞线 `0` DRC `0` ERC | [在线打开](https://xzx071115-bit.github.io/DupontZero/case01_report.html) |
| **Case 02 · 反插/漂移拦截基准** | `dupontzero run-case case02_fault_injection --html docs/case02_report.html` | 拦截 80 条底插镜像反接 + USB 遮挡 + `TX-TX`/5V 冲突；实板注入 `+5.0 mil` 漂移自动回滚恢复 `0.000 mil` | [在线打开](https://xzx071115-bit.github.io/DupontZero/case02_report.html) |
| **Case 03 · ESP32-S3 4层底板** | `dupontzero run-case case03_esp32s3_dock --html docs/case03_report.html` | 44 针 `0.000 mil`；自动避开 Strapping/PSRAM；**北侧 RF 4 层全铜挖空**；66 条丝印 0 碰撞；`0` 飞线 `0` DRC | [在线打开](https://xzx071115-bit.github.io/DupontZero/case03_report.html) |

<details>
<summary>展开查看全部原生导出的双页原理图与 PCB 实铜编辑器证据图（JLCEDA Pro 4.1.128）</summary>

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case01_sch_p1.png" alt="Case 01 原理图第1页" width="100%" /><br/>
      <b>原理图 P1：核心板排母、显式 NC 与实查极性供电指示</b>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case01_sch_p2.png" alt="Case 01 原理图第2页" width="100%" /><br/>
      <b>原理图 P2：外设接口、每模块 100nF 去耦与 I2C 上拉</b>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case01_pcb_2d.png" alt="Case 01 2D 渲染" width="100%" /><br/>
      <b>Case 01 · 2D 渲染（40 针外侧丝印 + 无过孔扎字）</b>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case03_pcb_3d.png" alt="Case 03 3D 渲染" width="100%" /><br/>
      <b>Case 03 · ESP32-S3 3D 渲染（44 针外侧丝印 + RF 挖空）</b>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case01_pcb_editor.png" alt="Case 01 PCB 编辑器" width="100%" /><br/>
      <b>Case 01 · 嘉立创EDA PCB 编辑器实铜走线视图</b>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case03_pcb_editor.png" alt="Case 03 PCB 编辑器" width="100%" /><br/>
      <b>Case 03 · 嘉立创EDA PCB 编辑器（北侧 RF 4 层无铜区）</b>
    </td>
  </tr>
</table>

</details>

---

## 5. 实物紫板反哺 `SilkGuard` & 诚实签核边界

<table>
  <tr>
    <td width="34%">
      <img src="docs/assets/real_board_v1_audit.jpg" alt="真实打样紫板复盘" width="100%" />
    </td>
    <td valign="top">
      <b>真实打样紫板复盘 → 沉淀 SilkGuard S1–S6 硬门禁</b><br/><br/>
      前期真板打样（<code>15101913A_Y1_261218</code>）尽管软件 DRC 全为 0，实物仍暴露出蚂蚁糊字、<code>RST→RS</code> 压开窗切字、字符粘连及排针缺逐脚标识四大硬伤。我们已将其固化进 <a href="skills/dupontzero/SKILL.md">通用 Agent Skill</a> 与 <code>TrueGate</code>，实现全板 <b>0 糊字 / 0 切字 / 0 粘连</b> 与 <b>40P/44P 主排母外侧全标注</b>。<br/><br/>
      👉 <a href="docs/SILKGUARD.md">查看完整实物复盘与 SilkGuard S1–S6 细则</a><br/>
      👉 <a href="docs/ACCEPTANCE.md">查看独立文档版《立项目标验收表》与能力边界声明</a>
    </td>
  </tr>
</table>

<details>
<summary>📋 展开查看完整《立项目标验收表》与诚实签核能力边界（与 <code>docs/ACCEPTANCE.md</code> 同步）</summary>

| 序号 | 立项目标项 | 验收判据 | 当前状态 | 源码与实测依据 |
|---|---|---|---|---|
| 1 | 嘉立创EDA后台 CLI 与 `.eprj3` 深度接入 | 无头会话私有副本、`invoke` 读写、`format validate --lenient true` 与原生 2D/3D/原理图导图 | **已通过实测** | `dupontzero/eda_cli.py`、`render_evidence.py`（实测 `JLCEDA Pro 4.1.128`） |
| 2 | 核心板顶/底叠插刚体镜像与 `0.00 mil` 求解 | 顶插与底插 X 轴镜像零误差，导出投影限高、USB 走廊与 RF 天线全层净空区 | **已通过实测** | `dupontzero/mate_solver.py`（Case 01 40针 / Case 03 44针 `max_delta_mil = 0.0`） |
| 3 | 对插母座几何指纹锁（`LockGuard`） | 母座坐标/旋转/焊盘发生 `> 0.1 mil` 漂移立即阻断并自动回滚 | **已通过实测** | Case 02 实时注入 `+5.0 mil` 漂移拦截并自动回滚恢复 `0.000 mil` |
| 4 | 去杜邦线无冲突引脚编排、协议防呆与 `BOMGuard` 选型门禁 | 拦截 Boot/SWD/Strapping/PSRAM 误占、`TX-TX` 同向、5V 跨域混接；强制 **嘉立创基础库优先 + X7R/C0G + 电容耐压 `≥2×` 降额**，BOM 与实板 C 号 100% 一致 | **已通过实测** | `dupontzero/pin_orchestrator.py` + `true_gate.py`（100% 基础库阻容，15/15 C 号零差异） |
| 5 | 重开级真连通网关、RF 净空闯入门禁与 `SilkGuard S1–S6` | 分页飞线、`mil/10 mil` 校准、双会话重开验铜、RF 区 `0` 焊盘/过孔/走线、孔距/差分/丝印清零（含 40P/44P 外侧丝印） | **已通过实测** | `dupontzero/true_gate.py`（3 案例全部 `ratline=0 / drc=0 / erc=0 / rf_intrude=0 / silk_defects=0`） |
| 6 | 3 个真实 `.eprj3` 可运行测试案例 + 交付包 | Case 01 / 02 / 03 一键复现，产出 `.eprj3`、`Pinout.csv`、`BOM.csv`、`DRC.json` 与交互报告 | **已全部跑通** | `cases/case01..03.json`、`dupontzero/carrier_builder.py`、`docs/assets/evidence/` |
| 7 | 标准化通用 Agent Skill 与防跑偏规范 | 通用 6 步布局流程 + RF/USB-C/DC-DC/ADC 子规范 + 45° 钝角板框 | **已完成** | `skills/dupontzero/SKILL.md`、`AGENTS.md`、`specs/stm32_min_system_spec.md` |
| 8 | 跨 10 家全球模型厂商统一基准实测 | 同一版本 + 同一组 3 项标准任务输出可复现运行记录与通过矩阵 | **评测台已就绪（实测归档中）** | `dupontzero/vendor_bench.py`、`benchmarks/vendors.example.json` |

- **软件确定性核验覆盖**：排母三维镜像零误差、指纹锁防漂移、原生原理图/PCB 网表、严格 ERC/DRC、全量分页飞线、独立新会话重开实铜一致性、BOM-实板 C 号 100% 对账、孔距/差分对称与 `SilkGuard S1–S6`。
- **明确单列为待实物样机实测（`PENDING_PROTOTYPE_TEST`）**：大电流持续温升、模拟采样底噪、高频/射频 EMI 与手工焊接返修手感，绝不用软件检查冒充物理实测。

</details>

---

## 6. 多厂商大模型兼容评测（同一版本 · 统一 3 任务）

DupontZero 内置零依赖多协议评测台（[vendor_bench.py](dupontzero/vendor_bench.py)，支持 OpenAI 兼容 / Anthropic / Gemini / 本地 Ollama），用**同一作品版本 + 同一组 3 项标准任务**（底插镜像推导、电气排错、受控 JSON 引脚编排）自动判分并留存可复现日志：

- **当前进展**：确定性评测台、判分器与 10 家全球厂商配置模板（[benchmarks/vendors.example.json](benchmarks/vendors.example.json)）均已就绪并通过 CI 校验；正在陆续接入云端与本地模型并归档实测记录。
- **规划覆盖 10 家原厂（Roadmap）**：`Google` · `OpenAI` · `DeepSeekAI` · `字节跳动` · `阿里巴巴` · `腾讯` · `小米` · `Anthropic` · `智谱` · `MiniMax`（运行方式见 [DIY 指南第 3 步](docs/DIY_GUIDE.md#第-3-步配置大模型-api-key-运行多厂商兼容评测可选)）。

---

## 7. 开源许可

本项目采用 [MIT License](LICENSE) 开源。欢迎高校同学、创客与硬件开发者提交 Issue、分享你的核心板 `.eprj3` 或补充外设模板！
