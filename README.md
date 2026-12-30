# Codex 简体中文 UI + Turn Guard（适配 Codex 0.180.0 / CCU i18n）

面向 **Windows 10/11 x64** 的一站式整合发行：**Codex 0.180.0 深度汉化 + `rainbow_color` 主题 + Turn Guard 模型回复轮数状态栏 + 按模型回复数自动压缩**。

本套装专为以下人群准备，**你不需要预先安装 CCU（codex-cli-ultra），也不需要安装过任何汉化**：

- 电脑上只有官方原版 Codex（例如 `npm install -g @openai/codex` 装的 `codex`），想用中文界面；
- 使用有「每个会话 100 次模型回复」上限的上游/中转 API，希望在撞上限前按模型回复次数自动完成后台预压缩与安全点压缩，并在状态栏实时看到 `任务轮数 N/100`、`距压 N` 提前预警；
- 希望 `TPS`、`缓存命中率`、`首字（TTFT）`、`均轮耗时` 与原生 `/statusline` 状态栏项**同排共存**，且配色主题、进度条样式与 CCU `rainbow_color` 一致。

> **先读这一句话，避免最常见的误解**
> 汉化能力编译在**定制 `codex.exe` 二进制**里（配合 `zh-CN` 语言包和界面显示层翻译规则），不是往官方原版目录里丢一个配置文件就能变成中文的。
> 因此本套装安装后会生成一个独立启动器 **`codex-zh`**。请用 `codex-zh`（或 `codex-zh.ps1`）启动中文定制版；原版 npm `codex` 命令仍然保持官方英文原版不变。

---

## 目录

