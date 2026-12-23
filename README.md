# 零杜邦 DupontZero：核心板扩展底板 Agent

[![DupontZero CI](https://github.com/xzx071115-bit/DupontZero/actions/workflows/ci.yml/badge.svg)](https://github.com/xzx071115-bit/DupontZero/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+ Stdlib Only](https://img.shields.io/badge/Python-3.10%2B%20Stdlib%20Only-green.svg)](dupontzero/)

> 告别杜邦线掉线与镜像插反烧板！基于嘉立创EDA专业版（`.eprj3` + 后台无头 CLI）的核心板扩展底板（Carrier Board / Shield）空间对插生成、排母 0.000 mil 指纹锁防漂移、免费 4 层叠层、双页模块化原理图与重开级真连通签核 Agent。

`#嘉立创EDA AI生态热身赛` · **AI Agent 赛道** · **[🌐 在线交互展台（GitHub Pages）](https://xzx071115-bit.github.io/DupontZero/)** · [Case 01 4层报告](https://xzx071115-bit.github.io/DupontZero/case01_report.html) · [Case 02 反插回滚实证](https://xzx071115-bit.github.io/DupontZero/case02_report.html) · [Case 03 ESP32-S3 4层报告](https://xzx071115-bit.github.io/DupontZero/case03_report.html)

> **无需安装嘉立创EDA 即可 10 秒体验**：打开 [在线交互展台](https://xzx071115-bit.github.io/DupontZero/)（中国境内用户如遇 GitHub Pages 偏慢，可直接下载本仓库双击打开本地 [`docs/index.html`](docs/index.html)，**零外部 CDN、全离线秒开**），支持切换核心板、点击 “**模拟忘做底插 X 轴镜像（烧板演示）**”、实时注入 `TX-TX` / `5V→ADC` 杜邦线故障并导出可运行 `case.json`。

---

## 一、解决什么真实痛点？

高校学生（电赛、智能车、毕设、课设）、创客和跨界开发者做硬件时，90% 并不是从零画芯片最小系统，而是拿现成的 **STM32 核心板、立创开发板、ESP32 开发板** 搭配 OLED、传感器、驱动模块先用杜邦线插通，再画一块**扩展底板**。但用现有通用 AI 脚本画扩展底板极易翻车：

1. **顶底镜像插反惨案**：未区分核心板“顶面插装 / 底面反插”的刚体镜像几何关系，双排母座左右脚序颠倒，上电直接烧毁核心板，或排针间距偏差导致插不进去。
2. **机械遮挡与接线冲突**：底板器件挡死核心板 USB 口或超高顶住核心板背面；误占 Boot/SWD 脚、UART `TX-TX` 同向未交叉、漏加 I2C 上拉、5V 直灌 3.3V 引脚。
3. **AI 改版漂移、“假通过”幻觉与实物糊字**：AI 布线或改版时擅自挪动已对齐的对插排母；且普遍存在误调无效焊盘接口、混淆 `mil` 与 `10 mil` 单位、未启动飞线引擎分页读取、未在独立新会话重开核验铺铜落盘，以及软件 0 DRC 但实物打样回来丝印过小糊字、压开窗裁切（`RST→RS`、`KEY→KE`）与排针缺逐脚标识等通病。

**DupontZero** 垂直聚焦这一场景，用**确定性几何/电气引擎 + 大模型编排 + 嘉立创EDA后台无头 CLI 实铜签核**形成完整闭环，零第三方 Python 依赖，开箱即跑。

### 真实嘉立创打样紫板复盘 → 沉淀 `SilkGuard S1–S6` 实板丝印门禁

我们在嘉立创实际下单打样首版 2 层紫板（`15101913A_Y1_261218`，软件原生 DRC 全为 0）拿到实物后，针对真板丝印可读性痛点，将 6 条工程铁律固化进 [Agent Skill](skills/dupontzero/SKILL.md)、[CarrierBuilder](dupontzero/carrier_builder.py) 与 [TrueGate](dupontzero/true_gate.py)：

<img src="docs/assets/real_board_v1_audit.jpg" alt="嘉立创真实打样紫板丝印复盘" width="480" />

| 编号 | 实物紫板暴露问题 | `SilkGuard` 确定性硬门槛（已写入 Skill + 代码门禁） |
|---|---|---|
| **S1** | 小于 `32 mil` 字符白油粘连成糊块 | 字高强制 `≥ 35 mil`（默认 `36–42 mil`）、线宽 `≥ 6 mil` |
| **S2** | `RST` 被按键焊盘切掉成 `RS`、`KEY` 成 `KE` | 丝印外接框与所有焊盘/孔开窗边距 `≥ 6 mil` |
| **S3** | `LED1/USB1/PWR`、`RS/SW2` 字符互撞 | 联合字符-字符碰撞求解器强制间距 `≥ 6 mil` |
| **S4** | 旋转排布出现倒立字 | 禁止 `180°` 倒立丝印，仅允许 `0°` / `90°` / `270°` |
| **S5** | `SWD/USART1/I2C` 排针与主排母缺逐脚标识 | 外设排针与**核心板 40P/44P 主排母外侧（插上核心板后依然可见）**全量自动生成 `35–36 mil` 逐针丝印，并加注 `3V3 LOGIC / REV 1.0` |
| **S6** | 贴片 LED/二极管焊完盖住内部极性标记 | 极性器件焊盘外侧自动加注 `+A` 外部清晰标识 |

---

## 二、核心模块架构

| 模块 | 源码位置 | 核心职责 |
|---|---|---|
| **CLI 无头会话底座** | `dupontzero/eda_cli.py` | 自动定位本机 `lceda-pro.exe`，管理私有副本、`open --headless`、`invoke`、`format validate --lenient true` 与异常清理 |
| **跨工程核心板解析器** | `dupontzero/core_extractor.py` | 纯离线解析任意外部核心板 `.eprj3`/`.epcb2`，提取排针物理坐标、板框包络、USB 朝向与安装孔 |
| **空间对插与指纹锁** | `dupontzero/mate_solver.py` | 执行顶/底叠插刚体镜像变换（`0.000 mil` 精度），生成投影限高、USB 插拔走廊与 **RF/Wi-Fi 天线全层净空区**及排母指纹锁（`Lock Guard`） |
| **去杜邦线引脚编排器** | `dupontzero/pin_orchestrator.py` | 解析外设模块与杜邦线需求，由电气规则引擎约束 LLM 完成无冲突分配、`TX/RX` 自动交叉、I2C 上拉补齐与供电预算核算 |
| **通用 6 步 4 层成板器** | `dupontzero/carrier_builder.py` | 双页模块化原理图、免费 4 层叠层 + **RF 天线铜皮挖空**、**45° 钝角板框**、强弱电分区隔离、就近去耦、**主排母外侧逐针丝印**、板边 GND 缝合过孔及 `Pinout.csv/BOM.csv/DRC.json` 交付包 |
| **重开级真连通与 DFM 网关** | `dupontzero/true_gate.py` | 基于 `getState_Pad` 与孔距/差分等宽/丝印建模；强制分页飞线引擎与“重铺→保存→独立新会话重开”实铜几何比对 |
| **离线交互展台与报告** | `docs/index.html` + `dupontzero/report_html.py` | 零安装浏览器交互沙盒（核心板/顶底镜像/故障注入/导出 JSON）+ 单文件离线 `.epcb2` SVG 4层显微镜与 `SilkGuard` 体检卡 |
| **10 家模型统一评测台** | `dupontzero/vendor_bench.py` | 同一版本与同一测试集横评 10 家全球模型厂商，输出可复现兼容性报告 |

---

## 三、环境要求与安装步骤

- **操作系统**：Windows 10 / 11 x64
- **Python**：Python 3.10+（**仅使用 Python 标准库**，无需 `pip install` 任何第三方包）
- **EDA 环境**：嘉立创EDA专业版（已实测 `JLCEDA Pro 4.1.128`，需支持 `open --headless` 与 `invoke`）

```powershell
git clone https://github.com/xzx071115-bit/DupontZero.git
cd DupontZero

# 1. 检查本机嘉立创EDA专业版后台 CLI 环境（若未在默认路径，可设置 $env:LCEDA_CLI="D:\路径\lceda-pro.exe"）
python -m dupontzero doctor

# 2. 运行对插几何镜像与排母指纹锁自检（无需安装 EDA 也可离线通过）
python -m dupontzero selftest

# 3. 跨工程直接提取任意外部核心板 .eprj3 排针坐标并生成底插镜像 LockGuard
python -m dupontzero extract-core path/to/coreboard.eprj3 --mount bottom_plug

# 4. 一键实跑 4 层双页案例并生成离线交互式 HTML/SVG 签核报告
python -m dupontzero run-case case01_stm32_carrier --html docs/case01_report.html

# 5. 直接读取外部核心板 .eprj3 跨工程生成配对底板并执行 BOM-实板 100% 对账
python -m dupontzero run-case case01_stm32_carrier --core-eprj3 path/to/coreboard.eprj3

# 6. 一键通过本机嘉立创EDA专业版无头导出原生原理图、PCB 编辑图与 2D/3D 渲染证据图
python -m dupontzero render-evidence work/case01_stm32_carrier/case01_stm32_carrier/case01_stm32_carrier.eprj3 --out docs/assets/evidence --prefix case01
```

---

## 三点五、嘉立创EDA 专业版原生渲染证据图集（JLCEDA Pro 4.1.128 实导）

> 以下所有图片均由 `python -m dupontzero render-evidence` 直接调用本机 **嘉立创EDA专业版 4.1.128** 原生渲染引擎（`sch_ManufactureData.getExportDocumentFile`、`openPcb2DPreview`、`openPcb3DPreview`）从真实 `.eprj3` 工程无头导出，绝非外部拼图或手绘效果图。

### 1. Case 01（STM32 4层扩展底板）& Case 03（ESP32-S3 4层底板 · 北侧 RF 天线全层挖空）2D / 3D 渲染

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case01_pcb_2d.png" alt="Case 01 STM32 4层底板 2D 渲染" width="100%" /><br/>
      <b>Case 01 · STM32F103C8T6 4层底板 2D 预览</b><br/>
      <sub>45° 钝角板框 · 40 根主排母外侧逐针丝印 · 就近去耦 · 0 飞线 0 DRC</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case01_pcb_3d.png" alt="Case 01 STM32 4层底板 3D 渲染" width="100%" /><br/>
      <b>Case 01 · STM32F103C8T6 4层底板 3D 预览</b><br/>
      <sub>双排 20P 排母 + 外设排针 + 0603 LED (+A) + 4×M3 安装孔</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case03_pcb_2d.png" alt="Case 03 ESP32-S3 4层底板 2D 渲染" width="100%" /><br/>
      <b>Case 03 · ESP32-S3 4层底板 2D 预览（北侧 RF 天线挖空）</b><br/>
      <sub>北侧深蓝区为 4 层全铜挖空净空 · 44 根主排母外侧逐针丝印 · 强弱电异侧分区</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case03_pcb_3d.png" alt="Case 03 ESP32-S3 4层底板 3D 渲染" width="100%" /><br/>
      <b>Case 03 · ESP32-S3 4层底板 3D 预览</b><br/>
      <sub>自动避开 Strapping/PSRAM · 15 颗避天线区 GND 缝合过孔</sub>
    </td>
  </tr>
</table>

### 2. 双页模块化原理图（严格 ERC 0 错误 0 警告）与 PCB 实铜走线视图

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case01_sch_p1.png" alt="Case 01 原理图第1页" width="100%" /><br/>
      <b>原理图第 1 页：核心板排母对插与供电指示电路</b><br/>
      <sub>标准 Power/Ground 符号 · 闲置脚显式 NC · R_LED→D_PWR 实查极性实体连线</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case01_sch_p2.png" alt="Case 01 原理图第2页" width="100%" /><br/>
      <b>原理图第 2 页：外设模块接口、每模块 100nF 去耦与 I2C 上拉</b><br/>
      <sub>BOM 与 PCB 实板立创 C 号 15/15 零差异对账</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case01_pcb_editor.png" alt="Case 01 PCB 编辑器实铜走线" width="100%" /><br/>
      <b>Case 01 · 嘉立创EDA PCB 编辑器实铜走线图</b>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/evidence/case03_pcb_editor.png" alt="Case 03 PCB 编辑器实铜走线与 RF 挖空" width="100%" /><br/>
      <b>Case 03 · 嘉立创EDA PCB 编辑器（可见北侧 RF 全层无铜区）</b>
    </td>
  </tr>
</table>

---

## 四、3 个可运行测试案例与预期结果

> 所有案例均在 `work/` 私有副本中结合嘉立创EDA后台无头 CLI 真实执行并输出 JSON/Markdown 核验报告，绝无预设静态结果。

| 案例编号 | 测试案例 | 运行命令 | 预期可核验结果 |
|---|---|---|---|
| **Case 01** | **STM32F103C8T6 核心板多外设扩展底板**（真实打样工程闭环） | `python -m dupontzero run-case case01_stm32_carrier` | 双排 20P 母座坐标误差 `0.00 mil`；压开窗丝印自动清零；分页飞线 `0` 条；重铺重开前后实铜几何一致；输出分级验收单 |
| **Case 02** | **反插 / 干涉 / 锁定漂移异常注入基准**（异常处理与回滚验证） | `python -m dupontzero run-case case02_fault_injection` | 精准拦截：① 底插镜像脚序颠倒 ② USB 朝向禁布区干涉 ③ `TX-TX` 同向直连 ④ AI 越界挪动锁定排母（触发自动回滚与图元 Diff） |
| **Case 03** | **ESP32-S3 / 立创开发板模块化去杜邦线底板**（跨核心板泛化验证） | `python -m dupontzero run-case case03_esp32s3_dock` | 自动避开 Strapping 脚完成多模块引脚编排，通过 `format validate`、原生 DRC 与分页飞线真连通签核 |

---

## 五、立项目标验收表

| 序号 | 立项目标项 | 验收判据 | 当前状态 | 代码与实测依据 |
|---|---|---|---|---|
| 1 | 嘉立创EDA后台 CLI 与 `.eprj3` 深度接入 | 支持无头会话打开私有副本、`invoke` 读写、源码 `format validate --lenient true` | **已通过实测** | `dupontzero/eda_cli.py`（实测 `JLCEDA Pro 4.1.128`） |
| 2 | 核心板顶/底叠插刚体镜像与 `0.00 mil` 求解 | 顶插与底插脚序镜像零误差，自动导出投影限高与接口朝向禁布区 | **已通过实测** | `dupontzero/mate_solver.py`（Case 01 40针 / Case 03 44针 `max_delta_mil = 0.0`） |
| 3 | 对插母座几何指纹锁（`Lock Guard`） | 母座坐标/旋转/焊盘发生 `> 0.01 mil` 漂移立即阻断并自动回滚 | **已通过实测** | Case 02 实时注入 `+5.0 mil` 漂移拦截并自动回滚恢复 `0.0 mil` |
| 4 | 去杜邦线无冲突引脚编排与协议防呆 | 拦截 Boot/SWD/PSRAM 误占、`TX-TX` 同向、跨域混接，**BOM 与实板 C 号 100% 一致** | **已通过实测** | `dupontzero/pin_orchestrator.py` + `true_gate.py`（实测 15/15 颗 C 号零差异，含每模块 `100nF` 去耦与实查极性 LED） |
| 5 | 重开级真连通网关与 `SilkGuard` 实板丝印门禁 | 分页飞线全量核验、`mil/10 mil` 校准、重铺重开验铜、孔距/差分/`SilkGuard S1–S6` 全部清零 | **已通过实测** | `dupontzero/true_gate.py`（3 案例全部 `ratline=0 / drc=0 / erc=0 / silk_defects=0`） |
| 6 | 3 个真实 `.eprj3` 可运行测试案例 | Case 01 / 02 / 03 一键复现并生成原生 `.eprj3` 与实跑签核报告 | **已全部跑通** | `cases/case01..03.json` + `dupontzero/carrier_builder.py` |
| 7 | 跨 10 家全球模型厂商统一基准实测 | 同一版本 + 同一测试集输出可复现运行日志与通过矩阵 | **评测器已就绪，待填 Key 实跑** | `dupontzero/vendor_bench.py` + `benchmarks/vendors.example.json` |
| 8 | 标准化 Agent Skill 与防跑偏规范 | 可直接挂载至 Google Antigravity 等主流宿主，禁止盲猜 C 号与假通过 | **已完成** | `skills/dupontzero/SKILL.md` + `AGENTS.md` + `specs/stm32_min_system_spec.md` |

---

## 六、跨 10 家全球模型厂商兼容性实测矩阵（持续更新）

> 遵循赛事规则：**使用同一作品版本与同一组测试样例**，按实测通过的模型原厂计数，每家均附精确模型版本、运行命令与实测记录。

| 序号 | 模型厂商 | 计划/实测模型版本 | 接入方式 | 实测状态 | 记录路径 |
|---|---|---|---|---|---|
| 1 | Google | Gemini 系列 | API / Google Antigravity | 待实测归档 | `benchmarks/` |
| 2 | OpenAI | GPT 系列 | OpenAI API | 待实测归档 | `benchmarks/` |
| 3 | DeepSeekAI | `deepseek-chat` | 官方 API | 待实测归档 | `benchmarks/` |
| 4 | 字节跳动 | 豆包 Doubao 系列 | 火山方舟 API | 待实测归档 | `benchmarks/` |
| 5 | 阿里巴巴 | 通义千问 Qwen 系列 | 百炼 API | 待实测归档 | `benchmarks/` |
| 6 | 腾讯 | 混元 Hunyuan 系列 | 混元 API | 待实测归档 | `benchmarks/` |
| 7 | 小米 | MiMo 系列 | 官方 API / 本地推理 | 待实测归档 | `benchmarks/` |
| 8 | Anthropic | Claude 系列 | Anthropic API | 待实测归档 | `benchmarks/` |
| 9 | 智谱 | GLM 系列 | 智谱开放平台 API | 待实测归档 | `benchmarks/` |
| 10 | MiniMax | MiniMax-Text 系列 | MiniMax API | 待实测归档 | `benchmarks/` |

---

## 七、能力边界说明（诚实签核原则）

- **软件确定性核验覆盖范围**：排母对插三维镜像坐标一致性、锁定图元零漂移、原理图与 PCB 原生网表一致性、DRC、全量分页飞线、重铺重开实铜几何连通及丝印压开窗检测。
- **待实物样机验证项**：大电流长期温升、模拟采样底噪、高频信号眼图/EMI 及实际焊接返修手感，均在签核报告中单列为 `PENDING_PROTOTYPE_TEST`，绝不用软件规则伪装替代物理实测。

## 八、开源许可

本项目采用 [MIT License](LICENSE) 开源。
