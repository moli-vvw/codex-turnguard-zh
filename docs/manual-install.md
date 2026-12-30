# 手动安装详细步骤（不运行 install.ps1，纯人工部署）

如果你不信任运行脚本，或者想把这套环境嵌入自己的工具（如你自己的桌面助手、自定义启动器或便携目录），可以按照本文一步步手动复制文件和写配置。

以默认**隔离路径**为例（你也可以换成任何你喜欢的目录）：

- 运行时安装目录 `InstallRoot`：`%LOCALAPPDATA%\CodexTurnGuard`（展开后类似 `C:\Users\<你的用户名>\AppData\Local\CodexTurnGuard`）
- 数据目录 `CODEX_HOME`：`%USERPROFILE%\.codex-turnguard`（展开后类似 `C:\Users\<你的用户名>\.codex-turnguard`）

---

## 0. 准备资源文件

先从 [Release `v0.180.0-zh.1`](https://github.com/moli-vvw/codex-turnguard-zh/releases/tag/v0.180.0-zh.1) 下载：

1. 原始定制程序包（任选一个地址，内容字节相同）：
   - `codex-turnguard-zh` Release 里的 `codex-ccu-i18n-0.180.0-r1-x86_64-pc-windows-msvc.zip`
   - 或 fork 原始 Release `ccu-rust-v0.180.0-r1` 里的同名 zip
   - SHA-256 应为：`d8a5b2f6aeaee4769de471c99b90d145935dc29655cb5ddc9d52979d08e82750`
2. 轻量资源包 `codex-turnguard-zh-resources-v0.180.0-zh.1.zip`（含 `resources/` 语言包与主题、`turn-guard/` 插件源码、`config.example.toml`、文档）。
   - 如果你下载的是全量包 `codex-turnguard-zh-full-bundle-v0.180.0-zh.1.zip`，它里面已经包含了第 2 项的全部内容和解压好的 `package/`，跳过第 1 步 zip 解压也可以直接用全量包里的 `package/` 目录。

校验二进制 zip 哈希（PowerShell）：

```powershell
(Get-FileHash -Algorithm SHA256 "D:\Downloads\codex-ccu-i18n-0.180.0-r1-x86_64-pc-windows-msvc.zip").Hash.ToLowerInvariant()
# 应输出：d8a5b2f6aeaee4769de471c99b90d145935dc29655cb5ddc9d52979d08e82750
```

---

## 1. 复制运行时程序包

把二进制 zip 解压后的内容整体复制到 `<InstallRoot>\package`，确保以下路径存在：

```text
%LOCALAPPDATA%\CodexTurnGuard\package\
  bin\
    codex.exe                  （主程序，约 465 MB，含汉化与压缩配置支持）
    codex-code-mode-host.exe
    codex-exec-server.exe
  codex-package.json
  codex-path\
  codex-resources\
```

> 目录结构说明：zip 根目录下直接是 `bin\` 和 `codex-package.json`（没有外层 `package` 文件夹）。所以是把 zip 的内容放进 `package\`，最终得到 `package\bin\codex.exe`，而不是 `package\package\bin\codex.exe`。另外 `bin\codex.exe` 旁边的 `codex-code-mode-host.exe` 等附属程序要一起保留，不要只复制单个 `codex.exe` 到别处运行。

---

## 2. 部署中文语言包与 `rainbow_color` 主题

从资源包中复制：

| 源文件（在轻量资源包/全量包内） | 目标位置（`CODEX_HOME` 下） |
| --- | --- |
| `resources\languages\zh-CN\manifest.json` | `%USERPROFILE%\.codex-turnguard\ccu\languages\zh-CN\manifest.json` |
| `resources\languages\zh-CN\messages.ftl` | `%USERPROFILE%\.codex-turnguard\ccu\languages\zh-CN\messages.ftl` |
| `resources\themes\rainbow_color\theme.json` | `%USERPROFILE%\.codex-turnguard\ccu\themes\rainbow_color\theme.json` |

这三个文件放进 `<CODEX_HOME>\ccu\...` 后属于**默认查找根目录**，不需要再设置任何系统环境变量即可被找到（第 5 节启动器里仍会显式设置环境变量双保险）。

### 写语言与主题偏好文件（必须 UTF-8 无 BOM）

在 `%USERPROFILE%\.codex-turnguard\` 下创建三个文本文件：

- `ui-language`：内容为 `zh-CN`（末尾换行可有可无）
- `ui-theme`：内容为 `rainbow_color`
- `ui-statusline-preset`：内容为 `rainbow_color`

**关键坑：不能带 UTF-8 BOM（`EF BB BF`）**。因为 Rust 端读取后只做 `.trim()`，而 `.trim()` 不会去掉 Unicode BOM `U+FEFF`，会导致读出来的语言 ID 变成 `"\u{feff}zh-CN"`，语言包匹配不上从而回退英文！

用 PowerShell 以无 BOM UTF-8 写入的稳妥方法（不要直接用 `Out-File -Encoding utf8`，Windows PowerShell 5.1 的 `utf8` 会写 BOM）：

```powershell
$ch = "$env:USERPROFILE\.codex-turnguard"
New-Item -ItemType Directory -Force -Path $ch | Out-Null
$enc = New-Object System.Text.UTF8Encoding($false)  # $false = 不写 BOM
[System.IO.File]::WriteAllText((Join-Path $ch 'ui-language'), "zh-CN`n", $enc)
[System.IO.File]::WriteAllText((Join-Path $ch 'ui-theme'), "rainbow_color`n", $enc)
[System.IO.File]::WriteAllText((Join-Path $ch 'ui-statusline-preset'), "rainbow_color`n", $enc)

# 验证前三个字节不是 EF BB BF：
$bytes = [System.IO.File]::ReadAllBytes((Join-Path $ch 'ui-language'))
Write-Host ("First bytes: " + ($bytes[0..2] -join ','))   # 期望：122,104,45 （即 z h -）
```

---

## 3. 登录凭据与模型供应商继承（按需）

隔离 `CODEX_HOME` 不会自动使用 `%USERPROFILE%\.codex` 里的登录和会话：

- **想用原来的登录状态**：把 `%USERPROFILE%\.codex\auth.json` 复制一份到 `%USERPROFILE%\.codex-turnguard\auth.json`（只在目标还没有时复制，别覆盖已登录的新文件）。
- **想自己重新登录**：跳过复制，装好后运行 `codex-zh login`。
- **自定义 API 供应商**：把 `%USERPROFILE%\.codex\config.toml` 里根级的 `model`、`model_provider`、`model_reasoning_effort`、`model_context_window` 等标量以及完整的 `[model_providers.<你的供应商>]` 段落复制进新 `config.toml` 对应位置（见下一步）。
- **API Key 环境变量**：如果供应商配了 `env_key = "某某_API_KEY"`，确保启动 `codex-zh` 的终端环境里有这个环境变量。

---

## 4. 编辑 `config.toml`（合并，不要整文件盲盖）

路径：`%USERPROFILE%\.codex-turnguard\config.toml`（同样保存为 **UTF-8 无 BOM**）。

如果你原来有配置，请保留原有未提及的部分，只把下面托管项合并进去。完整注释示例也可参考仓库里的 `config.example.toml`。

```toml
# 注意！这两行必须在文件顶部“根表”区域，也就是任何 [xxx] 段落标题之前！
# 如果你把它们放到 [tui] 或 [features] 段落下面，它们会变成 tui.model_reply_compact_threshold，不会生效！
model_reply_compact_precompute_threshold = 80
model_reply_compact_threshold = 90

# 如果你有自己的模型/供应商设置，照旧写在根表区域：
# model = "你的模型名"
# model_provider = "你的供应商id"
# model_context_window = 272000

[features]
tui_extensions_statusline = true
async_compaction = true
# 不要开 token_budget = true（它会关闭摘要压缩，改为按 token 预算直接换窗口）

[tui]
# 已有自己的 status_line 列表可原样保留；没有就用下面这 8 个默认原生项
status_line = ["model-with-reasoning", "context-tokens", "context-progress", "session-timing", "total-input-tokens", "total-output-tokens", "thread-id", "run-state"]
status_line_use_colors = true
# 不配 Turn Guard（无 Python）时删掉下面这一行，只保留上面的原生 status_line
status_line_provider = { server = "turn-guard", tool = "statusline" }

# 下面 4 段只有在你安装了 Python 3.11+ 并部署 Turn Guard 时才写：
[mcp_servers.turn-guard]
command = "C:/Users/你的用户名/AppData/Local/Programs/Python/Python312/python.exe"
args = ["-u", "-X", "utf8", "C:/Users/你的用户名/.codex-turnguard/turn-guard/plugins/turn-guard/mcp/statusline_server.py"]
cwd = "C:/Users/你的用户名/.codex-turnguard/turn-guard/plugins"
startup_timeout_sec = 30

[mcp_servers.turn-guard.env]
CODEX_HOME = "C:/Users/你的用户名/.codex-turnguard"
TURN_GUARD_LIMIT = "100"
TURN_GUARD_WARN_AT = "85"
TURN_GUARD_CRITICAL_AT = "95"
TURN_GUARD_NOTIFY = "1"
```

注意事项：

1. **TOML 路径写法**：在双引号基本字符串 `"..."` 里，建议把 Windows 路径的反斜杠 `\` 全部改成正斜杠 `/`（例如 `"C:/Users/.../python.exe"`），这样不会有 `\U`、`\t` 之类的转义歧义。
2. **`command` 指向解释器本身**：写 Python 解释器 `python.exe` 的绝对路径，不要把命令写成 `python` 依赖 PATH（有些环境 PATH 里没有或指向 WindowsApps 假 `python.exe` 占位符）。
3. **Turn Guard 脚本位置**：`statusline_server.py` 在资源包的 `turn-guard\plugins\turn-guard\mcp\statusline_server.py`。手动部署时把整个 `turn-guard` 目录复制到 `<CODEX_HOME>\turn-guard\`（这样上面 `args` 和 `cwd` 路径才能对上），`args` 里的脚本路径与 `cwd` 必须指向真实存在的文件/目录。
4. **`[mcp_servers.turn-guard.env]` 里的 `CODEX_HOME`**：必须等于你启动 `codex.exe` 时用的 `CODEX_HOME`。否则 TUI 在 A 目录开会话，Turn Guard 去 B 目录找 rollout，状态栏就会一直显示 0 轮或找不到线程。
5. **`status_line_provider` 放置层级限制**：Codex 规定 `status_line_provider` 只从**用户级**（`<CODEX_HOME>\config.toml`）、命令行参数（`-c`）、系统/企业托管策略等可信层读取，**项目级 `<项目目录>\.codex\config.toml` 里写的 `status_line_provider` 会被忽略**。所以一定要写在 `CODEX_HOME` 的 `config.toml` 里。

---

## 5. 部署 Turn Guard 插件文件（如启用）

把整个资源包里的 `turn-guard` 目录复制为：

```text
%USERPROFILE%\.codex-turnguard\turn-guard\
  .agents\plugins\marketplace.json
  plugins\
    turn-guard\
      .codex-plugin\plugin.json
      .mcp.json
      mcp\statusline_server.py
  tests\test_turn_guard.py
  README.md
  LICENSE
```

（说明：`[mcp_servers.turn-guard]` 在 `config.toml` 中优先级高于插件清单里的 `.mcp.json`，`config.toml` 里已经写了绝对路径解释器和脚本路径，所以 `.mcp.json` 中的相对 `"python"` 不会被用到。）

运行自包含测试确认部署无误：

```powershell
python -B "$env:USERPROFILE\.codex-turnguard\turn-guard\tests\test_turn_guard.py"
# 期望：Ran 8 tests ... OK
```

---

## 6. 制作启动器（手动方式）

推荐建立一个固定的启动脚本，每次启动前设好 `CODEX_HOME` 等环境变量，这样**不污染系统全局环境变量**（你在别的终端敲原版 `codex` 仍然用原版配置）。

### CMD 批处理：`%LOCALAPPDATA%\CodexTurnGuard\bin\codex-zh.cmd`

```bat
@echo off
setlocal
set "CODEX_HOME=%USERPROFILE%\.codex-turnguard"
set "CODEX_CCU_LANGUAGE_PACK_ROOT=%USERPROFILE%\.codex-turnguard\ccu\languages"
set "CODEX_CCU_THEME_PACK_ROOT=%USERPROFILE%\.codex-turnguard\ccu\themes"
set "CODEX_CCU_THEME=rainbow_color"
"%LOCALAPPDATA%\CodexTurnGuard\package\bin\codex.exe" %*
exit /b %ERRORLEVEL%
```

> 注意：如果这个 `.cmd` 所在路径或 `CODEX_HOME` 含中文字符，建议保存为系统 ANSI（GBK）编码，cmd.exe 读取批处理按系统 ANSI 解码。

### PowerShell 脚本：`%LOCALAPPDATA%\CodexTurnGuard\bin\codex-zh.ps1`

```powershell
$env:CODEX_HOME = "$env:USERPROFILE\.codex-turnguard"
$env:CODEX_CCU_LANGUAGE_PACK_ROOT = "$env:USERPROFILE\.codex-turnguard\ccu\languages"
$env:CODEX_CCU_THEME_PACK_ROOT = "$env:USERPROFILE\.codex-turnguard\ccu\themes"
$env:CODEX_CCU_THEME = 'rainbow_color'
& "$env:LOCALAPPDATA\CodexTurnGuard\package\bin\codex.exe" @args
exit $LASTEXITCODE
```

> 如果 `.ps1` 文件里有非 ASCII 字符（比如你把用户名中文路径直接写死在脚本里），请保存为**带 BOM 的 UTF-8**；上面模板全用 `$env:USERPROFILE` 变量，纯 ASCII，无 BOM 也能被任何 PowerShell 版本正确解析。

---

## 7. 手动离线验收

打开一个新的 PowerShell 窗口，执行：

```powershell
$ch = "$env:USERPROFILE\.codex-turnguard"
$exe = "$env:LOCALAPPDATA\CodexTurnGuard\package\bin\codex.exe"

$env:CODEX_HOME = $ch
# 故意不设 CODEX_CCU_LANGUAGE_PACK_ROOT，测试默认 ccu\languages 查找：
Remove-Item Env:CODEX_CCU_LANGUAGE_PACK_ROOT -ErrorAction SilentlyContinue

& $exe --version
& $exe --i18n-self-check | ConvertFrom-Json | Select-Object active, locale, @{n='msgCount';e={($_.messages.PSObject.Properties | Measure-Object).Count}}
# 期望：active = True, locale = zh-CN, msgCount = 147

& $exe app-server --print-startup-config
# 期望退出码 0，输出 JSON

# 测完后清掉当前终端的 CODEX_HOME，避免影响同窗口后续敲原版 codex：
Remove-Item Env:CODEX_HOME -ErrorAction SilentlyContinue
```

都通过后，用第 6 节做的 `codex-zh.cmd` 启动即可。
