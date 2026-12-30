# 常见问题与排障指南

按你遇到的现象对号入座。文中所有路径如未特别说明，均指本套装默认隔离目录：

- 数据目录 `CODEX_HOME`：`%USERPROFILE%\.codex-turnguard`
- 安装目录 `InstallRoot`：`%LOCALAPPDATA%\CodexTurnGuard`
- 主程序：`%LOCALAPPDATA%\CodexTurnGuard\package\bin\codex.exe`

> **安全提醒**：向任何人或公开 GitHub Issue 反馈问题时，**不要直接粘贴 `auth.json`、API Key（`sk-...`）、`Authorization: Bearer ...` 头或完整未脱敏的 `config.toml`**。本文末尾提供了自动脱敏的诊断信息收集脚本。

---

## 1. 下载与安装阶段问题

### 1.1 GitHub 下载慢、超时、`curl download failed` 或 `Invoke-WebRequest` 失败

- **原因**：直连 GitHub Release（实际跳转到对象存储）网络不稳定，或本地代理未对 `curl.exe` 生效（Windows 系统代理设置通常对 `Invoke-WebRequest` 生效，但 `curl.exe` 主要读 `HTTPS_PROXY` 环境变量）。
- **解决**：在运行安装命令的同一个 PowerShell 窗口里先设置代理（端口改成你自己的本地代理端口）再运行：
  ```powershell
  $env:HTTPS_PROXY = 'http://127.0.0.1:7897'
  $env:HTTP_PROXY  = $env:HTTPS_PROXY
  ```
- 也可以完全走**浏览器/下载器手动下载**全量包 zip，解压后用方式 A 离线安装，全程不再访问网络。

### 1.2 `Package ZIP SHA256 mismatch`

- 下载中断导致 zip 不完整，或你手动改了 `-ExpectedZipSha256` 写错了一位。
- 核对官方公布的 SHA-256：`d8a5b2f6aeaee4769de471c99b90d145935dc29655cb5ddc9d52979d08e82750`。
- 删除下载的不完整 zip 后重下；确认无误前安装器会主动中止，不会把损坏的包解压进系统。

### 1.3 C 盘空间不足，解压/下载失败

- 在线/zip 安装默认使用 `%TEMP%`（在 C 盘），峰值临时占用约几百 MB 到 1 GB。
- 加 `-TempDir` 指到剩余空间充足的盘（例如 `D:\temp` 或 `G:\temp`）：
  ```powershell
  powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -PackageZip "D:\path\bin.zip" -TempDir "D:\temp"
  ```
  安装器完成后会自动清理它在 `TempDir` 下创建的临时解压目录和临时下载 zip。

### 1.4 报错：`Codex is currently running from the target install directory ... Close it first`

- 你之前启动的 `codex-zh`（或从该 `package` 目录启动的其他程序）还在后台运行。Windows 不允许覆盖正在被执行的 `.exe`。
- **安装器不会替你杀进程**。请手动找到对应的窗口正常退出（`/exit` 或 Ctrl+C），或用以下命令确认是哪个 PID（只看路径在目标目录下的，别误关你正在用的其他官方 Codex）：
  ```powershell
  Get-CimInstance Win32_Process -Filter "Name='codex.exe' OR Name='codex-code-mode-host.exe'" |
    Select-Object ProcessId, ExecutablePath | Format-List
  ```
  确认对应的窗口已关闭后重新运行安装器。

### 1.5 `执行策略禁止运行此脚本` / `cannot be loaded because running scripts is disabled`

