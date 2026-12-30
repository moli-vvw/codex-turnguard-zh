# 原理与配置详解（架构、i18n、防串译、自动压缩与配置层级）

本文面向想理解「为什么这样设计」「为什么不会把模型输出翻乱」「自动压缩到底什么时候触发」的进阶用户和二次开发者。

---

## 1. 整体组件关系

本套装由四部分组成，彼此通过公开文件/接口协作：

```text
┌─────────────────────────────────────────────────────────────────────┐
│ 启动器 codex-zh.cmd / codex-zh.ps1                                   │
│  设置 CODEX_HOME、CODEX_CCU_LANGUAGE_PACK_ROOT、CODEX_CCU_THEME...   │
└──────────────────────────────┬──────────────────────────────────────┘
                               │ 启动
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│ 定制 codex.exe（基于 Codex 0.180.0 + CCU i18n 分支 + 显示层增强）      │
│  1) CCU i18n 引擎：读取 ccu/languages/zh-CN/messages.ftl (Fluent)     │
│     支持 SlashCommand 描述、/status 卡片、引导页等 Fluent key         │
│  2) 编译进二进制的静态翻译表与动态模板匹配器（tr_ui / tr_line 等）     │
│     覆盖斜杠说明、审批文案、MCP 标签、侧栏、模型选择描述等             │
│  3) ratatui 渲染输出层挂接 + UI 渲染作用域抑制守卫                    │
│  4) 模型回复数压缩阈值 model_reply_compact_*（80 预压缩 / 90 安全点） │
│  5) TTFT 精确计时 sidecar 写入器（流循环首 token 打点）               │
└──────────────┬──────────────────────────────────┬───────────────────┘
               │ MCP stdio                        │ 本地文件读写
               │ (status_line_provider)           │ (rollout JSONL)
               ▼                                  ▼
┌──────────────────────────────┐   ┌──────────────────────────────────┐
│ Turn Guard MCP (Python 3.11+)│◄──┤ <CODEX_HOME>/sessions/**.jsonl    │
│ 渲染原生项(1:1主题) + 追加指标│   │ <CODEX_HOME>/config.toml         │
└──────────────────────────────┘   │ <CODEX_HOME>/turn_guard_metrics/ │
                                   │ <CODEX_HOME>/ccu/... (主题/FTL)  │
                                   └──────────────────────────────────┘
```

---

## 2. 语言包机制（CCU i18n / Fluent）与 `ui-language`

### 2.1 语言包目录与清单校验

定制二进制通过 `language_pack.rs` 加载语言包：

- 根目录解析：优先环境变量 `CODEX_CCU_LANGUAGE_PACK_ROOT`，否则 `<CODEX_HOME>/ccu/languages`（本套装安装器两个都覆盖到，默认可直接用 `<CODEX_HOME>/ccu/languages`）。
- 每个语言一个子目录，例如 `<root>/zh-CN/`，包含：
  - `manifest.json`
  - `messages.ftl`
- `manifest.json` 关键字段约束：
  - `schemaVersion: 1`、`type: "language"`
  - `id`（本包为 `codex-cli-ultra.zh-CN`）、`locale`（`zh-CN`）
  - `i18nApi: { "min": 1, "max": 1 }`（与二进制的 i18n API 版本范围相交）
  - `resources`: 列出 `path: "messages.ftl"` 及对应的 `sha256: "<hex>"`。
- **完整性校验**：加载时会核对 `messages.ftl` 实际字节的 SHA-256 是否与 `manifest.json` 里声明的一致。**如果你手动改了 `messages.ftl` 里的翻译文字，却没有同步重算并更新 `manifest.json` 里的 `sha256`，整个语言包会校验失败并被跳过！** 修复方法见 [troubleshooting.md](troubleshooting.md)。
- `en` / `en-US` 语言包会被跳过，因为英文文案内置于二进制本身。

### 2.2 语言偏好优先级

- `<CODEX_HOME>/ui-language` 文件（无 BOM 纯文本，如 `zh-CN`），界面内 `/language` 命令也会读写它。
- 非英语 locale（如 `zh-CN`）激活后，i18n self-check 显示 `active: true, locale: "zh-CN"`。

### 2.3 Fluent 文案与静态翻译表的关系

