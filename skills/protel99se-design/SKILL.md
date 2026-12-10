---
name: protel99se-design
description: "Protel 99 SE 电路设计、规格配置档、原理图/PCB 自动整理、原理图引导 PCB 预布局与可视化自检工作流。凡涉及 Protel 99 SE 画图、改图、整理乱掉的 SCH/PCB 或从原理图转 PCB 时均应遵循本技能。"
---

# Protel 99 SE 电路设计与排版整理技能

本技能配合 `protel99se` MCP 服务器（`D:\各种MCP\ProtelMCP`）使用，确保生成的或整理后的 `.SCH` / `.PCB` / `.NET` 在 Protel 99 SE 中打开时**布局整齐、零重叠、封装规范、电气正确**。

## 一、标准工作流（强制按序执行）

### 1. 先定规格档（Design Profile），禁止瞎猜封装
- 接到画图或整理任务时，先调用 `protel_list_profiles` 查看已有规格档：
  - `tht_standard`：直插通用规范（`AXIAL0.4`、`RAD0.2`、`RB.2/.4`、`DIP-8`、`HDR1X*`，线宽 ≥10 mil）
  - `smd_0603`：工业贴片规范（`0603`、`SOT-23`、`SOP-8`，线宽 ≥6 mil）
  - `smd_0805`：手工焊接贴片规范（`0805`、`SMA`、`SOP-8`，线宽 ≥8 mil）
- 若用户有个人/甲方特殊规格，先询问封装偏好、板框尺寸与工艺要求，必要时用 `protel_save_profile` 持久化为独立规格档再继续。

### 2. 原理图设计规范（防止电容与器件乱飞）
- **模块分区与信号流**：遵循 `左输入 → 中处理 → 右输出`、`上电源 → 下接地`。
- **退耦电容归属**：为每颗 IC 的退耦电容明确分配紧邻该 IC 电源脚的坐标或独立的“电源退耦矩阵区”，不得随意堆在原点。
- **栅格对齐**：所有器件、引脚、导线端点必须落在 `10` 单位栅格整数倍上。
- **先过网表 ERC**：同步生成 `.NET` 网表并调用 `protel_parse_netlist(..., run_erc=True)`，确认无重复位号、无未知器件、无单脚悬空网络与引脚冲突。

### 3. 整理已有“乱掉”的 `.SCH` / `.PCB` 文件
- 若用户提供外部转换后位置杂乱的 ASCII `.SCH`：
  - 仅轻微偏移/压字/重叠 → 调用 `protel_tidy_schematic(mode="preserve_relative", ...)`。
  - 器件彻底堆在一起/毫无章法 → 调用 `protel_tidy_schematic(mode="regroup_modules", ...)` 按接口/主控/阻容/电容自动分列重排。
- 若已有 ASCII `.PCB` 存在飞出板外、封装碰撞、丝印杂乱 → 调用 `protel_tidy_pcb`，并检查返回的 DRC 结果。

### 4. 根据原理图大致预排列 PCB
- 使用 `protel_place_pcb_from_sch(sch_path, output_pcb_path, netlist_path=..., profile=..., preview_svg_path=...)`：
  - 自动按原理图相对拓扑映射到目标 PCB 板框内；
  - 结合 `.NET` 网表信号亲和度把强关联小器件拉近对应 IC；
  - 按封装 Courtyard 自动推挤消除碰撞、吸附布局栅格、接插件靠板边对齐。
- 向用户如实说明：预布局提供 80 分的功能分区初版（零重叠、零飞件、方向与原理图一致），高速差分、安规爬电距离和结构安装孔仍建议在 Protel 99 SE 中做最终精调。

### 5. 交付前必须渲染预览自检
- 生成或整理完 `.SCH` / `.PCB` 后，必须调用 `protel_render_preview`（或在整理工具中传 `preview_svg_path`）输出 SVG 预览图并检查：
  1. 是否存在器件越界、明显重叠或丝印压焊盘；
  2. `drc.ok` 与 `validation.ok` 是否为 `True`；
  3. 仅在自检通过后交付文件路径，并按需调用 `protel_open_file` 在 `CLIENT99SE.exe` 中打开。