- [1. 功能总览](#1-功能总览)
- [2. 发行包与资源下载](#2-发行包与资源下载)
- [3. 快速安装（只有官方原版 Codex 推荐流程）](#3-快速安装只有官方原版-codex-推荐流程)
- [4. 安装器做了什么 / 隔离模式 vs 共享模式](#4-安装器做了什么--隔离模式-vs-共享模式)
- [5. 启动与日常使用](#5-启动与日常使用)
- [6. 离线自检与验收清单](#6-离线自检与验收清单)
- [7. 按模型回复数自动压缩：80 预压缩 / 90 安全点压缩](#7-按模型回复数自动压缩80-预压缩--90-安全点压缩)
- [8. 翻译边界（什么会翻译，什么绝对不翻译）](#8-翻译边界什么会翻译什么绝对不翻译)
- [9. 卸载与回滚](#9-卸载与回滚)
- [10. 从源码自行构建](#10-从源码自行构建)
- [11. 文档索引与许可](#11-文档索引与许可)

---

## 1. 功能总览

| 模块 | 能力 | 是否需要 Python |
| --- | --- | --- |
| **中文界面** | 基于 Codex `0.180.0` 的 CCU i18n 接口 + 内置显示层翻译表（约 4,545 条精确映射 + 1,198 个带槽模板），覆盖斜杠命令说明、审批弹窗、MCP 状态标签、侧栏、设置页、`/model` 模型选择说明、底部提示、状态卡片等动态模板字符串 | 不需要 |
| **防乱码 / 防串译** | 槽位参数**原样回填不递归翻译**；原生 `ratatui` 输出挂接与界面渲染作用域抑制；D1/D2a/D2b/D3 规则拦截「英文前缀+中文尾巴」「整句英文只翻一个词」等半英半中串译；模型输出、工具输出、命令、路径、代码、日志、用户输入一律不翻 | 不需要 |
| **`rainbow_color` 主题** | Claude Code 风格配色、猫表情模型标签 `🐱 model[reasoning]`、`claude` 布局多段彩色进度条、分秒计时格式、` │ ` 分隔符 | 不需要 |
| **按回复数自动压缩** | `model_reply_compact_precompute_threshold = 80` 后台预生成摘要；`model_reply_compact_threshold = 90` 在安全点/回合结束自动应用或兜底压缩（不杀死正在运行的工具/任务），在上游 100 次模型回复上限前触发 | 不需要 |
| **Turn Guard 状态栏插件** | 原生 `/statusline` 项按 `rainbow_color` 主题与 Fluent 文案 **1:1 渲染**，后面追加 `TPS`、`缓存`、`首字`、`均轮`、`任务轮数 N/100`、`距压 N`，支持阈值预警和 Windows 本地气泡提醒 | **Python 3.11+**（纯标准库） |

**没有 Python 3.11+ 也能装**：安装器会自动降级为「中文 UI + 原生状态栏 + 80/90 自动压缩」，不启用 `status_line_provider` 并给出黄色提示；之后安装好 Python 3.12 再重跑一次 `install.ps1` 即可自动补上 Turn Guard（也可以用 `-NoTurnGuard` 明确关闭它）。

---

## 2. 发行包与资源下载

本套装托管在两个 GitHub 公开仓库，**只需要 GitHub Releases，不需要 clone 几百 MB 源码**：

1. **整合安装仓库（文档、安装脚本、语言包、主题、Turn Guard、整合发行包）**
   - 仓库：<https://github.com/moli-vvw/codex-turnguard-zh>
   - 发行页（Release `v0.180.0-zh.1`）：<https://github.com/moli-vvw/codex-turnguard-zh/releases/tag/v0.180.0-zh.1>
2. **定制 Codex 源码与原始云构建产物（fork 自上游，分支 `turnguard-0.180`）**
   - 仓库：<https://github.com/moli-vvw/codex/tree/turnguard-0.180>
   - 原始构建 Release `ccu-rust-v0.180.0-r1`：<https://github.com/moli-vvw/codex/releases/tag/ccu-rust-v0.180.0-r1>
   - 构建源码提交：`a733f2bddb4fe98a1b58095a46e652022ba4e5ee`（GitHub Actions 云端编译）
   - 内部显示版本号：`codex-cli 0.180.0-ccu.i18n.1`

### Release `v0.180.0-zh.1` 资产清单

| 资产文件名 | 内容 | 适合谁 |
| --- | --- | --- |
| `codex-turnguard-zh-full-bundle-v0.180.0-zh.1.zip` | **全量一键包**：解压后根目录直接含 `package/`（完整定制 Codex 运行时）、`install.ps1` / `install.cmd` / `uninstall.ps1` / `uninstall.cmd`、`resources/`（中文语言包 + `rainbow_color` 主题）、`turn-guard/`（插件 + 自包含测试）、`docs/`、`config.example.toml`、`NOTICE`、`LICENSES/`、`SHA256SUMS.txt` | **只想下载一个 zip、解压、双击安装的人（推荐）** |
| `codex-turnguard-zh-resources-v0.180.0-zh.1.zip` | **轻量资源包**：与全量包相同的脚本、语言包、主题、Turn Guard 和全部文档，但**不含 `package/` 二进制目录**（体积小） | 想在线一键拉取运行时，或已经有原始二进制 zip 的人 |
| `codex-ccu-i18n-0.180.0-r1-x86_64-pc-windows-msvc.zip`（及 `.sha256`） | 原始定制 Codex 程序包（zip 根下直接是 `bin/codex.exe` 等运行时文件）。与 fork Release 上同名文件字节完全一致，在此多放一份副本方便单页下齐 | 手动安装，或给 `install.ps1 -PackageZip` 指定本地 zip |
| `ccu-fork-manifest.json`（及 `.sha256`） | 原始构建来源清单（含 `forkCommit = a733f2bd...`、仓库与资产元数据） | 审计与溯源 |
| `*.zip.sha256`、`SHA256SUMS-release.txt` | 各 Release 资产的 SHA-256 校验值 | 下载完整性核验 |

固定下载直链：

- 全量包：
  `https://github.com/moli-vvw/codex-turnguard-zh/releases/download/v0.180.0-zh.1/codex-turnguard-zh-full-bundle-v0.180.0-zh.1.zip`
- 轻量资源包：
  `https://github.com/moli-vvw/codex-turnguard-zh/releases/download/v0.180.0-zh.1/codex-turnguard-zh-resources-v0.180.0-zh.1.zip`
- 原始二进制包（SHA-256 固定为 `d8a5b2f6aeaee4769de471c99b90d145935dc29655cb5ddc9d52979d08e82750`）：
  `https://github.com/moli-vvw/codex/releases/download/ccu-rust-v0.180.0-r1/codex-ccu-i18n-0.180.0-r1-x86_64-pc-windows-msvc.zip`

> **代理提示（中国大陆网络环境常见）**
> 如果你的电脑需要用本地代理访问 GitHub，请先确认系统代理已开启；在 PowerShell 里用 `curl.exe` 下载时建议先设置（端口换成你自己的代理端口）：
> ```powershell
> $env:HTTPS_PROXY = 'http://127.0.0.1:7897'
> $env:HTTP_PROXY  = $env:HTTPS_PROXY
> ```
> 安装器内的在线下载也遵循这些环境变量；下载完成后会自动清理临时 zip 和解压临时目录。C 盘空间紧张时给 `install.ps1` 加 `-TempDir 'D:\temp'`（或任意剩余空间充足的目录）。

---

## 3. 快速安装（只有官方原版 Codex 推荐流程）

### 前置条件检查

- **系统**：Windows 10 或 Windows 11，64 位（x64）。
- **PowerShell**：系统自带的 Windows PowerShell 5.1 即可，不需要 PowerShell 7。安装脚本全部是**纯 ASCII 无 BOM** 的 `.ps1`，避免中文系统在 GBK 默认编码下解析 `.ps1` 乱码；写出的 `config.toml`、`ui-language` 全部是 **UTF-8 无 BOM**。
- **Python（可选，用于 Turn Guard 增强状态栏）**：**Python 3.11 或更高版本**（因为内置 `tomllib`）。只用 Python 标准库，**不需要 `pip install` 任何第三方包**。可用 `py -3 --version` 或 `python --version` 检查。没有的话先装也可以，或者之后补装再重跑安装器。
- **安装/升级前先关闭正在用目标目录运行的 `codex-zh` 窗口**：安装器**绝不会 kill 你的 Codex 进程**。检测到目标 `InstallRoot\package` 有进程正在运行时会直接拒绝并提示你先关闭（你自己用官方原版开的其他 Codex 窗口完全不受影响）。

### 方式 A：离线全量包（最省心，双击即可）

1. 打开 [Release `v0.180.0-zh.1`](https://github.com/moli-vvw/codex-turnguard-zh/releases/tag/v0.180.0-zh.1)，下载：
   `codex-turnguard-zh-full-bundle-v0.180.0-zh.1.zip`。
2. 右键 zip →「全部解压缩」，解压到一个你方便的位置（例如 `D:\Tools\codex-zh-bundle`）。**注意要解压整个文件夹，不要只从 zip 里拖出单个脚本或 exe**。
3. 双击解压目录里的 **`install.cmd`**。
   - 它会调用系统自带 PowerShell（带 `-ExecutionPolicy Bypass`）执行同目录的 `install.ps1`。
   - 结束后窗口会停在 `pause`，方便你看清 `INSTALL_OK` 或错误原因。
4. 或者在 PowerShell 里手动运行（推荐，便于加参数）：
   ```powershell
   cd "D:\Tools\codex-zh-bundle"   # 改成你实际解压出来的目录
   powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -AddToPath
   ```
   加上 `-AddToPath` 会把启动器目录加入**用户 PATH**（只加 `codex-zh`，不会动原版 `codex`），**新开一个终端窗口**后就可以在任意目录直接输入 `codex-zh` 启动。

### 方式 B：在线一键安装（下载轻量资源包 + 在线拉运行时）

适合不想手动解压大文件、希望一条命令从下载到安装全自动完成的人。打开 PowerShell 复制执行下面整段：

```powershell
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

# 如果直连 GitHub 慢/失败，先取消下面两行的注释并改成你自己的代理端口：
# $env:HTTPS_PROXY = 'http://127.0.0.1:7897'
# $env:HTTP_PROXY  = $env:HTTPS_PROXY

$resUrl = 'https://github.com/moli-vvw/codex-turnguard-zh/releases/download/v0.180.0-zh.1/codex-turnguard-zh-resources-v0.180.0-zh.1.zip'
$binUrl = 'https://github.com/moli-vvw/codex/releases/download/ccu-rust-v0.180.0-r1/codex-ccu-i18n-0.180.0-r1-x86_64-pc-windows-msvc.zip'
$binSha = 'd8a5b2f6aeaee4769de471c99b90d145935dc29655cb5ddc9d52979d08e82750'

$work = Join-Path $env:LOCALAPPDATA 'CodexTurnGuardInstaller'
New-Item -ItemType Directory -Force -Path $work | Out-Null
$zip = Join-Path $work 'codex-turnguard-zh-resources.zip'

Invoke-WebRequest -Uri $resUrl -OutFile $zip -UseBasicParsing
Expand-Archive -LiteralPath $zip -DestinationPath $work -Force

powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $work 'install.ps1') `
  -PackageZipUrl $binUrl -ExpectedZipSha256 $binSha -AddToPath
```

也可以用 `git clone` 仓库代替下载资源 zip（仓库本身很小，不含大体积二进制）：

```powershell
git clone https://github.com/moli-vvw/codex-turnguard-zh.git "$env:LOCALAPPDATA\codex-turnguard-zh"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\codex-turnguard-zh\install.ps1" `
  -PackageZipUrl "https://github.com/moli-vvw/codex/releases/download/ccu-rust-v0.180.0-r1/codex-ccu-i18n-0.180.0-r1-x86_64-pc-windows-msvc.zip" `
  -ExpectedZipSha256 "d8a5b2f6aeaee4769de471c99b90d145935dc29655cb5ddc9d52979d08e82750" `
  -AddToPath
```

如果你**已经下载好了原始二进制 zip**（或 fork Release 里的 zip），直接传给 `-PackageZip` 即可离线完成安装，不用重新下载：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 `
  -PackageZip "D:\Downloads\codex-ccu-i18n-0.180.0-r1-x86_64-pc-windows-msvc.zip" `
  -ExpectedZipSha256 "d8a5b2f6aeaee4769de471c99b90d145935dc29655cb5ddc9d52979d08e82750" -AddToPath
```
（`-PackageZip` 支持 zip 根下直接是 `bin/codex.exe`，也支持 zip 里包了一层 `package/bin/codex.exe`。）

### 方式 C：手动安装（不运行任何脚本）

完整手工步骤（含每一步目录位置、编码要求、TOML 合并规则、校验命令）见：
**[docs/manual-install.md](docs/manual-install.md)**。配置文件参考模板见 **[config.example.toml](config.example.toml)**。

---

## 4. 安装器做了什么 / 隔离模式 vs 共享模式

### 4.1 默认（推荐）隔离模式

默认安装到两套互相独立的位置，**完全不碰官方原版 Codex 的二进制和默认配置目录 `%USERPROFILE%\.codex`**：

| 位置 | 默认路径 | 内容 |
| --- | --- | --- |
| 运行时与启动器 `InstallRoot` | `%LOCALAPPDATA%\CodexTurnGuard` | `package\`（`bin\codex.exe` 等完整程序包）、`bin\codex-zh.cmd`、`bin\codex-zh.ps1` |
| 数据目录 `CODEX_HOME` | `%USERPROFILE%\.codex-turnguard` | `config.toml`、`auth.json`（首次从 `~/.codex` 继承）、`sessions\`、`ccu\languages\zh-CN\`、`ccu\themes\rainbow_color\`、`turn-guard\`、`ui-language`、`ui-theme`、`ui-statusline-preset`、`turn_guard_metrics\` |

安装器会依次执行：

1. **运行中保护检查**：检查是否有 `codex.exe` / `codex-code-mode-host.exe` 正在从目标 `InstallRoot\package` 运行。有则拒绝安装，绝不结束任何进程。
2. **完整性校验**：校验二进制 zip 的 SHA-256（若指定 `-ExpectedZipSha256`）；若存在 `SHA256SUMS.txt`，对本地实际存在的被列文件逐个做 SHA-256 校验。
3. **程序包原子替换**：先复制到 `package.new-<PID>` 暂存目录，再移动到 `InstallRoot\package`（旧目录先改名 `package.prev-*`，移动成功后清理；失败自动还原）。
4. **语言包与主题**：把 `resources/languages/zh-CN` 复制到 `<CODEX_HOME>\ccu\languages\zh-CN`（默认查找路径，非 CCU 用户无需装 CCU），把 `rainbow_color/theme.json` 复制到 `<CODEX_HOME>\ccu\themes\rainbow_color`。
   写入 `<CODEX_HOME>` 下三个 UTF-8 **无 BOM** 文件：`ui-language` = `zh-CN`、`ui-theme` = `rainbow_color`、`ui-statusline-preset` = `rainbow_color`。
5. **Turn Guard 部署**（找到 Python 3.11+ 且未传 `-NoTurnGuard` 时）：
   - 把 `turn-guard/` 复制到 `<CODEX_HOME>\turn-guard\`，清理 `__pycache__`，并用该 Python 做语法解析检查。
   - 把该 Python 的**绝对路径**写入 `config.toml` 的 `[mcp_servers.turn-guard].command`（避免以后 PATH 变化导致找不到解释器），并把 `CODEX_HOME` 写入 `[mcp_servers.turn-guard.env]`，保证插件读的是同一份配置和会话日志。
6. **合并 `config.toml`（不整文件覆盖）**：
   - 若目标 `config.toml` 已存在，先备份为 `config.toml.bak-turnguard-<时间戳>`。
   - 若是全新隔离目录，自动从 `%USERPROFILE%\.codex`（原 Codex 默认目录，只读不改）继承：
     - `auth.json`（**仅当目标还没有 `auth.json` 时复制**；已有登录不被覆盖）；
     - 根级模型/供应商键：`model`、`model_provider`、`model_reasoning_effort`、`model_reasoning_summary`、`model_verbosity`、`model_context_window`、`model_auto_compact_token_limit`；
     - 所有 `[model_providers.*]` 段落原样文本。
   - **只增删本套装托管的键与段落，其余配置（个人供应商、审批策略、其他 MCP 服务器、Hooks 配置、模型名等）原样保留**：
     - 根级：写入 `model_reply_compact_precompute_threshold`、`model_reply_compact_threshold`（插入在首个 `[...]` 段落之前，确保属于根表）；
     - `[features]`：写入 `tui_extensions_statusline = true`、`async_compaction = true`（不动其他 feature 开关）；
     - `[tui]`：写入 `status_line_use_colors = true`；**如果你原来已经有 `tui.status_line` 数组（单行或多行），原样保留你的原生项选择**，否则写入默认 8 个原生项；启用 Turn Guard 时写入 `status_line_provider = { server = "turn-guard", tool = "statusline" }`；
     - 清理旧的 `[mcp_servers.turn-guard]` 与 `[mcp_servers.turn-guard.*]` 段落并重新追加干净的配置。
7. **生成启动器**：`<InstallRoot>\bin\codex-zh.cmd`（系统 ANSI 编码，兼容中文用户名路径）与 `codex-zh.ps1`（UTF-8 带 BOM），内部设置 `CODEX_HOME`、`CODEX_CCU_LANGUAGE_PACK_ROOT`、`CODEX_CCU_THEME_PACK_ROOT`、`CODEX_CCU_THEME=rainbow_color` 后调用定制 `codex.exe` 并透传所有参数和退出码。
8. **离线验收（绝不发起模型对话/模型请求）**：
   - `codex.exe --version`
   - `codex.exe --i18n-self-check`（断言 `active=true` 且 `locale` 以 `zh` 开头）
   - `codex.exe app-server --print-startup-config`（验证 TOML 语法、无重复表、字段类型正确；**原配置里的非标准扩展键只告警不拦截**，因此不会误杀你原有的自定义配置）
   - 自检子进程输出通过 `ProcessStartInfo` 显式按 UTF-8 解码读取（不受中文 Windows 默认 GBK 控制台代码页影响，不会出现中文吞引号导致 JSON 解析失败）。
   - 若 Python 可用，另用 `tomllib` 校验生成文件；并额外跑一次 `--strict-config` 作为非致命提示。
   - **若上述硬校验失败，自动把 `config.toml` 回滚到安装前备份（全新安装则删除新建配置），保证不留坏配置。**
9. **PATH（仅 `-AddToPath`）**：把 `<InstallRoot>\bin` 追加到**用户级 PATH**（已存在则不重复加）。从不修改系统级 PATH，也不覆盖 npm 的 `codex`。

### 4.2 安装参数速查

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `-CodexHome <路径>` | 隔离模式 `%USERPROFILE%\.codex-turnguard`；`-UseSharedCodexHome` 时 `%USERPROFILE%\.codex` | 指定配置/会话/语言包数据目录 |
| `-UseSharedCodexHome` | 关（switch） | 共享默认 `~/.codex`（影响见下方对比表） |
| `-InstallRoot <路径>` | `%LOCALAPPDATA%\CodexTurnGuard` | 程序包与 `codex-zh` 启动器安装目录 |
| `-AddToPath` | 关（switch） | 把 `<InstallRoot>\bin` 加入用户 PATH，方便直接敲 `codex-zh` |
| `-PackageZip <zip路径>` | 空 | 本地原始二进制 zip 路径（用于离线/在线资源包安装） |
| `-PackageZipUrl <URL>` | 空 | 在线二进制 zip 下载地址 |
| `-ExpectedZipSha256 <hex>` | 空（建议填） | 二进制 zip 的 SHA-256 期望值，不符则中止 |
| `-PackageSource <目录>` | 空 | 已解压好的运行时目录（需含 `bin\codex.exe`），优先级最高 |
| `-TempDir <路径>` | 系统临时目录 | 在线/zip 解压临时目录位置（C 盘空间小时建议指定到其他盘） |
| `-CompactAt <整数>` | `90` | 触发自动压缩的模型回复阈值（1..99，确保在上游 100 上限前生效） |
| `-PrecomputeAt <整数>` | `80` | 后台预生成压缩摘要的模型回复阈值（>=1 且 <= `CompactAt`） |
| `-PythonExe <路径>` | 自动探测 | 显式指定 Python 3.11+ 解释器路径（如 `C:\Python312\python.exe`） |
| `-NoTurnGuard` | 关（switch） | 不安装 Turn Guard MCP，只装中文 UI、原生状态栏和自动压缩 |
| `-BundleRoot <路径>` | 脚本所在目录 | 全量包/资源根目录（一般不用改） |
| `-SkipIntegrityCheck` | 关（switch） | 跳过 `SHA256SUMS.txt` 文件哈希校验 |

### 4.3 隔离模式 vs `-UseSharedCodexHome` 对比

| 对比项 | 默认隔离模式（推荐） | `-UseSharedCodexHome` 共享模式 |
| --- | --- | --- |
| 原版 `codex` 命令（npm） | **完全不变**，仍然是官方英文原版 | **完全不变**（共享模式也不替换 npm 二进制） |
| 原版 `%USERPROFILE%\.codex` | **完全不修改**（仅首次从那里复制一份 `auth.json` 和模型供应商字段到新目录） | 直接写入 `~/.codex\config.toml`（自动留 `config.toml.bak-turnguard-*` 备份）、`~/.codex\ccu\...`、`~/.codex\turn-guard\`、`~/.codex\ui-language` 等 |
| 会话记录 `sessions` | 独立存到 `.codex-turnguard\sessions`（可用 `codex-zh resume` 恢复其中的会话） | 与官方原版共用同一批会话文件 |
| 登录 `auth.json` | 自动从原版复制一份（仅目标缺失时），之后两边登录状态互不影响 | 直接共用 `~/.codex\auth.json` |
| 给官方原版 `codex` 读同一份 `config.toml` 时 | 不适用（配置目录隔离） | `status_line_provider`、`tui_extensions_statusline`、`async_compaction` 均为 0.180 官方字段；但 `model_reply_compact_*` 是 CCU/定制分支扩展字段：**官方原版非严格模式会忽略并给一条“未知配置字段”告警，不会产生按回复数自动压缩**；若官方原版带 `--strict-config` 启动则会拒绝这些未知字段。此外官方原版界面仍是英文，没有汉化二进制补丁 |

**结论**：只想安心试用、不想动现有 Codex 环境 → 用默认隔离模式。确定以后长期只用定制版、想共用 `~/.codex` 下所有历史会话和配置 → 再考虑 `-UseSharedCodexHome`。

---

## 5. 启动与日常使用

### 5.1 启动命令

安装完成后按安装器最后几行 `INSTALL_OK` 输出提示启动，例如默认路径下：

```powershell
# 方式 1：运行生成的 .cmd 启动器（CMD 和 PowerShell 都能用）
& "$env:LOCALAPPDATA\CodexTurnGuard\bin\codex-zh.cmd"

# 方式 2：PowerShell 启动器
& "$env:LOCALAPPDATA\CodexTurnGuard\bin\codex-zh.ps1"

# 方式 3：如果安装时加了 -AddToPath，重开终端后直接：
codex-zh
```

启动器把后续所有参数原样传给 `codex.exe`，所以原版 Codex 的用法全部通用：

```powershell
codex-zh                          # 启动交互式中文界面
codex-zh resume                   # 恢复历史会话（读取当前 CODEX_HOME\sessions）
codex-zh login                    # 登录（ChatGPT 或 API Key，按你的供应商配置）
codex-zh login --with-api-key     # 使用 API Key 登录
codex-zh --help                   # 查看帮助
codex-zh -C "D:\my-project"       # 在指定项目目录启动
```

**想直接敲 `codex` 就进中文定制版（可选，不动系统文件）**：
编辑你自己的 PowerShell 配置文件（`notepad $PROFILE`，不存在就新建），加一行函数，优先级高于 npm 的 `codex.cmd`（仅在 PowerShell 里生效）：

```powershell
function codex { & "$env:LOCALAPPDATA\CodexTurnGuard\bin\codex-zh.ps1" @args }
```

保存后 `. $PROFILE` 或重开 PowerShell 生效；删除这一行即可恢复 `codex` 指向官方原版。

### 5.2 会话内常用命令与状态栏

- `/model`：选择模型与推理强度；模型条目与标题说明已中文化（品牌/模型名如 `Ultra`、`Max` 等保留原文不翻）。
- `/statusline`：勾选/取消原生状态栏项，设置颜色风格。启用 Turn Guard 时，TUI 把你选的原生项通过 MCP 快照里的 `statusline_items` 传给 Turn Guard，Turn Guard **按原生顺序渲染这些原生项**，再在末尾追加自己的指标。
  - 例如勾选默认 8 个原生项时，状态栏形如：
    `🐱 模型名[推理档] │ 233K/828K │ [██████████] 27% │ ⏱ 12m 03s ⚡1m 20s │ 5M in │ 120K out │ <线程ID> │ Working │ TPS 24 │ 缓存 97% │ 首字 1.25s │ 均轮 4.2s │ 任务轮数 42/100 │ 距压 48`
    （`rainbow_color` 主题的进度条 `filled` 和 `empty` 字符都是 `█`，靠 `progress` 与 `progressEmpty` 两种颜色区分已用和剩余段；直接复制文本时 10 格都是 `█` 属于正常现象。）
- `/language`：查看或切换显示语言（可切回 English）。注意：如果切回英文后想再切中文，确认语言包在 `<CODEX_HOME>\ccu\languages\zh-CN` 下，且 `ui-language` 内容干净无 BOM。
- `/compact`：随时手动触发一次压缩（不必等到阈值）。
- `/mcp`：查看 `turn-guard` MCP 连接状态。若显示启动失败，见 [docs/troubleshooting.md](docs/troubleshooting.md)。

状态栏指标含义、颜色规则、37 个原生项支持明细、全部环境变量开关，详见 **[docs/statusline-reference.md](docs/statusline-reference.md)**。常用开关速记（都写在 `[mcp_servers.turn-guard.env]` 下，值都是字符串）：

- 关闭某项默认指标：`TURN_GUARD_TPS = "0"`、`TURN_GUARD_CACHE_HIT = "0"`、`TURN_GUARD_TTFT = "0"`、`TURN_GUARD_AVG_RTT = "0"`、`TURN_GUARD_COMPACT_LEFT = "0"`。
- 开启 4 个默认关闭的推荐指标（设 `"1"`，显示在 `距压` 之后）：`TURN_GUARD_COMPACT_BUDGET_EST`（`可跑 ~N 轮`）、`TURN_GUARD_AVG_TTFT`（`首字均`）、`TURN_GUARD_COMPACT_COUNT`（`已压 N`，验证压缩触发很有用）、`TURN_GUARD_ERR_COUNT`（`报错 N`）。
- 关掉 Windows 托盘气泡通知、只保留底部数字预警：`TURN_GUARD_NOTIFY = "0"`。

---

## 6. 离线自检与验收清单

以下检查**只读本地文件和本地配置，不会发起模型对话，也不会请求你的模型上游 API**：

```powershell
$homeDir = "$env:USERPROFILE\.codex-turnguard"   # 若你自定义了 -CodexHome 请对应修改
$exe = "$env:LOCALAPPDATA\CodexTurnGuard\package\bin\codex.exe"
$env:CODEX_HOME = $homeDir

& $exe --version
# 期望输出：codex-cli 0.180.0-ccu.i18n.1

$env:CODEX_CCU_LANGUAGE_PACK_ROOT = "$homeDir\ccu\languages"
& $exe --i18n-self-check | ConvertFrom-Json | Select-Object active, locale
# 期望：active = True, locale = zh-CN
```

人工进入界面后逐项确认：

- [ ] 欢迎卡片、底部快捷键提示、`/status` 状态卡片、`/model` 标题和模型描述为中文，界面配色为粉紫/薄荷绿系 `rainbow_color` 风格。
- [ ] 状态栏包含你 `/statusline` 里勾的原生项，以及 `TPS`、`缓存`、`首字`、`均轮`、`任务轮数 N/100`、`距压 N`（装了 Python 的情况下）。
- [ ] 运行 `/mcp`，`turn-guard` 处于已连接状态（工具名为 `statusline`）。
- [ ] 执行一个简单命令或问一句简短问题，确认模型本身回答、工具输出、文件路径、代码内容保持原文没有被翻成中文。
- [ ] 运行 Turn Guard 自带的离线单元测试（验证本地安装副本工作正常）：

```powershell
python -B "$env:USERPROFILE\.codex-turnguard\turn-guard\tests\test_turn_guard.py"
# 期望：Ran 8 tests ... OK（测试用临时合成数据，不读你的真实会话）
```

---

## 7. 按模型回复数自动压缩：80 预压缩 / 90 安全点压缩

### 7.1 为什么默认是 80 / 90

你的上游对「每个会话 100 次模型回复」设有硬上限（一旦达到就报 `session_turn_limit_exceeded` 之类错误，压缩自己也得消耗一次模型请求）。本套装的模型回复数自动压缩机制来自 **CCU / 定制分支**（`model_reply_compact_*` 字段并非官方 `rust-v0.180.0` 原生字段），按**当前窗口累计模型回复数**而不是只看上下文 Token 百分比来驱动：

- **80 次（`model_reply_compact_precompute_threshold = 80`）——后台预压缩（Precompute）**：
  当内部回复窗口计数达到 80，提前在后台生成压缩摘要（`async_compaction`），不阻塞前台正在执行的任务。
- **90 次（`model_reply_compact_threshold = 90`）——内部安全点压缩 / 回合结束兜底**：
  - 在工具调用后的模型采样间隙（有 follow-up 时）到达安全点：若预压缩候选已就绪或回复计数达到阈值（`reply_compact_due`），触发窗口滚动/压缩；
  - 在回合即将结束且没有排队输入时（`reply_post_due`）：若尚未完成压缩，**强制前台兜底压缩**（`CompactionFallback::Foreground`），把计数清零、保留摘要后继续。
  - 整个过程在正常模型响应完成/工具间隙的安全检查点执行，**不会强行 kill 正在运行的 shell 工具进程或子进程**。

留出 `90 → 100` 这 10 次余量的意义：给「压缩请求本身 + 压缩后接续对话」留出安全缓冲，避免还没压完就先撞上游 100 次硬墙。

### 7.2 生效前提与常见误区

1. `[features]` 里必须 `async_compaction = true`（后台预压缩开关）。`install.ps1` 默认会写 `true`。
2. **后台预压缩（80 次提前生成摘要）的额外条件**（来自内核 `async_compaction` 模块）：
   - 供应商能力 `remote_compaction` 为 `V2`（内置 OpenAI 默认支持；自定义 Responses 供应商若确实支持 Codex 远程压缩 V2 协议，可在 `[model_providers.<id>.capabilities]` 设 `remote_compaction = "v2"`）；
   - 能解析出模型上下文窗口（如果模型目录里没有该模型窗口大小，可在 `config.toml` 根级显式设置 `model_context_window`）；
   - 未开启 `features.token_budget`。
3. **即使后台预压缩条件不满足，也不等于不压缩**：达到 `model_reply_compact_threshold`（90）后，回合结束兜底（以及有 follow-up 间隙的安全检查）仍会执行前台自动压缩，只要 `allows_auto_compaction()` 且未开启 `token_budget`。
4. **不要开启 `token_budget` feature**：`features.token_budget` 会把“总结压缩”替换成“按 Token 预算直接重置窗口（不做摘要）”。如果你希望模型保留前文摘要，保持 `token_budget` 关闭。
5. **计数口径区别（重要）**：
   - 内核用于触发压缩的回复窗口计数器：每次采样响应加 1，压缩时清零。
   - 状态栏 `任务轮数 N/100`：Turn Guard 从本地 rollout JSONL 增量读取的 **`v1_blocks`（上下文模型块连续段）** 计数，与上游 100 次回复上限在实测中逐点对齐。两者在绝大多数连续工具调用场景下同步增长，个别重试/多响应采样时可能有少量差异；以 `任务轮数` 做预警和观察即可，压缩由内核双保险触发。
   - 界面上的 `距压 N` 默认与内核阈值一致：Turn Guard 自动从 `<CODEX_HOME>/config.toml` 读取 `model_reply_compact_threshold`（除非你显式设置了 `TURN_GUARD_COMPACT_AT` 环境变量覆盖它）。因此改阈值时改 `config.toml` 里的 `model_reply_compact_threshold` 即可，界面与内核自动保持一致。
6. **长目标/自动续跑（Goal 模式）**：`goal` 触发的连续 turn 属于主线程，Turn Guard 不会因 `turn_id` 不同于首个 turn 就漏计它们；同时只过滤跨线程（`payload.thread_id != 当前线程`）的子智能体事件，子智能体的任务结束和报错不会污染主线程的 `首字`、`均轮`、`报错` 指标。

---

## 8. 翻译边界（什么会翻译，什么绝对不翻译）

这是本项目区别于「粗暴全局字符串替换汉化」的核心原则。

### 会翻译（纯 UI 界面文案）

- 斜杠命令弹窗名称说明、快捷键提示标签（按键名 `Ctrl`/`Esc`/`Tab`/`Enter` 本身保留英文）、审批弹窗动作（运行命令、修改文件、授予权限等）、MCP 状态标签（如 `失败`/`已禁用`）、侧栏导航、主题与状态栏设置菜单（`使用主题颜色`、`选择要显示在状态栏中的项目。` 等）、欢迎页和引导页、`/status` 卡片标签、底部状态行/页脚提示、内置模型选择器中的说明文案（`/model` 列表描述）。以及明确标记为 UI 的拼接片段（审批语句的动词/连接词、动态参数标签等）。

### 绝对不翻译（保持原文，防止串译和破坏可执行性）

- **模型生成内容**：助手的最终回复、推理/思考正文与推理摘要标题、助手消息气泡正文；
- **工具与模型侧内容**：发给模型的工具描述/工具 schema/系统提示词/开发者提示词、工具执行结果文本、MCP 工具返回内容；
- **用户输入**：输入框草稿、历史/排队消息预览（pending input preview）、用户 prompt 原文、会话标题和重命名标签、子智能体名称；
- **命令、路径与参数**：shell 命令原文及参数、可执行文件路径（如 `mcp-server-git.exe`）、文件路径与文件名、diff 内容、终端原始滚屏内容；
- **内部协议与字面量**：内部匹配前缀（`starts_with`/`strip_suffix` 匹配串）、日志与 tracing 输出、内部 ID、TOML 键名、JSON-RPC 方法名、斜杠命令 token 本身（输入 `/compact` 不会变成 `/压缩`）、权限策略字面量（`on-request` 等）、布尔/空值字面量（`True`/`False`/`None`/`true`/`false`/`null`）、`Bearer ` 认证头前缀、CLI 参数 token（`--model` 等）、`cf-ray` 标签、品牌与套餐名（`Ultra`、`Max`、`Standard`、`Daybreak` 等）。

实现上通过「显示边界显式翻译 `tr_ui`/`tr_line` + 非 UI 渲染作用域钩子抑制 + 槽位不递归翻译 + 严格模板匹配守卫」共同保证。详细架构说明见 **[docs/architecture-and-config.md](docs/architecture-and-config.md)**。

---

## 9. 卸载与回滚

### 9.1 一键/脚本卸载

**只卸载默认隔离安装**（最简单）：在解压目录里双击 `uninstall.cmd`（会有 Y/N 确认），或在 PowerShell 运行：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\uninstall.ps1
```

卸载脚本默认行为：

- 清理目标 `<CODEX_HOME>\config.toml` 中 Turn Guard 托管的内容：`[mcp_servers.turn-guard]` 及其子表、指向 `turn-guard` 的 `tui.status_line_provider`（若你配的是别的 provider 则保留）、`tui_extensions_statusline`（在没有其他 provider 时）、`model_reply_compact_precompute_threshold`、`model_reply_compact_threshold`、`async_compaction`。改之前自动备份 `config.toml.bak-uninstall-<时间戳>` 并用 `tomllib` 校验（若有 Python 3.11+）。
- 删除 `<CODEX_HOME>\turn-guard\`（仅当目录里有本插件标志文件 `plugins\turn-guard\mcp\statusline_server.py` 时）。
- 删除值为安装器写入值的 `ui-language` / `ui-theme` / `ui-statusline-preset` 以及 `ccu\languages\zh-CN`、`ccu\themes\rainbow_color`。
- 检查目标运行目录无 Codex 进程运行后，删除 `<InstallRoot>\package` 与 `<InstallRoot>\bin`（若 `<InstallRoot>` 已清空则一并删除空目录）。
- **永不删除**：`auth.json`、`sessions\`、历史记录、Hooks 配置、其他 MCP 服务器配置、非托管配置项，也不碰官方 npm `codex` 命令（加 `-RemoveUserPathEntry` 可同时把 `<InstallRoot>\bin` 从用户 PATH 移除）。

### 9.2 卸载脚本参数

| 参数 | 说明 |
| --- | --- |
| `-CodexHome <路径>` / `-UseSharedCodexHome` | 指定要清理的配置目录；清理共享 `~/.codex` 时必须加 `-UseSharedCodexHome` 或显式传 `-CodexHome` |
| `-InstallRoot <路径>` | 指定运行时安装目录（默认 `%LOCALAPPDATA%\CodexTurnGuard`） |
| `-RestoreConfigBackup <备份文件路径>` | 不用规则清理，直接把 `config.toml` 恢复成安装前某个备份文件原样（最彻底的还原） |
| `-KeepRuntime` | 保留 `InstallRoot` 下的二进制和启动器（只清理配置） |
| `-KeepTurnGuardDir` | 保留 `<CODEX_HOME>\turn-guard` 目录 |
| `-KeepUiFiles` | 保留 `ui-language` / `ui-theme` 等和 `ccu` 语言包/主题文件 |
| `-KeepCompaction` | 保留 `model_reply_compact_*` 与 `async_compaction` 配置 |
| `-RemoveUserPathEntry` | 顺便把 `<InstallRoot>\bin` 从用户 PATH 中移除 |

### 9.3 完全恢复到安装前一模一样

每次 `install.ps1` 修改已存在的 `config.toml` 前都会备份为 `config.toml.bak-turnguard-<时间戳>`。想完全复原：

```powershell
# 找到最早的安装前备份
Get-ChildItem "$env:USERPROFILE\.codex-turnguard\config.toml.bak-turnguard-*" | Sort-Object Name
# 方式 1：直接复制回去（关闭正在运行的 codex-zh 后执行）
Copy-Item "备份文件完整路径" "$env:USERPROFILE\.codex-turnguard\config.toml" -Force
# 方式 2：调用卸载器恢复备份并删除运行时
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\uninstall.ps1 -RestoreConfigBackup "备份文件完整路径" -RemoveUserPathEntry
```

---

## 10. 从源码自行构建

### 方式一：直接用 GitHub Actions 云端构建（推荐，无需本地编译环境）

源码仓库：`https://github.com/moli-vvw/codex`，分支：`turnguard-0.180`。

1. 把仓库 fork 到你自己的 GitHub 账号（或者你有 `moli-vvw/codex` 写权限时直接推分支）。
2. 工作流文件：`.github/workflows/turnguard-release.yml`，触发方式为**手动触发（`workflow_dispatch`）**：
   - 在 GitHub 网页打开 `Actions` → 选择对应工作流 → `Run workflow`（注意分支选 `turnguard-0.180`）；
   - 或用 GitHub CLI：
     ```bash
     gh workflow run turnguard-release.yml -R <你的用户名>/codex --ref turnguard-0.180
     ```
3. 云端在 Windows runner 上安装 Rust MSVC 工具链、准备依赖并构建 release 包（关闭 ThinLTO、`codegen-units=16` 以平衡编译时间与产物性能），构建过程中运行 `cargo check` 和产物 `--version`、`--i18n-self-check` 离线自检，最后打包：
   - `codex-ccu-i18n-0.180.0-r1-x86_64-pc-windows-msvc.zip`
   - `ccu-fork-manifest.json`（记录 `forkCommit`）及各自 `.sha256`
   - 并发布到 `ccu-rust-v0.180.0-r1` Release。
4. **重要注意**：该工作流发布步骤会**删除并重新创建** `ccu-rust-v0.180.0-r1` 这个 tag（即覆盖 fork 上同名 Release 的旧资产）。如果你多次自行构建不同版本，建议在 GitHub 上再给自己的版本另存一份 zip 副本（本套装 `codex-turnguard-zh` Release 里就固定保留了一份 `a733f2bd` 构建副本）。
5. 如果 fork 后 Actions 页面顶部显示「工作流已禁用 / 需要启用」，点击启用按钮后再手动运行即可。

### 方式二：本地 Windows MSVC 构建（大致流程）

需要 Visual Studio 2022 Build Tools（勾选「使用 C++ 的桌面开发」）、Rust stable（`x86_64-pc-windows-msvc` 目标）以及仓库构建所需工具链。

```powershell
git clone https://github.com/moli-vvw/codex.git -b turnguard-0.180
cd codex\codex-rs
cargo build --release --bin codex
# 产物在 codex-rs\target\release\codex.exe
```

本地裸跑 `cargo build` 得到的 `codex.exe` 还需要按官方程序包布局放到 `package\bin\` 下，连同 `codex-code-mode-host.exe`、`codex-exec-server.exe`、`codex-package.json`、`codex-path`、`codex-resources` 一起部署（这些附属产物由工作流构建脚本生成），最稳妥的方式仍是参考工作流脚本打包，或直接用上面方式 A/B 的发行包。

---

## 11. 文档索引与许可

- **手动安装（不跑脚本全流程）**：[docs/manual-install.md](docs/manual-install.md)
- **原理与配置详解（i18n 架构、防串译规则、压缩机制、目录与配置加载优先级）**：[docs/architecture-and-config.md](docs/architecture-and-config.md)
- **状态栏指标、37 个原生项兼容性、全部环境变量**：[docs/statusline-reference.md](docs/statusline-reference.md)
- **常见问题与排障（含钩子失败、BOM、Python/MCP、压缩不触发、代理下载）**：[docs/troubleshooting.md](docs/troubleshooting.md)
- **示例配置**：[config.example.toml](config.example.toml)
- **Turn Guard 插件详细说明**：[turn-guard/README.md](turn-guard/README.md)
- **组件来源与许可证归属**：[NOTICE](NOTICE)（`LICENSES/` 下附 MIT 与 Apache-2.0 文本）

许可证摘要：Turn Guard 插件和安装脚本采用 MIT License；Codex 及其定制分支代码采用 Apache-2.0（上游 OpenAI Codex，定制 fork `moli-vvw/codex`）；随附 `zh-CN` 语言包来自 CCU（其 `manifest.json` 标注 `GPL-3.0-only`，保持原始字节与许可元数据不变），`rainbow_color` 主题为 CCU 主题配置数据。请按各组件对应许可证使用与再分发。
