# 状态栏指标、原生项兼容性与环境变量参考

本文详细说明启用 Turn Guard（`status_line_provider`）后状态栏的组成、渲染规则、37 个原生 `StatusLineItem` 的支持情况，以及全部 `TURN_GUARD_*` 环境变量。

---

## 1. 显示结构：原生项在前，Turn Guard 指标在后

Turn Guard 是一个通过 stdio JSON-RPC 工作的 MCP `statusline` provider：

```toml
[tui]
status_line_provider = { server = "turn-guard", tool = "statusline" }
```

工作方式：

1. TUI 每次刷新状态栏时，把当前状态快照 `state` 放进 `resources/read` 请求的 `_meta["com.openai/codex-statusline-state"]` 传给插件（URI 为 `ui://turn-guard/footer`）。
2. 快照里的 `config.statusline_items` 就是你在 `/statusline` 界面里勾选的原生项 ID 列表（顺序即显示顺序）。
3. Turn Guard 读取这份列表，按 `rainbow_color` 主题与原生格式规则把每个原生项渲染成**一个或多个带颜色的 text run**（例如进度条拆成 `[` + 实心段 + 空段 + `] ` + 百分比分段上色），原生项之间用主题分隔符（默认 `" │ "`）隔开，且**同一原生项内部的多个颜色段之间不加多余空格**。
4. 然后在末尾依次追加 Turn Guard 自己的指标（每个指标之间同样用分隔符隔开）。
5. 单行节点数受原生 256 节点预算约束；行布局使用 `wrap: "wrap"`, `gap: 0, rowGap: 0`。

> **如果不开 Turn Guard**（没有 Python 或传了 `-NoTurnGuard`）：`install.ps1` 不会写 `status_line_provider`，状态栏完全由 TUI 内置原生渲染器绘制（同样使用 `rainbow_color` 主题颜色、同样支持 `/statusline` 勾选原生项），只是没有 `任务轮数`、`缓存`、`首字` 等附加指标。

---

## 2. Turn Guard 追加指标（默认顺序）

在原生项之后，默认按以下固定顺序追加：

`[原生项...]` → `TPS` → `缓存` → `首字` → `均轮` → `任务轮数 N/100` → `距压 N`

若开启第 2.4 节的默认关闭扩展指标，它们会**追加在 `距压` 之后**，顺序依次为：`可跑 ~N 轮` → `首字均` → `已压 N` → `报错 N`（无样本的指标按原生无数据规则暂不显示，如 `首字均` 在还没有回合完成样本时不出现）。Turn Guard 自带指标自动去重：若原生 `statusline_items` 列表中显式包含了对应别名（如 `cache-hit`、`ttft`/`first-token`、`avg-rtt`/`rtt`、`compact-left`），对应的附加段不会重复渲染。

### 2.1 默认开启的 6 个指标