- `messages.ftl` 提供核心界面 Fluent key（文件内实际键名为短横线格式，如 `status-line-context-remaining`、`approval-run-command-title`、`command-popup-no-matches` 等；`--i18n-self-check` 输出里的 `tui.status-line.context-remaining` 这类点分 key 是 Rust 侧映射名），供 CCU i18n 接口直接查询。
- 但大量界面字符串在 Rust 源码里是**硬编码英文字面量或运行时拼接模板**（不查 Fluent key），比如侧栏条目、审批说明片段、动态 `format!(...)` 拼接串、状态标签、部分模型描述。这部分由编译进二进制的**静态表 + 模板匹配器**完成翻译。

---

## 3. 双通道显示翻译：`tr_ui` 与 `tr_ui_global_rec`

本定制版不是只改 `messages.ftl`（那样只能翻不到 150 个 key，绝大多数界面还是英文），也不是粗暴把 `println!` 全替换（那会污染日志、模型提示词和工具描述）。它采用**两层通道**：

### 3.1 精确表 `exact`（4,545 条）

只放**高置信、无歧义的纯 UI 字符串**，例如：

- 完整 UI 短语或句子（含空格或多词短语的菜单项、按钮、标题、说明句）；
- 少数经人工确认安全的词（如 MCP 状态 `failed` → `失败`、`disabled` → `已禁用`，仅通过显式标签翻译调用使用）。

**为什么一般不放无空格的普通英文单词进全局 `exact`**：
像 `model`、`command`、`month`、`image`、`goal` 这样的单词，在界面标签里可能出现，但在**变量名、协议字段、命令参数、文件后缀、模型输出**里更常见。把 `model` 全局映射成中文会直接破坏配置键和协议。
早期构建曾把单位后缀表（如 `image`→`张图片`、`month`→`个月`）或参数名关联错位的词误合入 `exact`，已在本构建中清理（例如去掉了 `model`、`auto`、`goal/goals`、`command/commands`、`month/months`、`image/images` 这类危险映射），裸单词默认走安全拒绝逻辑（除非经显式 `tr_ui` 白名单路径命中确认安全项）。

### 3.2 带槽模板 `tmpls`（1,198 个，`parts` + `zht` + `ng`）

处理 `format!("...{}...", arg)`、`format!("...{}...{}...", a, b)` 形式的动态字符串：

- 每个模板记录英文的**字面量分段 `parts`**（长度 = 槽位数 + 1）和**中文模板分段 `zht`**，以及是否无空格约束标记（`ng`）。
- 匹配时检查输入字符串是否以 `parts[0]` 开头、`parts[1]` 分隔等，并把中间夹的内容**逐字捕获为槽位参数 `args[i]`**。
- 输出时把 `zht` 的中文分段与 `args[i]` 拼起来——**`args[i]` 原样回填，绝不对槽位内容做递归翻译**。
  - 好处：`Worked for {}` 捕获到的 `"12m 03s"`、文件路径、`config.toml` 文件名、`2` 这样的数字都原样保留，不会出现把路径里的英文目录名也翻成中文的灾难。

---

## 4. 防乱码与防串译机制（重点）

用户最容易对「汉化版」反感的就是两类问题：

1. **乱码 / 编码事故**（中文变 `???`、UTF-8 双重编码变 `æ–‡å—`、BOM 导致语言识别失败）；
2. **半英半中的「串译」**（例如把一句英文日志翻成 `失败 gh api REST GET...`，或者把 `nvm current` 变成 `nvm 当前`、`Script completed` 变成 `已完成 Script`、`stream disconnected before completion: 一整句英文错误详情` 只翻了前半句）。

本构建针对这两类问题做了多层工程防护。

### 4.1 防乱码层

- **零递归翻译槽位**：上面说过，动态槽位 `args[i]` 原样回填，不做二次 `tr_ui`，杜绝嵌套模板二次拼接产生畸形中英文混杂。
- **零前缀模糊替换**：`UI_PREFIX_RULES` 为空（`prefix = []`），不做「只要以某英文词开头就翻成某中文前缀」的粗暴替换（这正是 `nvm current` → `nvm 当前` 这类事故的根源之一）。
- **禁用跨 crate 错误前缀模板**：从模板表中移除了 `("error: ", "")` 和 `("Failed to create unified exec process: ", "")` 两个开放尾模板。因为它们会把 Git 报错、正则解析报错、工具执行错误原封不动留下英文尾巴，只在前面贴个 `错误：` 或 `无法创建统一执行进程：`，造成满屏半英半中。错误信息保持原始英文完整呈现，既不截断也不误导排查。
- **UTF-8 编码纪律**：源码字符串均为合法 UTF-8（零 U+FFFD 替换字符），`ui-language` 和 `config.toml` 由安装器以无 BOM UTF-8 写入。
- **全量可达性与零误伤测试**：构建验证脚本对全部 1,198 个模板生成多样化合理槽位填充值做匹配仿真，要求 **1,198 / 1,198（100%）可达且输出精确等于预期中文模板、无丢槽**；同时用数万个来自真实会话的非 UI 字符串（用户输入、命令行、路径、模型输出片段）跑全局匹配器，验证**零误改**（例如 45,423 个非 UI 字符串全局翻译变更数为 0）。

