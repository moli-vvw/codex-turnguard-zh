# Turn Guard (v0.4.1)

Codex CLI 状态栏 provider（`status_line_provider` MCP）。与原生 `/statusline` 项**完全共存**：
原生项按 CCU 原生 `status_line_value_for_item` + `rainbow_color` 主题颜色/`zh-CN` Fluent 文案 1:1 渲染，
随后按确认的顺序追加 Turn Guard 指标：

```
[原生 /statusline 项...] │ TPS │ 缓存 │ 首字 │ 均轮 │ 任务轮数 N/100 │ 距压 N
```

## 默认显示项（按顺序）

原生项之后依次追加：

1. `TPS` — 最近一次模型调用的输出速度（`output_tokens / dt`，工具执行耗时已剔除）。`TURN_GUARD_TPS=0` 关闭。
2. `缓存 {pct}%` — 最近 **10 次**模型调用（窗口可用 `TURN_GUARD_CACHE_WINDOW` 调整，1..100）的缓存命中率
   （加权 `sum(cached_input_tokens) / sum(input_tokens)`，cached 截断到 input 上限）。
   颜色：`>=60%` 绿、`45–59%` 黄、`<45%` 红；无样本显示 `缓存 --`。`TURN_GUARD_CACHE_HIT=0` 关闭。
3. `首字 {s}s` — 首字延迟（TTFT）：
   - 优先读 Rust 流循环写的 sidecar `<CODEX_HOME>/turn_guard_metrics/<thread_id>.json` 的 `ttft_ms`（精确到单次模型请求首 token，重试时重置计时）；
   - sidecar 不存在或早于最后一次 `task_complete` 时，**回退使用 rollout `task_complete.time_to_first_token_ms`**（因此只升级 Python、未换 Rust 二进制重启后也能立即显示真实 `首字`）。
   `TURN_GUARD_TTFT=0` 关闭。
4. `均轮 {s}s` — 最近 10 次模型往返耗时均值（`rtt_samples` 窗口 10，剔除工具执行时间）。`TURN_GUARD_AVG_RTT=0` 关闭。
5. `任务轮数 N/100` — 与上游 100 模型回复上限同口径的 `v1_blocks` 计数（当前上下文项里连续的模型生成项 run 数，
   `role=="assistant"` 的 message 及 `reasoning`/`function_call`/`custom_tool_call`/`local_shell_call`/`web_search_call`/`image_generation_call`
   计入模型项，其余打断 run；`compacted` 后按 `replacement_history` 重建并带种子计数）。
   `>=85` 橙字提示建议 `/compact`，`>=95` 红字提示立即 `/compact`（阈值 `TURN_GUARD_WARN_AT` / `TURN_GUARD_CRITICAL_AT`）。
   后台监控线程每 5s 检查一次并弹一次 Windows 通知（`TURN_GUARD_NOTIFY=0` 关闭通知）。
6. `距压 N` — 距离模型回复数自动压缩阈值还剩多少轮：`max(0, compact_at - count)`。
   `compact_at` 优先取 `TURN_GUARD_COMPACT_AT` 环境变量，否则自动读取 `<CODEX_HOME>/config.toml` 的
   `model_reply_compact_threshold`（默认 90）。`<=15` 橙（`TURN_GUARD_COMPACT_WARN_LEFT`），`<=5` 红（`TURN_GUARD_COMPACT_CRIT_LEFT`）。`TURN_GUARD_COMPACT_LEFT=0` 关闭。

## 可选推荐指标（默认关闭，在 `[mcp_servers.turn-guard.env]` 中设为 `"1"` 开启）

| 环境变量 | 显示标签 | 含义 |
| --- | --- | --- |
| `TURN_GUARD_COMPACT_BUDGET_EST` | `可跑 ~N 轮` | **双阈值可跑轮数预估**：取“距离回复阈值 `compact_at` 剩余轮数”和“按近 10 次上下文 Token 增量估算距 `model_auto_compact_token_limit`（默认读 `config.toml`，可 `TURN_GUARD_AUTO_COMPACT_TOKENS` 覆盖）还剩多少轮”两者较小值。`<=3` 红、`<=8` 橙。 |
| `TURN_GUARD_AVG_TTFT` | `首字均 X.XXs` | 最近 10 次 `task_complete.time_to_first_token_ms` 的均值（观察上游首字延迟趋势）。 |
| `TURN_GUARD_COMPACT_COUNT` | `已压 N` | 当前会话累计发生 `compacted` 的次数（验证自动压缩确实在触发）。 |
| `TURN_GUARD_ERR_COUNT` | `报错 N` | 本线程 `task_complete` 携带 `error`（含上游 `session_turn_limit_exceeded`、限流/请求错误等）的累计次数。 |