| 指标示例 | 含义与计算口径 | 颜色与告警 | 关闭/调整方式 |
| --- | --- | --- | --- |
| `TPS 24`（<10 时如 `TPS 3.4`，无数据显示 `TPS --`） | 最近一次模型响应的输出速度 `output_tokens / 生成耗时秒数`，**剔除工具执行耗时** | 主题强调色 | `TURN_GUARD_TPS = "0"` |
| `缓存 97%` | 最近 **10 次**模型响应的加权输入缓存命中率：`sum(cached_input_tokens) / sum(input_tokens)`（cached 截断到 input 范围）。窗口大小可通过 `TURN_GUARD_CACHE_WINDOW` 改为 1..100 | `>=60%` 绿，`45–59%` 黄，`<45%` 红；无样本显示 `缓存 --` | `TURN_GUARD_CACHE_HIT = "0"` |
| `首字 1.25s`（>=10s 时一位小数如 `首字 31.0s`） | 首字延迟 TTFT：优先读取定制 Rust 二进制写的精确 sidecar `<CODEX_HOME>/turn_guard_metrics/<thread_id>.json` 中的 `ttft_ms`（在流循环收到首个 token 时打点，重试会重置计时）；当 sidecar 不存在或早于最近一次 `task_complete`（例如刚更新 Python 还没换二进制）时，**自动回退读取 rollout 中 `task_complete.time_to_first_token_ms`** | 主题时间色；无数据显示 `首字 --` | `TURN_GUARD_TTFT = "0"` |
| `均轮 4.2s`（固定一位小数） | 最近 10 次模型往返耗时（模型请求发出到响应完成，剔除工具执行时间）的均值 | 主题时间色；无样本 `均轮 --` | `TURN_GUARD_AVG_RTT = "0"` |
| `任务轮数 42/100` | 当前上下文窗口中的模型回复块数（`v1_blocks` 口径，与上游 100 次模型回复上限对齐，详见第 4 节）。压缩后按 `compacted.payload.replacement_history` 重建并带种子计数，不会粗暴从 0 盲算 | 默认色；`>=85` 显示 `⚠建议/compact`；`>=95` 显示 `⚠立即/compact` 红字 | 阈值：`TURN_GUARD_LIMIT`（默认 100）、`TURN_GUARD_WARN_AT`（默认 85）、`TURN_GUARD_CRITICAL_AT`（默认 95） |
| `距压 48` | 距离模型回复数自动压缩阈值还剩多少轮：`max(0, compact_at - count)`。`compact_at` 优先取 `TURN_GUARD_COMPACT_AT` 环境变量，否则自动读 `<CODEX_HOME>/config.toml` 的 `model_reply_compact_threshold`（默认 90） | `<=15` 橙，`<=5` 红，其余正常色 | `TURN_GUARD_COMPACT_LEFT = "0"`；告警阈值 `TURN_GUARD_COMPACT_WARN_LEFT`（默认 15）、`TURN_GUARD_COMPACT_CRIT_LEFT`（默认 5） |

### 2.2 Windows 本地提醒

- 后台监控线程每 **5 秒**检查一次最近活跃（120 秒内有状态栏请求）的线程，读取本地 rollout 更新计数。
- 到达 `WARN_AT`（默认 85）弹一次气泡提醒：`Codex 模型回复已达约 N/100，建议尽快手动 /compact。`
- 到达 `CRITICAL_AT`（默认 95）弹一次气泡提醒：`Codex 模型回复已达约 N/100，接近上限！`
- 每个压缩窗口内同一档位只提醒一次，发生 `compacted` 压缩后重新武装（可再次提醒）。
- 提醒通过本地 PowerShell `System.Windows.Forms.NotifyIcon` 气泡弹窗显示（隐藏窗口、无控制台弹出、12 秒后自销毁），**不访问网络**。
- 关闭气泡提醒（仍保留底部颜色预警）：`TURN_GUARD_NOTIFY = "0"`。

### 2.3 性能与隐私

- 只读取本地文件：当前线程的 rollout `.jsonl`（增量 offset 读取，半截未换行 JSON 不消费，文件截断/重建时自动重置状态）、`config.toml`、`ui-language`、主题 `theme.json`、语言包 `messages.ftl`、TTFT sidecar JSON、当前工作区 `.git/HEAD`（5 秒缓存）。
- **绝不发起任何模型请求、不调用模型 API、不上传任何会话内容**；唯一的子进程是可选的本地 Windows 气泡通知 PowerShell。
- MCP 主循环做了异常兜底：坏 JSON、未知方法、错误参数类型、快照字段缺失都返回标准 JSON-RPC 错误码（`-32700`/`-32600`/`-32601`/`-32602`/`-32603`），不会导致进程崩溃或往 stderr 打 traceback（保持 stdio 通道干净）。

### 2.4 推荐扩展指标（默认关闭，设 `"1"` 开启）