- 用包装脚本或带 `Bypass` 参数调用即可，无需永久修改系统执行策略：
  - 双击 `install.cmd`（它自带 `-ExecutionPolicy Bypass`）；
  - 或 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File "完整路径\install.ps1"`。
- 直接敲生成的 `codex-zh.ps1` 若被执行策略拦截，改用 **`codex-zh.cmd`**（CMD 批处理不受 PowerShell 执行策略限制）。

### 1.6 报错 `InstallRoot and CodexHome must be different directories` 或 `Refusing to use ...`

- 安装器拒绝把程序目录和数据目录设为同一个目录（也拒绝直接指向盘符根目录如 `C:\` 或用户根目录 `%USERPROFILE%`），防止卸载/升级时误删数据。给 `-InstallRoot` 和 `-CodexHome` 各指定一个独立子目录即可。

---

## 2. 启动后界面还是英文 / 部分英文 / 中文没生效

### 2.1 最常见原因：你启动的是原版 `codex`，不是 `codex-zh`

汉化编译在定制 `codex.exe` 里。如果你装了本套装后仍然敲 `codex`，启动的是 PATH 里 npm 的官方原版二进制，永远是英文。

- 用完整路径测试启动：
  `& "$env:LOCALAPPDATA\CodexTurnGuard\bin\codex-zh.cmd"`
- 检查命令解析位置：`Get-Command codex, codex-zh -All`。原版 `codex` 通常指向 `AppData\Local\nvm\...\codex.cmd`，而中文定制版是 `CodexTurnGuard\bin\codex-zh.cmd`。
- 想统一用 `codex` 命令名启动定制版，参考主 README 5.1 节的 PowerShell profile 函数方案。

### 2.2 用了 `codex-zh` 但仍是英文：检查 `CODEX_HOME` 和语言包路径

按顺序在 PowerShell 执行（纯离线检查）：

```powershell
$ch = "$env:USERPROFILE\.codex-turnguard"   # 自定义过 -CodexHome 就换成你的目录
$env:CODEX_HOME = $ch
& "$env:LOCALAPPDATA\CodexTurnGuard\package\bin\codex.exe" --i18n-self-check |
  ConvertFrom-Json | Select-Object active, locale