所有 Turn Guard 自带指标也支持在 `status_line` 原生列表外自动去重；`cache-hit`、`ttft`、`avg-rtt`、`compact-left` 等别名仅在显式调用辅助函数时兼容。

## 原生 `/statusline` 项兼容性

- 原生 37 个 `StatusLineItem` ID 均有处理分支；在 `statusline` MCP 快照 `state` 中包含数据的原生项直接采用 TUI 计算值
  （如 `used_percentage` 已按原生 12000 基线归一化），主题色与 `claude_layout` 分色（进度条 `progress`/`progressEmpty`/`percent`、
  `session-timing` 的 `activeTime`、`permissions` 色）按主题 `statusLine` JSON 渲染。
- 4 个 Fluent 文案项（`context-remaining`、`context-used`、`used-tokens`、`quota`）读取 `messages.ftl`（locale 取 `<CODEX_HOME>/ui-language`），查找顺序：`CODEX_CCU_LANGUAGE_PACK_ROOT/<locale>/` → `<CODEX_HOME>/ccu/languages/<locale>/` → CCU 默认安装目录 → 内置同文案回退，与原生显示一致。
- `git-branch` / `project-name` 从本地 `.git/HEAD` 读取（5s 缓存，支持 worktree `gitdir:` 文件）；`task-progress` 从 rollout 的 `update_plan` 调用解析；
  `five-hour-limit`/`weekly-limit` 从 rollout `token_count` 的 `rate_limits` 读取（当上游未返回 `primary/secondary` 额度数据时按原生规则省略）；
  `quota` 支持 `CODEX_CCU_QUOTA_PATH`（CCU 多账号加权余额/额度格式）。
- `pull-request-number`、`branch-changes`、`workspace-headline` 依赖 TUI 内部 gh/工作区消息状态（快照未提供），按原生“无数据即省略”规则省略；
  `daybreak` 开关不在快照中，同样省略。

## 文件与安装说明

- MCP 入口：`plugins/turn-guard/mcp/statusline_server.py`（stdio JSON-RPC，无外部依赖，仅标准库；Python 3.11+ 内置 `tomllib`）。
- 只读取本地文件：rollout JSONL（增量 offset 读取，冷扫描约 0.5s / 28MB）、`config.toml`、`ui-language`、主题 JSON、Fluent FTL、sidecar JSON；
  **绝不主动发起任何模型或网络请求**。
- 配置位置：`<CODEX_HOME>/config.toml`（本套装安装器默认使用 `~/.codex-turnguard`） 中 `[mcp_servers.turn-guard]` 及 `[mcp_servers.turn-guard.env]`，
  `tui.status_line_provider = { server = "turn-guard", tool = "statusline" }`。
- Python 更新对**下次启动**的 Codex/MCP 子进程生效，不影响当前运行中的 Codex 进程。
- 测试：`python -B tests/test_turn_guard.py`（测试临时目录可用 `TURN_GUARD_TEST_TMP` 指定到非系统盘）。

## 自动压缩边界说明

Turn Guard 插件本身负责**状态栏展示与阈值提醒**（含可选 Windows 托盘气泡提醒）；真正执行模型回复数自动压缩的是 Codex 内核配置：

- `model_reply_compact_precompute_threshold = 80`：累计模型回复达到 80 后，在后台提前生成压缩摘要。
- `model_reply_compact_threshold = 90`：累计模型回复达到 90 后，在内部安全点（有工具 follow-up 的间隙或回合结束）应用/执行压缩，不强行终止正在执行的工具。
- 需开启 `[features] async_compaction = true`（后台预压缩还要求供应商支持 `remote_compaction = "v2"` 且能解析上下文窗口；不满足预压缩条件时，达到阈值仍会在安全点/回合结束触发前台兜底压缩），且不要开启 `features.token_budget`。

## 开源许可

本目录内 Turn Guard 插件与测试代码以 MIT License 发布。