| 环境变量（设 `"1"` 开启） | 显示示例 | 作用与推荐理由 |
| --- | --- | --- |
| `TURN_GUARD_COMPACT_BUDGET_EST` | `可跑 ~7 轮` | **双阈值可跑轮数预估**：取「距离回复阈值 `compact_at` 剩余轮数」与「按近 10 次上下文 Token 平均增量估算距离 `model_auto_compact_token_limit` 剩余轮数」两者的较小值。`<=8` 橙、`<=3` 红。对同时受回复数上限和 Token 窗口限制的模型特别有用。可用 `TURN_GUARD_AUTO_COMPACT_TOKENS` 显式覆盖 Token 上限。 |
| `TURN_GUARD_AVG_TTFT` | `首字均 1.34s`（>=10s 一位小数） | 最近 10 次 `task_complete.time_to_first_token_ms` 的平均首字延迟。判断上游最近是稳定变快还是拥堵变慢，比单次瞬时值更直观。 |
| `TURN_GUARD_COMPACT_COUNT` | `已压 3` | 当前会话 rollout 中累计 `compacted` 次数（`>0` 绿色，0 灰色）。**用来直接验证自动压缩确实在触发**：长任务跑到 80–100 轮区间后看到这个数字 +1，同时 `任务轮数` 回落，就证明机制生效了。 |
| `TURN_GUARD_ERR_COUNT` | `报错 1` | 本线程 `task_complete` 携带 `error`（包括上游 `session_turn_limit_exceeded`、限流、连接错误等）的累计次数（只统计本线程，不统计子智能体；`>0` 红色，0 灰色）。帮助发现“悄悄撞了一次上限然后重试”的情况。 |

要开启其中任意几个，在 `<CODEX_HOME>\config.toml` 的 `[mcp_servers.turn-guard.env]` 里加一行后**重启 `codex-zh`**（MCP 子进程随会话启动时读取环境变量）：

```toml
[mcp_servers.turn-guard.env]
CODEX_HOME = "C:/Users/yourname/.codex-turnguard"
TURN_GUARD_LIMIT = "100"
TURN_GUARD_WARN_AT = "85"
TURN_GUARD_CRITICAL_AT = "95"
TURN_GUARD_NOTIFY = "1"
TURN_GUARD_COMPACT_COUNT = "1"
TURN_GUARD_COMPACT_BUDGET_EST = "1"
```

---

## 3. 全部 `TURN_GUARD_*` 环境变量一览

所有值都是 TOML 字符串（`"1"`/`"0"`，数字写 `"90"`）。

| 变量 | 默认值 | 作用 |
| --- | --- | --- |
| `TURN_GUARD_LIMIT` | `"100"` | 模型回复上限分母 N/100 |
| `TURN_GUARD_WARN_AT` | `"85"` | 预警阈值（橙字 + 首次气泡提醒），会被夹在 `1..LIMIT` |
| `TURN_GUARD_CRITICAL_AT` | `"95"` | 紧急阈值（红字 + 紧急气泡提醒），会被夹在 `WARN_AT..LIMIT` |
| `TURN_GUARD_NOTIFY` | `"1"` | `"0"` 关闭 Windows 气泡通知（保留状态栏颜色/文字预警） |
| `TURN_GUARD_TPS` | `"1"` | `"0"` 关闭 `TPS` |
| `TURN_GUARD_CACHE_HIT` | `"1"` | `"0"` 关闭 `缓存` |
| `TURN_GUARD_CACHE_WINDOW` | `"10"` | 缓存命中率滑动窗口样本数（1..100） |
| `TURN_GUARD_TTFT` | `"1"` | `"0"` 关闭 `首字` |
| `TURN_GUARD_AVG_RTT` | `"1"` | `"0"` 关闭 `均轮` |
| `TURN_GUARD_COMPACT_LEFT` | `"1"` | `"0"` 关闭 `距压` |
| `TURN_GUARD_COMPACT_AT` | 未设置时读 `config.toml` 的 `model_reply_compact_threshold`（再默认 90） | 手动指定 `距压` 用的压缩阈值；设 `<=0` 或非数字回退 90 |
| `TURN_GUARD_COMPACT_WARN_LEFT` | `"15"` | `距压` 橙色预警剩余轮数（最小 1） |
| `TURN_GUARD_COMPACT_CRIT_LEFT` | `"5"` | `距压` 红色紧急剩余轮数（夹在 `1..WARN_LEFT`） |
| `TURN_GUARD_COMPACT_BUDGET_EST` | `"0"` | `"1"` 开启 `可跑 ~N 轮` 双阈值预估 |
| `TURN_GUARD_AUTO_COMPACT_TOKENS` | 读取 `config.toml` 的 `model_auto_compact_token_limit` | 覆盖 `可跑 ~N 轮` 估算所用的 Token 上限 |
| `TURN_GUARD_AVG_TTFT` | `"0"` | `"1"` 开启 `首字均`（10 次均值） |
| `TURN_GUARD_COMPACT_COUNT` | `"0"` | `"1"` 开启 `已压 N`（累计压缩次数） |
| `TURN_GUARD_ERR_COUNT` | `"0"` | `"1"` 开启 `报错 N`（本线程错误完成次数） |