### 4.2 防串译运行时守卫规则（在槽位回填前拦截）

即便模板本身看起来安全，开放槽位 `args` 的实际内容千变万化。因此在 `match_ui_template` 里、真正拼接中文 `zht` 之前，还加了硬规则守卫（Python 参考仿真与 Rust 1:1 一致）：

- **基础守卫 A/B/C**：限制槽位长度、禁止明显是代码/命令/路径的字符串命中非预期模板、`ng`（no-space 严格）模板要求槽位不含空格或含特定安全字符等。
- **规则 D1（空前缀模板拒绝纯英文词占据首槽）**：
  当 `parts[0]` 为空（中文模板以译文开头），若首槽 `args[0]` 含 ASCII 字母且并非纯数字/项目符号/空白缩进，拒绝匹配。
  - 拦截案例：`nvm current` 之类「英文命令名 + 空格 + 关键词」结构不再被误翻成 `nvm 当前`。
- **规则 D2b（开放尾模板的英文短语尾巴检测）**：
  对单槽且 `parts[1]` 为空（开放尾巴，如 `"Using "` → `"正在使用 "`）的非 `ng` 模板：若 `args[0]` 含字母、**不含**路径/标识符特征字符（`/ \ . \` ' " : _ - { %`）、**不含**数字，并且（是长度 >=3 的纯单词 **或** 含长度 >=3 的纯小写英文词），判定它是自然语言短语而非文件名/标识符 → 拒绝翻译（保持整句英文原样）。
  - 保留：`Using config.toml`（`args[0]` 含 `.` 和数字特征/扩展名点号 → 通过）、`Worked for 2m 03s`（含数字 → 通过）。
  - 拦截：`Using gh api REST GET...`（多词小写英文短语 → 拒绝，避免留下半句英文命令描述）。
- **规则 D2a（空前缀中文译文拒绝裸英文短语首槽）**：
  当 `parts[0]` 为空且中文译文首字符是汉字（`\u{4e00}..\u{9fff}`）时，若 `args[0]` 含字母、无标识符字符、无数字 → 拒绝。
  - 拦截案例：`Script completed` 不会再被拼成 `已完成 Script`，而是保持 `Script completed` 原文（或命中它自己完整的精确映射）。
- **规则 D3（开放尾模板最后一个槽位是多词英文句时整体拒翻）**：
  对开放尾模板（`parts[n]` 为空）且非 `ng`：取最后一个槽位 `args[n-1].trim()`，若它非空、不是以引号/反引号包裹的代码串、内部不含中文、长度 >=3 个词且其中含 **>=2 个长度 >=4 的纯小写英文单词** → 判定为英文句子/子句 → 拒绝翻译。
  - 拦截案例：`stream disconnected before completion: <一句很长的英文错误描述>` 不会变成 `在...之前连接断开：<一长串英文>`，而是整条保留原始英文错误文本，方便阅读与搜索报错。

**设计哲学**：宁可某些边角提示暂时显示通顺完整的英文原文，也绝不显示「半截中文+半截英文」或把命令/报错改得面目全非。

### 4.3 渲染作用域抑制（`UiTextHookSuppressGuard`）与 `paint`/`paint_raw`

翻译挂接在 `ratatui` 文本缓冲输出边界（全局挂接 `tr_ui_global_rec`）后，最大的风险是：**当 TUI 绘制历史对话、工具输出、diff、输入框时，文字也会流过同一个缓冲区，被全局挂接误翻！**

解决办法是「**作用域抑制 + 显式翻译豁免**」：

