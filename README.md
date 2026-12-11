# Protel99SE-MCP

为经典电路设计软件 **Protel 99 SE** 打造的分层 **Model Context Protocol (MCP)** 服务器，采用 **A + B + C 三层架构**：

- **Layer A（无头文件与数据库引擎 — 生产可用）**：纯 Python 无头解析与生成 Protel 99 SE 文件，不依赖 32 位 GUI、零弹窗、零驱动冲突。
  - `.DDB`（Microsoft Jet 3.5/4.0）目录树扫描、元数据读取与文档提取
  - `System/*.ins` 官方 `Server:Process` 全量命令字典检索（实测可解析 860+ 条原生命令）
  - Protel Standard `.NET` 网表解析、生成、ERC 基础校验（重复位号、单脚悬空网络、未知器件、引脚冲突）与 BOM CSV 导出
  - Protel 原生 ASCII `.SCH` 原理图生成与解析
  - Protel PCB 4.0 ASCII / Binary 记录解析、ASCII `.PCB` 生成与基础 DRC 检查（线宽、过孔孔径、焊环、越界）
- **Layer B（ClientBasic 宏编排与启动器 — 生产可用）**：
  - 基于本机 `System/*.ins` 校验的参数化 ClientBasic (`.bas`) 宏生成与静态语法检查
  - 内置常用预置流程（全部保存、原理图/PCB BOM、网表状态、自动布线、Gerber 制造输出、清除 DRC 标记）
  - 安全的 `CLIENT99SE.exe` 进程状态检测与文件打开器
- **Layer C（32 位进程内插件桥 — 已编译实机打通）**：
  - 32 位静态链接 `ProtelMcpBridge.dll`（进程内 Named Pipe JSON 服务）+ Unicode 安全 32 位加载器 `ProtelBridgeLoader.exe`，零修改 `D:\Protel` 原文件
  - 支持在运行中的 `CLIENT99SE.exe` 进程内实时执行：`ping`、`get_state`（读取主窗口与 MDI 子窗口）、`list_exports`（解析进程内 `ClientApi_*` 地址）、`focus_window`、`capture_window`（抓取原厂主窗口 24-bit BMP 截图）、`shutdown`
  - 同时提供带 `StartUpMode 'Automatic'` 的 `ProtelMcpBridge.ins` 与一键编译脚本 `src/protel_mcp/layer_c/native/build_x86.bat`

---

## 快速开始

### 1. 环境准备

```powershell
cd D:\各种MCP\ProtelMCP
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install --no-build-isolation --no-deps -e .
```

### 2. 运行测试与示例

```powershell
# 运行全量单元测试（含真实 .DDB 实测）
.\.venv\Scripts\python.exe -m pytest -v

# 运行 5V LED 指示灯示例（生成 .SCH / .NET / BOM.csv / .PCB / .bas）
.\.venv\Scripts\python.exe examples\led_power_demo.py
```

### 3. 在 MCP 客户端中注册（stdio）

在你的 MCP 客户端配置中加入（按实际安装路径调整 `PROTEL99SE_DIR`）：

```json
{
  "mcpServers": {
    "protel99se": {
      "command": "D:\\各种MCP\\ProtelMCP\\.venv\\Scripts\\python.exe",
      "args": ["-m", "protel_mcp.server"],
      "env": {
        "PROTEL99SE_DIR": "D:\\Protel"
      }
    }
  }
}
```

---

## 已实现的 MCP 工具一览

| 层级 | 工具名 | 说明 |
|---|---|---|
| 诊断 | `protel_health_check` | 检查 Protel 99 SE 安装、进程状态与 A/B/C 三层就绪度 |
| Layer A | `protel_inspect_ddb` | 无头扫描 `.DDB` 工程目录树与内部文档类型 |
| Layer A | `protel_extract_ddb` | 从 `.DDB` 提取 `.sch` / `.pcb` / `.lib` / `.pld` 等文档 |
| Layer A | `protel_search_commands` | 从 `System/*.ins` 检索官方 `Server:Process` 命令 |
| Layer A | `protel_parse_netlist` | 解析 `.NET` 网表并运行基础 ERC 校验 |
| Layer A | `protel_create_netlist` | 生成标准 `.NET` 网表、校验并可选导出 BOM CSV |
| Layer A | `protel_create_sch_ascii` | 生成 Protel 99 SE 原生 ASCII `.SCH` 原理图 |
| Layer A | `protel_parse_sch_ascii` | 解析 ASCII `.SCH` 原理图中的器件、引脚、导线与网络 |
| Layer A | `protel_create_pcb_ascii` | 生成 PCB 4.0 ASCII `.PCB` 文件并运行基础 DRC |
| Layer A | `protel_inspect_pcb` | 解析 ASCII 或 Binary PCB 4.0 文件并运行基础 DRC |
| 规格/整理 | `protel_list_profiles` | 列出内置与自定义设计规格配置档（直插 / SMD 0603 / SMD 0805） |
| 规格/整理 | `protel_save_profile` | 保存个人或团队自定义规格配置档 JSON |
| 规格/整理 | `protel_tidy_schematic` | 整理杂乱的 ASCII `.SCH`（栅格吸附、推挤消重叠、分列重排、文字对齐） |
| 规格/整理 | `protel_tidy_pcb` | 整理杂乱的 ASCII `.PCB`（拉回飞件、防碰撞推挤、规整丝印、DRC） |
| 规格/整理 | `protel_place_pcb_from_sch` | 根据原理图拓扑 + 网表亲和度 + 就近约束 + HPWL 最小线长优化自动预排列 PCB |
| 自动布线 | `protel_autoroute_pcb` | 纯 Python 双层 A* 避障自动布线（Prim MST + TOP 横向/BOTTOM 纵向 + 自动过孔 + DRC） |
| 预览自检 | `protel_render_preview` | 纯 Python 将 `.SCH` / `.PCB` 渲染为高清矢量 SVG 布局预览图 |
| Layer B | `protel_generate_macro` | 从预置或自定义步骤生成并校验 ClientBasic (`.bas`) 宏 |
| Layer B | `protel_validate_macro` | 对 `.bas` 宏文件执行静态语法校验 |
| Layer B | `protel_open_file` | 调用 `CLIENT99SE.exe` 打开指定 `.ddb/.sch/.pcb/.net/.bas` |
| Layer C | `protel_bridge_status` | 探测 32 位插件桥编译/部署状态并 Ping Named Pipe |
| Layer C | `protel_bridge_attach` | 将 32 位 `ProtelMcpBridge.dll` 附着到运行中的 `CLIENT99SE.exe`（可选自动启动） |
| Layer C | `protel_bridge_call` | 向进程内桥发送实时命令（`ping` / `get_state` / `list_exports` / `focus_window` / `capture_window` / `shutdown`） |

---

## 目录结构

```text
ProtelMCP/
├── src/protel_mcp/
│   ├── config.py             # Protel 99 SE 路径探测
│   ├── server.py             # MCP stdio 服务器（兼容 mcp 1.x / 2.x）
│   ├── layer_a/              # A 层：DDB / INS / NET / ASCII SCH / PCB / DRC
│   ├── layer_b/              # B 层：ClientBasic 宏生成校验 + 客户端启动器
│   └── layer_c/              # C 层：PE 探测 + Named Pipe 客户端 + native C++ 骨架
├── tests/                    # pytest 自动化测试套件
├── examples/                 # 端到端演示脚本
└── pyproject.toml
```

## 开源协议

[MIT](LICENSE)