另外插件还会读取以下非 `TURN_GUARD_` 环境变量用于对齐主题与配额：

- `CODEX_HOME`：指定数据目录（安装器已在 `[mcp_servers.turn-guard.env]` 固定写入，勿随意改错）。
- `CODEX_CCU_THEME` / `CODEX_CCU_THEME_PACK_ROOT`：主题 ID 覆盖 / 主题包根目录覆盖。
- `CODEX_CCU_LANGUAGE_PACK_ROOT`：语言包根目录覆盖（用于读取 4 个 Fluent 文案）。
- `CODEX_CCU_QUOTA_PATH`：CCU 多账号配额文件路径（若配置了该项，`quota` 原生项可据此显示额度百分比）。

---

## 4. `任务轮数 N/100` 的 `v1_blocks` 计数口径

为了让状态栏数字尽量贴近上游「每个会话 100 次模型回复」的真实限制口径，Turn Guard 不数用户消息、也不数单次工具调用次数，而是按当前上下文中的**模型生成项连续段（model-authored item runs）**计数：

- 属于「模型生成项」的 `response_item`：
  - `type == "message"` 且 `role == "assistant"`；
  - `type` 属于 `reasoning`、`function_call`、`custom_tool_call`、`local_shell_call`、`web_search_call`、`image_generation_call`。
- 连续的一段模型生成项记为 **1 个模型回复块**；中间被非模型项（例如工具输出 `function_call_output` / `custom_tool_call_output`、用户消息）打断后，下一段模型生成项再 +1。
- 同 `id` 的条目重复出现（增量更新）只更新对应位置的属性，不重复加块；未写完一整行（末尾无换行符）的部分追加先忽略，等写完整再读。
- 遇到 `type == "compacted"` 事件：压缩计数 +1，清空旧块序列，用 `payload.replacement_history` 重建上下文标志序列并据此计算种子块数（而不是盲目归零，避免压缩后保留的模型块被漏算）。
- 在实测真实会话数据中，本口径在全部 9 次上游 100 次模型回复限制触发事件点上都稳定等于 **101**，对非限制类压缩（低于 95）计数均小于 90，且压缩后 `replacement_history` 种子计数合理。

---

## 5. 37 个原生 `/statusline` 项支持明细

Turn Guard 对全部 **37 个官方 `StatusLineItem` ID** 都有渲染分支。数据来源优先用 TUI 通过 MCP 快照传来的值（保证与原生口径一致，例如上下文已用百分比 `used_percentage` 已按原生 12000 `BASELINE_TOKENS` 归一化），快照未提供的本地可推导字段再从本地文件读取。