1. **显式翻译函数（`tr_ui` / `tr_line` / `tr_static`）**：由源码开发者在确认是纯 UI 文案的位置显式调用，**不受抑制守卫影响**。
2. **非 UI 渲染作用域抑制（`UiTextHookSuppressGuard`）**：在进入非 UI 组件渲染前压入守卫（RAII 风格，离开作用域自动恢复），作用域内缓冲区遇到字符串时**跳过全局自动翻译**。这些作用域包括：
   - 对话正文/历史单元格渲染（transcript / history cells）、Markdown/代码/diff 渲染、文本宽度测量（measurement）、原始滚屏模式；
   - 输入框文本区（`textarea`）、排队消息/待发送输入预览（`pending_input_preview`：用户排队输入的 prompt 预览原样显示，但预览框周围的提示如 `" to interrupt and send immediately)"` 已单独包 `tr_static` 翻译）；
   - 状态指示器思考摘要（`status_indicator_widget` / `summary_shimmer`）：推理摘要 shimmer 文本属于模型生成的 reasoning summary，**关闭对其正文的自动翻译**（`translate_main = translate && sample.map_or(true, |s| !s.header.is_reasoning())`），避免模型思考标题被当成 UI 翻掉；同时修正了 `Waiting for background terminal` 详情行的处理逻辑，保留 `details_max_lines` 截断与原类型。
3. **被抑制作用域内的纯 UI 片段改为显式 `tr_ui`**：
   有些组件（如审批弹窗 `approvals.rs`、动态详情 `dynamic.rs`、MCP 状态行 `mcp.rs`、侧栏 `sidebar_chooser.rs`）整体处在抑制作用域中（因为它们混排了命令、路径、文件名等非 UI 内容），但其中夹杂的**固定动作词/连接词/UI 标签**仍需要中文。
   - `approvals.rs`：只把固定的动作标签和连接词（通过局部 `ui_span`/`ui_bold` 映射并回退 `tr_ui`）翻译，**命令原文、主机名、文件路径、动态摘要 span 一律不包 `tr_ui`**。
   - `dynamic.rs`：仅 `verb.bold()` → `tr_ui(verb).bold()`。
   - `mcp.rs`：仅状态 `label.set_style(style)` → `tr_ui(label).set_style(style)`（因此 `failed`/`disabled` 能在标签上下文显示为 `失败`/`已禁用`，而不污染其他模块的普通字符串）。
   - `sidebar_chooser.rs`（侧栏选择器）：内部闭包拆为 `paint`（对可翻译的 UI 标题行调用翻译）与 `paint_raw`（对原始内容行不翻译直绘），两者都**显式接收 `buf: &mut Buffer` 参数**而非捕获外部可变引用（这修复了 Rust 闭包同时独占借用 `buf` 导致的 `E0596`/`E0524` 编译错误）。
   - 底部快捷键提示（`footer_hint.rs`）：`shortcut()` / `Hint::Button` 已对 label 调 `tr_ui(label)`，但键位名（`Ctrl`、`Esc`、`Tab`、`Enter`）本身不在 `exact` 中，保持英文键名。

### 4.4 `/model` 模型列表描述与品牌词保留

- `/model` 选择器里的模型说明文案通过 `model_desc_zh` 等专门映射与 `tr_ui` 覆盖中文化。
- 品牌名、套餐档位与模型标识（如 `Ultra`、`Max`、`Standard`、`Daybreak` 等）不在翻译表中，保持原文，避免把模型档位名翻成奇怪的中文词导致无法对应文档。

---

## 5. `rainbow_color` 主题与原生状态栏一致性

主题文件位于 `resources/themes/rainbow_color/theme.json`，部署到 `<CODEX_HOME>/ccu/themes/rainbow_color/theme.json`。

查找与选择顺序：

- 主题根目录：`CODEX_CCU_THEME_PACK_ROOT` → `<CODEX_HOME>/ccu/themes`（Turn Guard 还会兼容查找 CCU AppData 目录作为兜底）。
- 主题 ID：`CODEX_CCU_THEME` 环境变量 → `<CODEX_HOME>/ui-statusline-preset` → `<CODEX_HOME>/ui-theme` → 默认 `rainbow_color`。安装器把这几个文件和环境变量统一设为 `rainbow_color`。

`theme.json` 中的关键项：