```

看结果分三种情况：

1. **`active = False` 或 `locale` 不是 `zh-CN`：**
   - **检查 `ui-language` 是否带了 BOM**：打开 PowerShell 看字节：
     ```powershell
     $b = [IO.File]::ReadAllBytes("$ch\ui-language")
     $b[0..3]
     # 如果前三个数是 239,187,191，就是有 BOM！重写为无 BOM：
     $enc = New-Object System.Text.UTF8Encoding($false)
     [IO.File]::WriteAllText("$ch\ui-language", "zh-CN`n", $enc)
     ```
   - **检查语言包文件是否存在且成对**：
     `$ch\ccu\languages\zh-CN\manifest.json` 和 `messages.ftl` 必须都在。
   - **检查是否手动改过 `messages.ftl` 导致哈希不匹配**：
     `manifest.json` 里的 `resources[0].sha256` 必须与 `messages.ftl` 的实际 SHA-256 完全一致。手动改过翻译文本的话，用下面的 Python 命令重算并更新 manifest（注意这会使它与发行原版哈希不同，但二进制只校验 manifest 内部自洽）：
     ```powershell
     python -B -c "import json,hashlib,pathlib; d=pathlib.Path(r'$ch')/'ccu'/'languages'/'zh-CN'; m=json.loads((d/'manifest.json').read_text(encoding='utf-8')); h='sha256:'+hashlib.sha256((d/'messages.ftl').read_bytes()).hexdigest(); m['resources'][0]['sha256']=h; (d/'manifest.json').write_text(json.dumps(m,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); print('updated', h)"
     ```
   - 也可以在会话里运行 `/language` 选择 `zh-CN`（简体中文）。

2. **`active = True, locale = zh-CN` 但界面仍有英文：**
   - 部分提示本来就设计为保留英文或属于原生项英文标签（例如键位名 `Ctrl`/`Esc`/`Enter`、模型品牌档位 `Ultra`/`Max`、命令名 `/compact`、文件路径、`Working` 等）。
   - 另外，若 `--i18n-self-check` 中文激活了，但直接敲 `codex.exe`（不通过 `codex-zh` 启动器）没设 `CODEX_HOME`，二进制会默认读 `%USERPROFILE%\.codex`（官方目录），那里的语言包没装就会显示英文。所以始终通过启动器或先设 `CODEX_HOME` 启动。
   - 如果确认是某句 UI 文案漏翻，请记录它的**完整英文原文**（越完整越好）反馈。

### 2.3 中文变成方块 `□□□` 或方框问号

这不是翻译表问题，而是**终端字体不支持中文/CJK 字符**：

- 推荐使用 **Windows Terminal**（微软商店免费安装），字体用支持中文的等宽字体（如 `Cascadia Mono` + 系统中文字体回退，或 `Sarasa Mono SC` / `Microsoft YaHei Mono`）。
- 老旧 `cmd.exe` 蓝底控制台默认点阵字体可能缺中文字形，换 Windows Terminal 即可解决。

---

## 3. 乱码或半英半中（串译）怎么办

- **先区分是「状态栏里的英文」还是「正文串译」**：
  - Turn Guard 状态栏里的 `TPS`、`5M in`、`120K out`、`Working` 等一部分是保留原生英文标签设计的短标记（非原生 Fluent 项走 TUI 显示层翻译通道，部分如 `5M in` 是紧凑单位格式，与原生英文状态栏一致），这是**预期设计**，不是乱码。
  - 模型回复正文、代码块、diff、命令行参数、文件路径保持英文是**刻意保护**的结果，也是正常且正确的。
- **如果看到一句界面文案变成「一半中文一半英文」**（例如某个报错前缀被翻了但后面的英文详情没翻）：
  本构建已经移除错误前缀类开放模板并加了 D1–D3 防串译规则，遇到残留个案时：
  1. 确认你运行的不是旧版二进制（运行 `codex-zh --version` 应为 `0.180.0-ccu.i18n.1`；如果你本机还有旧安装目录，检查启动器指向的 `package\bin\codex.exe` 是否已更新）。
  2. 把那句**完整的原始字符串/截图上下文**记录下来反馈给维护者，说明它出现在哪个弹窗/面板；项目维护者可以把该模板加入剪枝清单（`culprit_parts.json`）或转为安全规则后重新构建。

---

## 4. 状态栏与 Turn Guard 插件问题

### 4.1 状态栏只有原生项，没有 `TPS` / `任务轮数 N/100`

按顺序排查：

1. **确认装的时候找到了 Python 3.11+**：看 `install.ps1` 输出末尾的 `TURN_GUARD_ENABLED=`：
   - 如果是 `false`，说明 `-NoTurnGuard` 被传入，或者系统没找到满足 `import tomllib`（Python >= 3.11）的 Python。
   - 安装 Python 3.12+（例如 `winget install --id Python.Python.3.12 -e`），然后**重新运行一次 `install.ps1`** 即可自动补上（它保留你现有配置只更新托管项）。
2. **检查 `config.toml` 是否写了这两项**（必须在当前 `CODEX_HOME` 的 `config.toml`）：
   ```toml
   [features]
   tui_extensions_statusline = true

   [tui]
   status_line_provider = { server = "turn-guard", tool = "statusline" }
   ```
   并且存在 `[mcp_servers.turn-guard]` 段落。
3. **确认写在用户级 `config.toml`，而不是项目级**：
   如果你把 `status_line_provider` 写在了项目目录的 `.codex/config.toml` 里，Codex **会忽略它**（项目层不允许指定状态栏 provider）。请写到 `<CODEX_HOME>\config.toml`。
4. **检查启动日志里是否有 `Invalid tui.status_line_provider` 警告**：如果启动时看到 `Invalid tui.status_line_provider ... Using the built-in status line`，说明 `status_line_provider` 这一行 TOML 类型写错（必须是行内表 `{ server = "turn-guard", tool = "statusline" }`，且 `server` 名字与 `[mcp_servers.turn-guard]` 完全一致，不能有空格差异）。

### 4.2 `/mcp` 里 `turn-guard` 连接失败 / 启动超时

手动测试插件能不能启动（在 PowerShell 里直接前台运行，观察报错）：

```powershell
# 从 config.toml 里找到 command 和 args，直接前台跑（输入一行 initialize JSON 看是否返回 JSON）
$py = "你的python.exe绝对路径"
$srv = "$env:USERPROFILE\.codex-turnguard\turn-guard\plugins\turn-guard\mcp\statusline_server.py"
& $py -B -c "import sys; assert sys.version_info >= (3,11); import tomllib; print('python ok:', sys.executable)"
```

常见原因：

- `command` 写的是 `"python"` 而你的终端 PATH 里没有 Python 或指向 Microsoft Store 的 `python.exe` 重定向占位符 → 改成 Python 真实 `python.exe` 绝对路径（在 PowerShell 里用 `(Get-Command python).Source` 查，并排除 WindowsApps 目录下的 0 字节占位符，或用 `py -3 -c "import sys; print(sys.executable)"` 查真实路径）。
- `command` 写成了 `python.exe` 但指向 Python 3.10 或更旧版本（没有内置 `tomllib`）→ 换 Python 3.11+，或给 `install.ps1` 传 `-PythonExe "真实路径"` 重新安装。
- `args` 里的 `statusline_server.py` 路径不存在（例如手动移动了 `turn-guard` 目录但没同步改 `config.toml`）。
- `startup_timeout_sec` 过短或杀毒软件首次扫描拖慢启动 → 安装器默认写 `startup_timeout_sec = 30`（30 秒，足够宽裕）。

### 4.3 `任务轮数` 一直显示 `0/100`，或者 `首字`、`缓存` 一直是 `--`

- 最常见原因：`[mcp_servers.turn-guard.env]` 里的 **`CODEX_HOME` 和实际 `codex.exe` 的 `CODEX_HOME` 不一致**！
  - 比如启动器把 `CODEX_HOME` 设成了 `C:\Users\me\.codex-turnguard`，而 MCP `env` 里写的是 `C:\Users\me\.codex`，Turn Guard 就会去旧目录找会话文件，自然找不到当前线程的 rollout。
  - 检查两边 `CODEX_HOME` 完全一致（盘符大小写不敏感，但路径指向必须同一个目录）。改完 `config.toml` 后**重启 `codex-zh`**（MCP 子进程环境变量在启动时读取）。
- 刚开新会话还没发第一条消息时，计数本来就是 0、`缓存 --`、`首字 --`，发一轮对话后就会有值。
- `首字` 优先读 `<CODEX_HOME>/turn_guard_metrics/<thread_id>.json`（新二进制的精确计时），读不到时回退 rollout 的 `time_to_first_token_ms`，所以正常跑完一轮后一定会有数值。

### 4.4 勾选了某些原生项，但状态栏没显示

Turn Guard 对 37 个原生项全部有处理，其中几项遵循原生「无数据即省略」规则（详见 [statusline-reference.md](statusline-reference.md) 第 5 节表格）：

- 当上游接口不返回速率限制额度数据（`rate_limits` 为 `null`）时，`five-hour-limit`、`weekly-limit`、`quota` 不显示（这与官方原生状态栏行为一致）。
- `pull-request-number`、`branch-changes`、`workspace-headline`、`daybreak` 依赖 TUI 内部未通过 MCP 快照暴露的状态，快照没有时不显示。
- `context-tokens`、`context-progress`、`context-window-size` 需要知道上下文窗口大小；若模型目录和 `model_context_window` 都没提供窗口大小则省略。

### 4.5 Windows 气泡通知不弹，但底部有橙色/红色预警

- 检查 `[mcp_servers.turn-guard.env]` 里 `TURN_GUARD_NOTIFY` 是否为 `"1"`（设成 `"0"` 就不弹气泡）。
- 检查 Windows「设置 → 系统 → 通知」和「专注助手/勿扰模式」是否屏蔽了 PowerShell/脚本通知；气泡是通过 `System.Windows.Forms.NotifyIcon` 显示的（托盘图标停留约 12 秒）。
- 每个压缩窗口内同一档位只提醒一次（比如 85 提醒过一次，86 不会再重复弹，直到发生压缩归零后才会再次提醒）。这是防止打扰的设计，不是故障。

---

## 5. 自动压缩没有触发 / 还是撞到了 100 次模型回复上限

按可能性从高到低检查：

1. **你启动的是官方原版 `codex`，不是定制版 `codex-zh`**：
   再次强调：`model_reply_compact_threshold` 和 `model_reply_compact_precompute_threshold` **不是官方上游 `rust-v0.180.0` 的字段**！官方原版读到它们只会当作未知字段忽略。必须用定制二进制启动才会执行按回复数压缩。
2. **两个阈值写错了 TOML 位置（最常见手动配置错误）**：
   它们必须位于 **`config.toml` 顶部根表区域（任何 `[xxx]` 标题之前）**。
   如果你把它们放在了 `[tui]`、`[features]` 或 `[model_providers.xxx]` 下面，TOML 会把它们解析成子表字段，根级 `model_reply_compact_threshold` 根本没被设置（虽然未配置时内核默认也是 90，但如果你改了别的数字就会不生效）。
   快速验证根级解析结果（用 Python `tomllib` 打印根级键，而不是肉眼看文件位置）：
   ```powershell
   python -B -c "import tomllib,pathlib; d=tomllib.loads(pathlib.Path(r'$env:USERPROFILE\.codex-turnguard\config.toml').read_text(encoding='utf-8')); print('root threshold =', d.get('model_reply_compact_threshold'), 'precompute =', d.get('model_reply_compact_precompute_threshold'))"
   # 期望输出：root threshold = 90 precompute = 80（数字在根级，不能是 None）
   ```
3. **`[features]` 里 `async_compaction` 没开，或误开了 `token_budget`**：
   - 确保 `[features]` 下 `async_compaction = true`。
   - 确保没有 `token_budget = true`（开了它会关闭摘要压缩，改为直接按 Token 预算换窗口）。
4. **80 次预压缩没跑 ≠ 不会自动压缩，注意区分两个阶段**：
   - 80 次的**后台并行预生成摘要**需要供应商支持 `remote_compaction = "v2"` 且能解析模型上下文窗口（`model_context_window` 或模型目录提供）。自定义第三方中转如果不支持远程压缩 V2 协议，预生成摘要可能不提前启动。
   - 但到了 **90 次**，`turn.rs` 的 `reply_compact_due`（工具间隙安全点）和 `reply_post_due`（回合结束兜底，带 `CompactionFallback::Foreground`）**仍会执行前台自动压缩**。所以即便自定义中转不做后台预压缩，正常也应该在 90 附近被自动压缩保护。
5. **单次响应过长 / 一轮里模型回复极多 / 已达 100 的瞬间来不及压**：
   - 自动压缩检查发生在**模型一次响应完成之后**（安全点/回合结束），不会在单次流式输出进行到一半时强行插进去。
   - 如果阈值被手动调到 `99` 或 `100`，在 90→100 余量消失的情况下，一次模型请求内部若并发重试或消耗多次回复配额就可能撞墙。请保持默认 `PrecomputeAt = 80`、`CompactAt = 90`（或至少给上限留出 8–10 次余量）。
6. **压缩本身也消耗一次模型请求**：
   压缩本质上是让模型生成一份历史摘要（或在支持时走远程压缩接口）。如果上游把这次摘要请求也计入 100 次额度，90 触发能留出约 10 次余量正是为了覆盖它。如果手动把阈值设在 97–99，压缩请求本身就可能在发送时直接触发上游上限拒绝。
7. **界面上 `距压` 数值和你改的阈值对不上**：
   - `距压` 读取顺序：`TURN_GUARD_COMPACT_AT` 环境变量 > `<CODEX_HOME>/config.toml` 的 `model_reply_compact_threshold` > 默认 90。
   - 如果你在 `[mcp_servers.turn-guard.env]` 里手动加过 `TURN_GUARD_COMPACT_AT = "..."`，它会**覆盖** `config.toml`。去掉该环境变量行（或改成和 `model_reply_compact_threshold` 一样）并重启 `codex-zh`，界面就会跟着配置文件走。

---

## 6. 出现「钩子失败 / Hook failed」怎么修（通用 Windows 排查）

汉化版把英文 `Hook failed` 显示为「钩子失败」。它的意思是：你在 `hooks.json` 或智能体配置里声明的某个生命周期钩子（`SessionStart`、`UserPromptSubmit`、`PreToolUse`、`PostToolUse`、`Stop`、`PermissionRequest` 等）被触发执行了，但**子进程退出码非 0（启动失败或报错退出）**。Codex 每次收到钩子失败结果就会显示一次提示，所以配置写错时会在每轮对话/每次工具调用反复弹出。

### 6.1 头号原因（Windows 特有）：把 PowerShell 的 `&` 调用符写进了钩子命令

很多第三方工具（桌面助手、终端增强器等）在往 `hooks.json` 写 Windows 命令时写的是 **PowerShell 语法**：

```json
{ "command": "& 'D:/SomeTool/hook.exe' codex --hooks=full", "commandWindows": "& 'D:/SomeTool/hook.exe' codex --hooks=full" }
```

但在 Codex 0.180 的 Windows 命令执行器（`hooks/src/engine/command_runner.rs`）里，如果环境没有专门指定 `shell_program`，本地回退使用 **`COMSPEC`（即 `cmd.exe /C "<command>"`）** 来执行钩子命令！

`cmd.exe` 里 **`&` 是命令分隔符**，把 `& '...'` 放在开头会直接报 **`此时不应有 &。`**，在约 0.05 秒内以退出码 `1` 失败 → 界面显示「钩子失败 / Hook failed」。

**修复方法**：去掉开头的 `&` 和单引号，改成 `cmd.exe` 可直接执行的格式（含空格路径用英文双引号包起来）：

```json
{ "command": "\"D:/SomeTool/hook.exe\" codex --hooks=full", "commandWindows": "\"D:/SomeTool/hook.exe\" codex --hooks=full" }
```

如果钩子确实依赖 PowerShell 特有语法（管道、cmdlet、脚本块等），显式调用 PowerShell 解释器：

```json
"commandWindows": "powershell.exe -NoProfile -ExecutionPolicy Bypass -Command \"& 'D:/SomeTool/hook.ps1' arg1\""
```

### 6.2 第二常见原因：钩子脚本路径根本不存在或解释器找不到模块

- 典型报错特征（手动跑时能看到）：`Cannot find module 'C:\...\hooks\xxx.js'`、`系统找不到指定的路径`、`.ps1` 文件已被卸载残留配置引用。
- 有些配置藏在 **`config.toml` 的 `[agents.<智能体名>]` 段落下的 `hooks = [...]`** 里（例如某个第三方 preset 给子智能体注册了 `SessionStart` 钩子指向它自己的 `hooks/` 目录，后来你清理了那个目录但没清理 `config.toml` 引用）。
- **排查方法**：打开 `<CODEX_HOME>\hooks.json` 和 `<CODEX_HOME>\config.toml`，搜索 `hooks`，把里面提到的每一个 `.js`、`.exe`、`.py`、`.ps1` 路径在资源管理器里确认真实存在。不存在的插件残留项直接删除对应条目（改之前先备份文件）。

### 6.3 改了 `hooks.json` 命令后：信任哈希（`trusted_hash`）要更新

出于安全设计（防止恶意软件偷偷篡改你批准的钩子命令），Codex 对 `hooks.json` 里的每个钩子计算规范化定义的 SHA-256 哈希，记录在 `<CODEX_HOME>/config.toml` 的：

```toml
[hooks.state.'C:\Users\<你>\.codex\hooks.json:PreToolUse:0:0']
enabled = true
trusted_hash = "sha256:..."
```

- 当你修改了 `hooks.json` 里的 `command`、超时、参数等字段，原来的 `trusted_hash` 就不再匹配新的命令定义。不同步处理的话，钩子会变成「未信任/需审批」状态或不按预期执行。
- **推荐做法**：改完 `hooks.json` 后重启 Codex，在界面里运行 **`/hooks`** 斜杠命令，查看各钩子的信任状态并**在界面里重新批准信任**（由程序自己计算并写入正确的 `trusted_hash`，不要手抄别人的哈希，也不要自己随便编一个字符串填进去）。
- 如果是第三方桌面工具托管生成的 `hooks.json`（例如文件名旁边还有 `hooks.xxx-managed.json`），优先在该工具的界面里修复/关闭「托管钩子注入」，否则工具重启可能会把 `hooks.json` 覆盖回带 `&` 的错误写法。

### 6.4 本地不动 Codex 验证钩子命令修好了没有

把 `hooks.json` 里某条 `command` 字符串拿出来，**用 cmd 原样执行一遍**（模拟 Codex 的 `cmd.exe /C` 环境）：

```powershell
$cmd = '"D:/SomeTool/hook.exe" codex --hooks=full'   # 换成你 hooks.json 里的 command 原文
# 通过 cmd /c 执行并传入空 JSON 对象作为 stdin 测试退出码（钩子一般从 stdin 读事件 JSON）：
'{}' | cmd.exe /d /c $cmd
Write-Host "ExitCode=$LASTEXITCODE"
```

- 如果输出 `此时不应有 &` 或 `ExitCode` 非 0，说明命令在 `cmd` 下确实跑不通，按 6.1/6.2 修正。
- 如果退出码是 `0`（部分钩子对空 payload `{}` 会返回 0，或在正常事件 payload 下才返回 0），说明解释器与脚本路径本身已通。
- 注意：插件自带的钩子（非 `hooks.json` 直配）有时会依赖 Codex 运行时注入的环境变量（如插件根目录变量）或额外的内容哈希校验，单独在裸终端里测试环境不完整时表现可能不同，以 `/hooks` 界面和真实新会话为准。
- **已在运行中的旧 Codex 会话**：钩子运行器/信任状态可能在会话启动时已初始化，改完配置后请**开一个新会话**验证效果。

---

## 7. 如何收集「可安全公开」的诊断信息

把下面这段 Python 保存为 `diag.py` 或在 PowerShell 里直接运行，它会输出 `CODEX_HOME`、`ui-language`、语言包存在性以及 `config.toml` 里与状态栏/压缩/功能开关有关的**非敏感部分**，并自动屏蔽 API Key、`env_key`、`bearer`、`token`、`auth` 相关字段：

```powershell
python -B -c @"
import json, os, pathlib, subprocess, tomllib
ch = pathlib.Path(os.environ.get('CODEX_HOME') or (pathlib.Path.home() / '.codex-turnguard'))
cfg_p = ch / 'config.toml'
cfg = tomllib.loads(cfg_p.read_text(encoding='utf-8')) if cfg_p.exists() else {}

