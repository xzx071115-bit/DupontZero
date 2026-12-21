# 零杜邦 DupontZero：核心板扩展底板 Agent

[![DupontZero CI](https://github.com/xzx071115-bit/DupontZero/actions/workflows/ci.yml/badge.svg)](https://github.com/xzx071115-bit/DupontZero/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+ Stdlib Only](https://img.shields.io/badge/Python-3.10%2B%20Stdlib%20Only-green.svg)](dupontzero/)

> 告别杜邦线掉线与镜像插反烧板！基于嘉立创EDA专业版（`.eprj3` + 后台无头 CLI）的核心板扩展底板（Carrier Board / Shield）空间对插生成、排母 0.000 mil 指纹锁防漂移、免费 4 层叠层、双页模块化原理图与重开级真连通签核 Agent。

`#嘉立创EDA AI生态热身赛` · **AI Agent 赛道** · **[在线交互展台（开启 GitHub Pages 后直达）](https://xzx071115-bit.github.io/DupontZero/)** · [Case 01 4层报告](docs/case01_report.html) · [Case 02 反插回滚实证](docs/case02_report.html) · [Case 03 ESP32-S3 4层报告](docs/case03_report.html)

---

## 一、解决什么真实痛点？

高校学生（电赛、智能车、毕设、课设）、创客和跨界开发者做硬件时，90% 并不是从零画芯片最小系统，而是拿现成的 **STM32 核心板、立创开发板、ESP32 开发板** 搭配 OLED、传感器、驱动模块先用杜邦线插通，再画一块**扩展底板**。但用现有通用 AI 脚本画扩展底板极易翻车：

1. **顶底镜像插反惨案**：未区分核心板“顶面插装 / 底面反插”的刚体镜像几何关系，双排母座左右脚序颠倒，上电直接烧毁核心板，或排针间距偏差导致插不进去。
2. **机械遮挡与接线冲突**：底板器件挡死核心板 USB 口或超高顶住核心板背面；误占 Boot/SWD 脚、UART `TX-TX` 同向未交叉、漏加 I2C 上拉、5V 直灌 3.3V 引脚。
3. **AI 改版漂移与“假通过”幻觉**：AI 布线或改版时擅自挪动已对齐的对插排母；且普遍存在误调无效焊盘接口、混淆 `mil` 与 `10 mil` 单位、未启动飞线引擎分页读取、未在独立新会话重开核验铺铜落盘、残留大量丝印压阻焊开窗等通病。

**DupontZero** 垂直聚焦这一场景，用**确定性几何/电气引擎 + 大模型编排 + 嘉立创EDA后台无头 CLI 实铜签核**形成完整闭环，零第三方 Python 依赖，开箱即跑。

---

## 二、核心模块架构

| 模块 | 源码位置 | 核心职责 |
|---|---|---|
| **CLI 无头会话底座** | `dupontzero/eda_cli.py` | 自动定位本机 `lceda-pro.exe`，管理私有副本、`open --headless`、`invoke`、`format validate --lenient true` 与异常清理 |
| **跨工程核心板解析器** | `dupontzero/core_extractor.py` | 纯离线解析任意外部核心板 `.eprj3`/`.epcb2`，提取排针物理坐标、板框包络、USB 朝向与安装孔 |
| **空间对插与指纹锁** | `dupontzero/mate_solver.py` | 执行顶/底叠插刚体镜像变换（`0.000 mil` 精度），生成投影限高/USB 朝向禁布区与排母几何指纹锁（`Lock Guard`） |
| **去杜邦线引脚编排器** | `dupontzero/pin_orchestrator.py` | 解析外设模块与杜邦线需求，由电气规则引擎约束 LLM 完成无冲突分配、`TX/RX` 自动交叉、I2C 上拉补齐与供电预算核算 |
| **4 层多页成板生成器** | `dupontzero/carrier_builder.py` | 双页模块化原理图（含 `setNoConnect`）、免费 4 层叠层（L15=GND / L16=3V3）、45° 倒角走线、4×M3 安装孔与防插反丝印 |
| **重开级真连通与 DFM 网关** | `dupontzero/true_gate.py` | 基于 `getState_Pad` 与孔距/差分等宽/丝印建模；强制分页飞线引擎与“重铺→保存→独立新会话重开”实铜几何比对 |
| **离线 HTML/SVG 报告** | `dupontzero/report_html.py` | 零 CDN 单文件交互显微镜：4 层铜皮切换、焊盘坐标悬停、一键模拟“忘做底插镜像烧板”红线 |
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
```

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
| 5 | 重开级真连通网关与丝印防压开窗自愈 | 分页飞线全量核验、`mil/10 mil` 校准、重铺重开验铜、孔距/差分/丝印清零 | **已通过实测** | `dupontzero/true_gate.py`（3 案例全部 `ratline=0 / drc=0 / erc=0 / silk=0`） |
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