- `statusLine.separator`: `" │ "`；`progressWidth`: `10`；`filled`: `"█"`、`empty`: `"█"`（靠颜色区分）；`modelEmojis`: `["🐱"]`；`modelReasoningStyle`: `"bracketed"`；
- `statusLine.colors`: `progress`（`#A6E3A1` 薄荷绿）、`progressEmpty`（`#3B4A42` 深绿灰）、`percent`（`#74C7EC` 天蓝）、`activeTime`（`#89DCEB`）、`separator`（`#CBA6F7` 紫）、`permissions`（`#FF6B80` 粉）等；
- `interface.layout`: `"claude"` —— 有 `interface` 对象时启用 `claude_layout` 多段分色进度条与分色计时格式，Turn Guard 在 Python 端完整移植了原生 `status_line_value_for_item` 对这些主题字段的解析与格式化逻辑（含 Token 紧凑格式化 `999_500` 晋级阈值、时长 `<60s` 两位小数 / `>=60s` `Xm YYs` 格式）。

---

## 6. TTFT（首字延迟）测量架构

精确测量「发出模型请求 → 收到首个流式 token」的耗时（TTFT）单靠 Python 读 rollout 做不到毫秒级准确，所以采用 **Rust 精确测量 + Python 双源回退**：

1. **Rust 侧**（`core/src/session/turn.rs` 流处理循环）：
   - 每次发起模型请求尝试（attempt）时记录起点 `Instant`；一旦流中到达首个 token（或对应首 token 事件）即结算毫秒数 `ttft_ms`。
   - 写入 `<CODEX_HOME>/turn_guard_metrics/<thread_id>.json`（先写临时文件再原子 rename，避免 Python 读到写了一半的 JSON），内容含 `ttft_ms` 与更新时间戳 `updated_at_ms`。请求重试会重置计时，只反映实际产生输出的那次尝试。
2. **Python 侧**（Turn Guard `_ttft_segment`）：
   - 读取 sidecar：若 sidecar 有效且不早于该线程最近一次 `task_complete` 完成时间（或没有更新时间字段但内容新鲜），使用 sidecar 的 `ttft_ms`；
   - 否则回退读取该线程 rollout 中最近一次 `task_complete.time_to_first_token_ms`。
   - 因此即便你先只更新了 Turn Guard Python 脚本、还没重启到新 Rust 二进制，也能立即在重启会话后看到基于 rollout 的真实 `首字` 数据。

---

## 7. 按模型回复数自动压缩的内核机制

源码位置（供查阅）：`codex-rs/config/src/config_toml.rs`、`codex-rs/core/src/session/turn.rs`、`codex-rs/core/src/session/async_compaction.rs`。

### 7.1 配置字段与默认值

| `ConfigToml` 根级字段 | 未配置时内核默认 | 本套装安装器默认 | 含义 |
| --- | --- | --- | --- |
| `model_reply_compact_precompute_threshold` | `75` | `80` | 累计模型回复达到该数后开始后台预压缩（`0` 表示禁用预压缩） |
| `model_reply_compact_threshold` | `90` | `90` | 累计模型回复达到该数后触发内部安全点/回合结束压缩（`0` 表示禁用回复数触发） |

`install.ps1` 之所以强制 `1 <= PrecomputeAt <= CompactAt <= 99`，是为了确保这两个阈值在**上游 100 次回复硬上限之前**触发（如果你想临时禁用某一档，可以手动把 `config.toml` 对应值改成 `0`）。

### 7.2 内核触发链路

1. **计数**：会话状态 `model_reply_window_count` 在每次产生带 `sampling_model` 的模型用量记录时 +1；发生 `compacted` 压缩完成时清零。
2. **后台预压缩启动（`async_compaction::maybe_start`）**：
   - 计算 `reply_precompute = (precompute_threshold > 0 && model_reply_window_count >= precompute_threshold)`。
   - 前置条件全部满足才启动后台并行摘要请求：
     - `async_compaction::enabled(...)` 为真（`Feature::AsyncCompaction` 开启、`allows_auto_compaction()` 为真、未启用 `Feature::TokenBudget`；若启用 `AsyncCompactionRootOnly` 则非根智能体不启用）；
     - `reply_precompute == true` 或 Token 使用量达到 `async_compaction_threshold_percent`（百分比门槛默认由 `async_compaction` 配置/默认值决定，对 `reply_precompute` 会豁免该百分比门槛）；
     - 能解析出上下文窗口大小（`resolved_context_window()` 为 `Some`）；
     - 供应商 `remote_compaction` 能力为 `V2`（远程压缩协议 V2）；
     - 当前没有耗尽工作预算、未达 token_limit 硬墙、没有同版本历史已在进行的压缩。