def clean(obj):
    import re
    bad = ('key', 'token', 'secret', 'password', 'bearer', 'auth', 'header')
    if isinstance(obj, dict):
        return {k: ('<redacted>' if any(b in k.lower() for b in bad) else clean(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [clean(x) for x in obj]
    if isinstance(obj, str):
        return re.sub(r'(sk-[A-Za-z0-9_-]{6,}|ghp_[A-Za-z0-9]+|github_pat_[A-Za-z0-9_]+)', '<redacted>', obj)
    return obj

subset = {k: cfg[k] for k in ('model_reply_compact_threshold', 'model_reply_compact_precompute_threshold', 'model_context_window', 'model_auto_compact_token_limit', 'model_provider', 'model') if k in cfg}
for sec in ('features', 'tui'):
    if isinstance(cfg.get(sec), dict):
        subset[sec] = clean(cfg[sec])
if isinstance(cfg.get('mcp_servers'), dict) and 'turn-guard' in cfg['mcp_servers']:
    subset['mcp_servers.turn-guard'] = clean(cfg['mcp_servers']['turn-guard'])
print('CODEX_HOME =', ch)
print('ui-language =', repr((ch/'ui-language').read_text(encoding='utf-8')) if (ch/'ui-language').exists() else None)
print('lang manifest exists =', (ch/'ccu/languages/zh-CN/manifest.json').exists())
print(json.dumps(subset, ensure_ascii=False, indent=2))
"@

# 另外附上离线的版本与 i18n 自检结果（替换为你的 codex-zh 启动器路径）：
# & "$env:LOCALAPPDATA\CodexTurnGuardin\codex-zh.cmd" --version
```

再把 `codex-zh --version` 的输出一起贴上（例如 `codex-cli 0.180.0-ccu.i18n.1`），反馈问题时就能让维护者快速定位而不泄露隐私。
