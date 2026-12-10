---
name: protel99se-design
description: "Protel 99 SE 自然语言口述制图、芯片引脚与外围电路规划、规格配置档、原理图/PCB 自动整理、HPWL 最优预布局、双层 A* 自动布线与可视化自检工作流。凡涉及 Protel 99 SE 画图、改图、芯片接线规划、整理乱掉的 SCH/PCB 或自动生成并布线 PCB 时均应遵循本技能。"
---

# Protel 99 SE 电路设计、芯片规划与自动布局布线技能

本技能配合 `protel99se` MCP 服务器（`D:\各种MCP\ProtelMCP`，共 23 个工具）使用，确保从**自然语言口述需求**到**可打开、可核对的 `.SCH` / `.NET` / `BOM.csv` / 已布局已布线 `.PCB`** 全链路严谨不出错。

---

## 一、自然语言口述制图与芯片接线规划（强制 6 步闭环）

### 第 1 步：定规格档（Design Profile），禁止瞎猜封装与工艺
- 先调用 `protel_list_profiles` 查看可用规格档：
  - `tht_standard`：直插通用规范（`AXIAL0.4`、`RAD0.2`、`RB.2/.4`、`DIP-8`、`HDR1X*`，线宽 ≥10 mil）
  - `smd_0603`：工业贴片规范（`0603`、`SOT-23`、`SOP-8`，线宽 ≥6 mil）
  - `smd_0805`：手工焊接贴片规范（`0805`、`SMA`、`SOP-8`，线宽 ≥8 mil）
- 若用户有特定板框、封装偏好或工艺要求，先确认并用 `protel_save_profile` 存成独立规格档。

### 第 2 步：芯片引脚规划与外围电路防漏清单（严禁凭空捏造引脚）
凡电路包含 IC / MCU / 电源芯片 / 运放 / 驱动芯片，**动笔画图前必须先产出结构化《芯片接线与外围电路清单》**：
1. **核对芯片引脚（Pinout）**：
   - 经典常用芯片（如 NE555、LM358、AMS1117、CH340G、74HC595、ATmega328P、STM32F103 等）列出准确引脚号与功能名。
   - **冷门芯片或未确认封装变体（如 DIP-8 vs SOIC-16）**：必须先通过搜索核实 Datasheet 引脚定义，或直接向用户确认，**绝不允许瞎编引脚号**。
2. **外围电路防漏自检（Checklist）**：
   - **电源去耦**：每颗数字 IC 的 `VCC/VDD` 附近标配 `100nF` 陶瓷电容；电源入口配 `10uF~100uF` 储能电容；并在后续布局中显式绑定 `proximity_groups`。
   - **晶振与时钟**：外接晶振必须配 2 颗匹配负载电容（如 `18pF~22pF`），并在 `proximity_groups` 中绑定紧贴 MCU。
   - **复位与启动**：MCU 核查 `NRST` 上拉电阻 + 复位电容、`BOOT0` 下拉电阻。
   - **通信总线与保护**：I2C 加 `4.7K` 上拉电阻；LED 必须串限流电阻（如 5V 配 `330R~1K`）；感性负载（继电器/电机）必须加续流二极管。
   - **悬空引脚处理**：不用的输入引脚按规范拉高/拉低或明确标注 NC，避免 ERC 单脚悬空告警。
3. 复杂电路（≥2 颗 IC 或 ≥15 颗器件）先向用户简短展示引脚分配与关键参数确认，再生成文件；简单明确的小电路可直接生成并随结果附上引脚表供复核。

### 第 3 步：生成原理图 `.SCH` + 网表 `.NET` + BOM，并强制过 ERC
- 原理图按 `左输入 → 中核心 → 右输出`、`上电源 → 下接地` 分区，所有坐标严格对齐 `10` 格栅格。
- 同步调用 `protel_create_netlist`（带 `bom_csv_path`）与 `protel_create_sch_ascii`。
- 必须检查 `validation.ok == True`（无重复位号、无未知器件、无引脚冲突、无意外单脚悬空网络）。
- 调用 `protel_render_preview` 生成原理图 SVG 预览确认无压字、无重叠。

### 第 4 步：最优布局（HPWL 最小线长 + 强就近约束）
- 调用 `protel_place_pcb_from_sch`：
  - 传入 `netlist_path` 以启用信号网表亲和度与 **HPWL（半周长总线长）迭代优化**（`optimize_hpwl=True`）。
  - 传入 `proximity_groups`（如 `[{"anchor": "U1", "satellites": ["C1", "C2", "Y1"]}]`），强制把退耦电容、晶振紧贴对应芯片摆放。
  - 自动执行接插件靠板边对齐、封装 Courtyard 防碰撞推挤与布局栅格吸附。

### 第 5 步：最佳路径布线（双层 A* 自动布线）
- 调用 `protel_autoroute_pcb` 执行纯 Python 双层 A* 避障寻路：
  - TOP 层横向优先、BOTTOM 层纵向优先，自动 Prim MST 分解多点网络、避开非同网络焊盘与走线、必要时自动打过孔换层，并对电源网自动加粗线宽。
  - 检查返回报告中的 `completion_pct`（布通率）、`unrouted`（未布通清单）、`via_count` 和 `drc.ok`。
  - 若有少量未布通连接（`completion_pct < 100%`），可适当增大板框或缩小 `grid_mil`（如 `25 -> 12.5`）重跑一次，或如实列出未布通飞线供用户在 Protel 99 SE 中手动微调 / 触发 `pcb_autoroute` 宏。

### 第 6 步：预览自检与 Protel 实机交付
- 必须输出布线后的 SVG 预览图确认无明显越界/杂乱，再汇报交付文件（`.SCH`、`.NET`、`BOM.csv`、`.PCB`、`.svg`）。
- 如用户需要直接查看效果，可调用 `protel_open_file` 在 `CLIENT99SE.exe` 中打开，必要时通过 C 层 `protel_bridge_attach` + `protel_bridge_call("capture_window")` 抓取原厂界面截图。

---

## 二、整理已有杂乱 `.SCH` / `.PCB` 文件的快捷流程
- 外部转换后位置轻度偏移/重叠 → `protel_tidy_schematic(mode="preserve_relative", ...)`
- 器件与电容彻底堆在一起 → `protel_tidy_schematic(mode="regroup_modules", ...)`
- PCB 飞件/碰撞/丝印乱 → `protel_tidy_pcb` + `protel_render_preview` 自检