3. **回合中安全点应用（`turn.rs` 模型采样返回后）**：
   - 计算 `reply_compact_due = reply_threshold > 0 && model_replies >= reply_threshold`。
   - 若还需要继续执行工具 follow-up（`needs_follow_up`），在安全检查点检查 `should_roll_over`：当 `auto_compaction_enabled && needs_follow_up && (token_limit_reached || candidate.is_some() || reply_compact_due)` 时触发窗口滚动/压缩应用。此时上一轮模型响应已经结束、下一轮请求尚未发出，是天然的**安全点**，不会砍断正在执行的工具命令。
4. **回合结束兜底（`turn.rs` turn 即将返回时）**：
   - 计算 `reply_post_due = reply_threshold > 0 && post_turn_replies >= reply_threshold`。
   - 当 `auto_summarization_enabled`（`allows_auto_compaction()` 且未启用 `token_budget`）、没有排队中的用户新输入、未被取消，且 `reply_post_due` 为真时：调用 `run_auto_compact(..., CompactionPhase::PostTurn, ..., CompactionFallback::Foreground)` —— **即使没有后台预压缩候选（`candidate` 为 `None`）也强制前台执行一次摘要压缩**。这就是不依赖供应商预压缩能力也能兜底的最后保险。
5. **为什么不杀任务**：压缩发生在模型响应边界与工具间隙，压缩完通过 `replacement_history`（包含压缩摘要和必要的保留上下文）替换当前上下文历史，原线程继续运行；`sessions` 的 rollout JSONL 里会追加一条 `type: "compacted"` 事件，Turn Guard 正是据此感知压缩发生并更新种子块数和 `已压 N` 计数。

---

## 8. Codex 配置层级与 `status_line_provider` 特殊规则

理解配置层级能解决很多「我明明在文件里写了却不生效」的问题：

1. **生效目录由 `CODEX_HOME` 决定**：
   - 官方原版默认 `CODEX_HOME = %USERPROFILE%\.codex`。
   - 本套装启动器把 `CODEX_HOME` 设为 `%USERPROFILE%\.codex-turnguard`（除非你自定义）。因此 `config.toml`、`sessions/`、`ui-language`、`ccu/` 都必须在**当前生效的 `CODEX_HOME`** 下。
2. **配置层级（高优先级覆盖低优先级）**：
   - 命令行 `-c key=value`（SessionFlags）最高；
   - 企业/系统托管配置、MDM；
   - **用户级 `<CODEX_HOME>/config.toml`**；
   - **项目级 `<项目目录>/.codex/config.toml`**（仅受信任项目加载，且能力受限）；
   - 打包默认值。
3. **`status_line_provider` 的层级白名单（源码 `config_layer_source.rs`）**：
   - `allows_status_line_provider()` 仅对 `User`、`SessionFlags`、`System`、`EnterpriseManaged`、`Mdm`、旧版托管配置等返回 `true`；
   - 对 **`Project`（项目目录 `.codex/config.toml`）和 `PackagedDefaults` 返回 `false`**，`effective_values()` 会直接剥掉该字段！
   - 因此 **`status_line_provider` 必须放在 `<CODEX_HOME>/config.toml`（用户层）或命令行 `-c` 里**，放在项目 `.codex/config.toml` 里不会生效。
4. **未知字段与 `--strict-config`**：
   - `ConfigToml` 上标注的是 `#[schemars(deny_unknown_fields)]`（生成 JSON Schema 时禁止额外属性），serde 反序列化本身并没有加 `#[serde(deny_unknown_fields)]`。
   - **非严格模式**：加载器用 `serde_ignored` 收集被忽略的未知字段并生成一条**启动告警（warning）**，配置照常加载运行。
   - **`--strict-config` 模式**：把被忽略的未知字段、未知 feature key、未知 TUI 子键、非法 `status_line_provider` 一律变成**致命配置错误**（拒绝启动）。
   - 所以本安装器合并配置后：用非严格 `app-server --print-startup-config` 作为硬门槛（确保语法/类型/重复表无误且能真正加载），同时把 `--strict-config` 结果只作为提示。
5. **`config.toml` 编码**：标准 UTF-8（建议无 BOM）。手写含中文注释的 `config.toml` 用现代编辑器保存为 UTF-8 即可；`ui-language` 等对纯 token  trim 的文件务必确保无 BOM。
