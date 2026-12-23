# 真实打样紫板复盘 → `SilkGuard S1–S6` 实板丝印治理规范

> 返回 [主 README](../README.md) · 在线交互展台：[index.html](index.html#real-audit)

## 一、为什么要做 `SilkGuard`？

很多 AI 画板脚本把“软件原生 DRC 报错为 0”当作终点，但我们在嘉立创实际下单打样首版 2 层紫板（订单客编 `15101913A_Y1_261218`，软件 DRC 全为 0）拿到实物后，肉眼立刻暴露出 4 类典型“AI 丝印硬伤”：

<img src="assets/real_board_v1_audit.jpg" alt="嘉立创真实打样紫色2层板丝印取证" width="560" />

1. **蚂蚁糊字**：阻容与芯片位号字号 `< 32 mil`，白油印刷在紫色阻焊上直接粘成白点，肉眼无法辨认；
2. **压开窗切字**：左下角按键旁 `RST` 被焊盘/阻焊开窗裁切成 `RS`，`KEY` 被裁切成 `KE`；
3. **字符粘连拥挤**：`RS` 与 `SW2`、`LED1/USB1/PWR` 挤成一团，无法区分归属器件；
4. **排针缺逐针脚丝印**：`SWD / USART1 / I2C / SPI` 排针和双排主排母只印组名、没有逐脚功能标，插杜邦线或拿万用表测脚时仍得反复翻原理图。

---

## 二、`SilkGuard S1–S6` 确定性硬门槛（已同时固化进 Skill、生成器与门禁）

| 编号 | 规则名称 | 确定性工程门槛 | 落地位置 |
|---|---|---|---|
| **S1** | 禁蚂蚁糊字 | 位号 `fontSize ≥ 40 mil`、引脚脚标 `≥ 35 mil`、板名 `≥ 50 mil`、线宽 `≥ 6 mil`；严禁 `< 32 mil` | [true_gate.py](../dupontzero/true_gate.py)、[SKILL.md](../skills/dupontzero/SKILL.md) |
| **S2** | 禁压开窗与本体框 | 丝印包围盒距所有焊盘/孔阻焊开窗 `≥ 6 mil`，且禁止落入按键/排母/IC 塑料本体外框 | [true_gate.py](../dupontzero/true_gate.py)、[carrier_builder.py](../dupontzero/carrier_builder.py) |
| **S3** | 禁字符互撞粘连 | 任意两条丝印包围盒净距 `≥ 8 mil`，内置联合碰撞自动求解器 | [carrier_builder.py](../dupontzero/carrier_builder.py)、[true_gate.py](../dupontzero/true_gate.py) |
| **S4** | 统一正读朝向 | 全板仅允许 `0°`（正横）或 `90°`（右读），禁止 `180°` 倒立丝印 | [true_gate.py](../dupontzero/true_gate.py) |
| **S5** | 全排针 + 主排母外侧逐针标注 | 外设排针按横/纵方向自动居中输出 `36 mil` 逐针功能标；**核心板 40P/44P 主排母每一根脚均在核心板外框外侧印出缩写丝印（插上核心板后不被挡住）**，并附 `PIN1` 与 `3V3 LOGIC / REV 1.0` | [carrier_builder.py](../dupontzero/carrier_builder.py) |
| **S6** | 极性件本体外极性标 | LED（实查 `KT-0603G` Pin 2 为阳极）、二极管等极性器件在焊盘外侧自动加注 `+A` 标识，防止焊后被本体遮挡 | [carrier_builder.py](../dupontzero/carrier_builder.py) |

---

## 三、治理前后对比（实导 2D 渲染验证）

在 Case 01（60 条丝印）与 Case 03（66 条丝印）的本机 `JLCEDA Pro 4.1.128` 实跑结果中，`SilkGuard` 四项缺陷指标均达到 **`0` 糊字 / `0` 压焊盘 / `0` 字符碰撞 / `0` 倒立（首排 `movedSilk = 0`）**：

<table>
  <tr>
    <td align="center" width="50%">
      <img src="assets/evidence/case01_pcb_2d.png" alt="Case 01 SilkGuard 治理后 2D 效果" width="100%" /><br/>
      <b>Case 01 治理后：40 针主排母外侧全标 + 外设逐针居中对齐 + 无过孔扎字</b>
    </td>
    <td align="center" width="50%">
      <img src="assets/evidence/case03_pcb_2d.png" alt="Case 03 SilkGuard 治理后 2D 效果" width="100%" /><br/>
      <b>Case 03 治理后：44 针主排母外侧全标 + RF 天线净空框清晰可读</b>
    </td>
  </tr>
</table>
