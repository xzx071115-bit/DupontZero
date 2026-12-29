# 3 步自定义你的扩展底板（DIY 上手指南）

> 返回 [主 README](../README.md) · 想先零安装试配参数？直接打开 [在线交互沙盒](index.html#sandbox) 一键生成 `case.json`！

---

## 第 1 步：编写你的 `my_board.json`

无需写一行 Python 代码，只要声明**用的哪块核心板**、**顶插还是底插镜像**、**要整合哪些外设模块**即可：

```json
{
  "case_id": "my_smartcar_carrier",
  "core_board": "STM32F103C8T6_Core_40P",
  "layers": 6,
  "multi_page": true,
  "corner_style": "round",
  "corner_radius_mil": 120,
  "pour_policy": "auto",
  "silk_style": "adaptive",
  "mount": "top_plug",
  "core_origin_mil": [1600.0, 1600.0],
  "modules": [
    { "ref": "J_OLED",  "name": "OLED_096", "type": "I2C",       "domain": "3V3", "current_3v3_ma": 25 },
    { "ref": "J_BT",    "name": "BT_UART",  "type": "UART",      "domain": "3V3", "current_3v3_ma": 40 },
    { "ref": "J_MOTOR", "name": "TB6612_A", "type": "PWM_MOTOR", "domain": "3V3", "current_3v3_ma": 15 },
    { "ref": "J_NTC",   "name": "NTC_ADC",  "type": "ADC",       "domain": "3V3", "current_3v3_ma": 2 }
  ]
}
```

### 字段速查表

| 字段 | 可选值与说明 |
|---|---|
| `core_board` | 内置支持 `"STM32F103C8T6_Core_40P"`（40P）或 `"ESP32S3_DevKitC1_44P"`（44P，自动开启北侧 RF 4层净空挖空）；也可通过 `--core-eprj3` 直接读取任意外部核心板工程 |
| `mount` | `"top_plug"`（核心板正面顶插）或 `"bottom_plug"`（底面反插，自动执行刚体 X 轴镜像防止烧板） |
| `layers` | 支持 **`2 / 4 / 6 / 8`** 层（`4L` 适配嘉立创免费 4 层券；`6L` 自动在 `L16/L17` 内信号层分流走线；`8L` 自动构建 4 层完整参考面屏蔽带状线） |
| `pour_policy` | `"auto"`（默认：2 层板 `solid` 表底铺地保回流，4/6/8 层板 `planes_only` 仅铺独立内电层、避免外层碎铜与绿油介质加载）、`"planes_only"` 或 `"solid"` |
| `corner_style` / `corner_radius_mil` | `"round"`（平滑多段圆弧，默认 `120 mil`）、`"chamfer"`（45° 工业倒角）或 `"square"`（90° 直角，适配 V-Cut 拼板/滑轨外壳） |
| `silk_style` | `"adaptive"`（默认：宽净空 2.54mm 板自动启用 `38mil/7mil` 加粗网格框逐针标；细间距板自动降级）、`"grid"` 或 `"minimal"`（极简无框） |
| `modules[].type` | 支持 `"I2C"`（4P，自动共享总线并补齐 10kΩ 上拉）、`"UART"`（4P，自动 `TX↔RX` 交叉）、`"PWM_MOTOR"`（5P，自动隔离在左翼功率区）、`"ADC"`（3P，自动隔离在右翼模拟敏感区）、`"GPIO"`（3P） |

---

## 第 2 步：一条命令生成 `.eprj3` + 交付清单 + 原生 2D/3D 图

如果已执行 `pip install --no-deps -e .`，可直接使用全局命令 `dupontzero`（或等价使用 `python -m dupontzero`）：

```powershell
# 1. 生成原生 .eprj3、双会话重开签核、导出 Pinout.csv / BOM.csv / DRC.json 及离线交互报告
dupontzero run-case my_board.json --html work/my_report.html

# 2. 实战示例：直接导入外部任意异构 .eprj3 核心板（仓库自带 30P·900mil 与 40P·600mil 两套样例）
# 2a. 纯离线 5ms 提取异构 30P (2×15P) 900mil 排距 + Type-C 外部核心板，自动输出底插 X 镜像指纹锁（全平台免 EDA）
dupontzero extract-core examples/external_esp32_30p_900mil/external_esp32_30p_900mil.eprj3 --mount bottom_plug

# 2b. 以任意外部 .eprj3 为物理母版，单行命令生成 0.000 mil 对插底板 + Gerber/CPL 制造包（Bash / PowerShell 通用）
dupontzero run-case cases/case01_stm32_carrier.json --core-eprj3 examples/external_stm32_core_40p/external_stm32_core_40p.eprj3 --out work/from_external --html work/from_external_report.html

# 3. 一键导出本机嘉立创EDA原生 2D / 3D / 双页原理图高清 PNG 证据图
dupontzero render-evidence work/my_smartcar_carrier/my_smartcar_carrier/my_smartcar_carrier.eprj3 --out work/renders

# 4. 单独导出 JLCPCB 生产包（Gerber.zip + PickAndPlace.csv + 官方 BOM）并交叉核验阻焊开窗与钻孔
dupontzero export-fab work/my_smartcar_carrier/my_smartcar_carrier/my_smartcar_carrier.eprj3 --out work/fab --layers 6
```

---

## 第 3 步：配置大模型 API Key 运行多厂商兼容评测（可选）

DupontZero 评测台采用纯 Python 标准库（`urllib.request`），支持 **OpenAI 兼容接口（含 DeepSeek / 通义千问 / 豆包 / 混元 / 智谱 / MiniMax / 本地 Ollama）**、**Anthropic** 与 **Gemini** 三种协议：

```powershell
# 1. 复制厂商模板为本地配置（已加入 .gitignore，绝不会误传 Key）
Copy-Item benchmarks\vendors.example.json benchmarks\vendors.local.json

# 2. 通过环境变量注入你已有的任意一家或多家 API Key（按需设置）
$env:DEEPSEEK_API_KEY="sk-..."
$env:DASHSCOPE_API_KEY="sk-..."
$env:GEMINI_API_KEY="AIza..."
# 若跑本地 Ollama，无需 Key，把 base_url 指向 http://127.0.0.1:11434/v1/chat/completions 即可

# 3. 零费用离线自检 10 厂商协议解析、T4 端到端出板与自愈榜单导出：
dupontzero bench --config benchmarks/vendors.example.json --dry-run --out work/bench_dry.json --md-out work/DRYRUN_BOARD.md

# 4. 同一版本、同一组 4 项标准任务正式实跑并自动输出 JSON 日志 + 可贴进 README 的 Markdown 榜单：
dupontzero bench --config benchmarks/vendors.local.json --out benchmarks/latest_results.json --md-out benchmarks/LEADERBOARD.md
```