| 原生项 ID | 支持情况 | 说明 |
| --- | --- | --- |
| `model` | 支持 | 模型显示名，主题 `model` 色 |
| `model-with-reasoning` | 支持 | 按 `rainbow_color` `bracketed` 格式：`🐱 model[effort]`（取 `modelEmojis` 首个 emoji），带 `service_tier_display_name` 时按原生小写追加 |
| `reasoning` | 支持 | 推理强度标签 |
| `current-dir` | 支持 | 当前工作目录 |
| `project-name` | 支持 | 项目名（从本地工作区 `.git` 推导，5 秒缓存） |
| `hostname` | 支持 | 本机主机名（`socket.gethostname()`） |
| `git-branch` | 支持 | 分支名（本地 `.git/HEAD`，支持 worktree `gitdir:` 指针文件） |
| `pull-request-number` | 快照无数据时省略 | 依赖 TUI 内部 GitHub/gh 状态，MCP 快照未提供；按原生“无数据即省略”规则处理 |
| `branch-changes` | 快照无数据时省略 | 依赖 TUI 内部分支变更统计状态，快照未提供 |
| `run-state` | 支持 | 会话状态（如 `Working`、`Ready` 等，随 UI 显示层统一处理） |
| `permissions` | 支持 | 权限显示名（如 `Workspace Write`），主题 `permissions` 色 |
| `approval-mode` | 支持 | 审批模式文案（如 `on-request` 映射为原生文案） |
| `context-remaining` | 支持 | 读取 Fluent `status-line-context-remaining`（默认 `上下文剩余 { $percent }%`） |
| `context-used` | 支持 | 读取 Fluent `status-line-context-used`（默认 `上下文已用 { $percent }%`） |
| `context-tokens` | 支持（需窗口大小） | `used/window` 紧凑格式（如 `233K/828K`），上下文窗口未知时省略 |
| `context-progress` | 支持（需窗口大小） | `claude` 布局多段彩色进度条 `[██████████] 27%`（`progress`/`progressEmpty`/`percent` 分色） |
| `session-timing` | 支持 | `⏱ 已用时长 ⚡活跃时长`（`time` 与 `activeTime` 分色；原生 `<1s`/`s` 两位小数/`分 秒` 格式） |
| `quota` | 有数据时显示 | 优先 `CODEX_CCU_QUOTA_PATH` / 快照额度，或 rollout `token_count.rate_limits`；读 Fluent `status-line-quota-remaining`；上游不返回额度（`rate_limits` 为 null 且未配 quota 文件）时按原生规则省略 |
| `five-hour-limit` | 有数据时显示 | 5 小时窗口限额；当上游 `rate_limits.primary` 为 `null` 时按原生规则省略 |
| `weekly-limit` | 有数据时显示 | 周限额；当上游 `rate_limits.secondary` 为 `null` 时按原生规则省略 |
| `codex-version` | 支持 | 客户端版本号（取快照 `app.cli_version`） |
| `context-window-size` | 支持（需窗口大小） | `xxx window` |
| `used-tokens` | 支持 | 读 Fluent `status-line-tokens-used`（默认 `已用 { $tokens }`） |
| `total-input-tokens` | 支持 | `xxx in`（紧凑格式） |
| `total-output-tokens` | 支持 | `xxx out` |
| `thread-credits` | 有数据时显示 | 线程 credits（取快照 `usage.cost`） |
| `estimated-thread-cost` | 有数据时显示 | 预估费用（如 `~$0.12`，取快照 `usage.cost`） |
| `thread-id` | 支持 | 当前线程 UUID |
| `fast-mode` | 支持 | Fast 模式状态标签（依快照配置/服务层级信息） |
| `daybreak` | 快照无开关状态时省略 | 开关状态不在快照中，按原生无数据规则省略 |
| `raw-output` | 支持 | 原始输出模式标签（`app.display_mode == "raw"` 时） |
| `thread-name` | 有名称时显示 | 会话名称（仅在设置过时显示） |
| `thread-title` | 支持 | 会话标题（未命名时按原生回退显示线程 ID） |
| `workspace-headline` | 快照无数据时省略 | 工作区标题消息状态不在快照中 |
| `task-progress` | 支持 | 解析本线程 rollout 中最近一次 `update_plan` 工具调用，显示 `Tasks 已完成/总数`（如 `Tasks 1/2`） |
| `profile` | 有配置时显示 | `profile: <名称>`（取 `config.profile`） |
| `provider` | 支持 | `provider: <供应商标识>`（取模型/provider 信息） |

Fluent 文案读取顺序（仅针对 `context-remaining`、`context-used`、`used-tokens`、`quota` 4 个键）：

1. `CODEX_CCU_LANGUAGE_PACK_ROOT/<locale>/messages.ftl`
2. `<CODEX_HOME>/ccu/languages/<locale>/messages.ftl`（本套装默认安装位置）
3. CCU 默认安装目录下的 `languages/zh-CN/messages.ftl`
4. 内置同文案回退（中文 `上下文剩余 { $percent }%` 等，英文 `Context { $percent }% left` 等）

locale 取 `<CODEX_HOME>/ui-language` 内容（默认 `zh-CN`）。非 Fluent 的原生字符串保持原生英文形式交给 TUI 写入时的全局显示翻译处理（与原生非 provider 状态栏走同一条显示翻译通道），因此原生项的表现与非 provider 原生状态栏一致。
