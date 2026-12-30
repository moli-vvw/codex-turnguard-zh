#!/usr/bin/env python3
"""Turn Guard: stdio MCP server coexisting native /statusline items with model-reply count."""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

URI = "ui://turn-guard/footer"
TOOL_NAME = "statusline"
PROTOCOL_VERSION = "2025-06-18"

TOOL: dict[str, Any] = {
    "name": TOOL_NAME,
    "title": "Turn Guard (原生状态栏+轮数/缓存/TPS/首字)",
    "description": "Coexist all native /statusline items (1:1 native formats and theme colors) and append TPS, cache hit, TTFT, mean model latency, reply count and turns to compaction.",
    "inputSchema": {"type": "object", "properties": {}},
    "_meta": {
        "openai/ui": {
            "entrypoints": [{"type": "statusline", "resourceUri": URI}]
        }
    },
}

MODEL_ITEM_WIRE_TYPES = frozenset({
    "reasoning",
    "function_call",
    "custom_tool_call",
    "local_shell_call",
    "web_search_call",
    "image_generation_call",
})


def _is_model_ctx_item(it: dict[str, Any]) -> bool:
    t = it.get("type")
    if t == "message":
        return it.get("role") == "assistant"
    return isinstance(t, str) and t in MODEL_ITEM_WIRE_TYPES


def _ctx_add(st: "ThreadStat", it: Any) -> None:
    if not isinstance(it, dict) or "type" not in it:
        return
    mid = it.get("id")
    key = mid if isinstance(mid, str) and mid else f"\x00anon-{st.ctx_seq}"
    st.ctx_seq += 1
    f = _is_model_ctx_item(it)
    idx = st.ctx_pos.get(key)
    if idx is not None:
        st.ctx_flags[idx] = f
    else:
        st.ctx_pos[key] = len(st.ctx_flags)
        st.ctx_flags.append(f)


def _ctx_block_count(st: "ThreadStat") -> int:
    # Count consecutive model-authored item runs (matches upstream model reply-window metric).
    n = 0
    prev = False
    for f in st.ctx_flags:
        if f and not prev:
            n += 1
        prev = f
    return n


def _ctx_set_items(st: "ThreadStat", items: Any) -> None:
    st.ctx_flags = []
    st.ctx_pos = {}
    st.ctx_seq = 0
    if isinstance(items, list):
        for it in items:
            _ctx_add(st, it)


COLORS = {
    "tps": "#B4BEFE",
    "model": "#F5E0DC",
    "usage": "#F5C2E7",
    "time": "#F9E2AF",
    "separator": "#CBA6F7",
    "muted": "#A5ADCB",
    "cyan": "#89DCEB",
    "context": "#A6E3A1",
    "context_warn": "#F9E2AF",
    "context_danger": "#FF6B80",
    "count_ok": "#89DCEB",
    "count_warn": "#FAB387",
    "count_danger": "#FF6B80",
    "cache_ok": "#A6E3A1",
    "cache_warn": "#F9E2AF",
    "cache_bad": "#FF6B80",
    "ttft": "#89B4FA",
    "rtt": "#F5C2E7",
}



def env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default


@dataclass
class ThreadStat:
    thread_id: str
    path: Path | None = None
    offset: int = 0
    pending: bytes = b""
    count: int = 0
    seen_ids: set[str] = field(default_factory=set)
    compactions: int = 0
    last_compact_ts: str | None = None
    context_tokens: int | None = None
    context_window: int | None = None
    last_model: str | None = None
    warned: bool = False
    critical_warned: bool = False
    last_scan_ms: float = 0.0
    last_mono: float = 0.0
    first_ts: str | None = None
    last_turn_start_ts: str | None = None
    task_active: bool = False
    ctx_flags: list[bool] = field(default_factory=list)
    ctx_pos: dict[str, int] = field(default_factory=dict)
    ctx_seq: int = 0
    tps: float | None = None
    tps_input_epoch: float | None = None
    usage_samples: list[tuple[int, int]] = field(default_factory=list)
    rtt_samples: list[float] = field(default_factory=list)
    first_epoch: float | None = None
    last_turn_start_epoch: float | None = None
    last_turn_end_epoch_ms: float | None = None
    last_turn_ttft_ms: float | None = None
    ttft_turn_samples: list[float] = field(default_factory=list)
    error_count: int = 0
    rate_limits: dict | None = None
    plan_progress: tuple[int, int] | None = None
    ctx_token_hist: list[int] = field(default_factory=list)


class RolloutTracker:
    def __init__(self, codex_home: Path, match_thread: bool = True) -> None:
        self.codex_home = codex_home
        self.sessions_root = codex_home / "sessions"
        self.archived_root = codex_home / "archived_sessions"
        self.match_thread = match_thread
        self.stats: dict[str, ThreadStat] = {}
        self.lock = threading.RLock()

    def _find_rollout(self, thread_id: str) -> Path | None:
        suffix = f"-{thread_id}.jsonl"
        candidates: list[Path] = []
        for root in (self.sessions_root, self.archived_root):
            if not root.is_dir():
                continue
            try:
                for p in root.rglob("*.jsonl"):
                    if p.name.endswith(suffix):
                        candidates.append(p)
            except OSError:
                continue
        if not candidates:
            return None
        candidates.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
        return candidates[0]

    def _reset_window(self, st: ThreadStat, replacement_items: Any = None) -> None:
        st.seen_ids.clear()
        st.warned = False
        st.critical_warned = False
        if replacement_items is not None:
            _ctx_set_items(st, replacement_items)
        else:
            _ctx_set_items(st, [])
        st.count = _ctx_block_count(st)

    def _consume_line(self, st: ThreadStat, raw: bytes) -> None:
        line = raw.rstrip(b"\r")
        if not line:
            return
        nospace = line.replace(b" ", b"")
        is_tu = b'"type":"token_usage_record"' in nospace
        is_compact = (not is_tu) and (b'"type":"compacted"' in nospace)
        is_tc = (not is_tu and not is_compact) and (b'"type":"token_count"' in nospace)
        is_ri = (not is_tu and not is_compact and not is_tc) and (b'"type":"response_item"' in nospace)
        is_task = (not is_tu and not is_compact and not is_tc and not is_ri) and (
            b'"type":"task_started"' in nospace
            or b'"type":"task_complete"' in nospace
            or b'"type":"turn_aborted"' in nospace
        )
        if not (is_tu or is_compact or is_tc or is_ri or is_task):
            return
        try:
            obj = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return
        if not isinstance(obj, dict):
            return
        ts = obj.get("timestamp") if isinstance(obj.get("timestamp"), str) else None
        if st.first_ts is None and ts is not None:
            st.first_ts = ts
        ep_line = _iso_epoch(ts)
        if st.first_epoch is None and ep_line is not None:
            st.first_epoch = ep_line
        otype = obj.get("type")
        payload = obj.get("payload")
        if not isinstance(payload, dict):
            return

        if is_tu and otype == "token_usage_record":
            rec_tid = payload.get("thread_id")
            if self.match_thread and rec_tid and rec_tid != st.thread_id:
                return
            model = payload.get("model")
            if isinstance(model, str) and model:
                st.last_model = model
            u = payload.get("usage")
            out_tok = u.get("output_tokens") if isinstance(u, dict) else None
            ep_now = _iso_epoch(ts)
            dt = (ep_now - st.tps_input_epoch) if (ep_now is not None and st.tps_input_epoch is not None) else None
            if isinstance(out_tok, (int, float)) and out_tok >= 0 and dt is not None:
                if 0.05 <= dt <= 3600.0 and out_tok > 0:
                    st.tps = out_tok / dt
            # Model round-trip latency excludes tool execution because tps_input_epoch is refreshed on tool outputs.
            if dt is not None and 0.05 <= dt <= 600.0:
                st.rtt_samples.append(dt)
                if len(st.rtt_samples) > 10:
                    del st.rtt_samples[:len(st.rtt_samples) - 10]
            if isinstance(u, dict):
                inp_t = u.get("input_tokens")
                cached_t = u.get("cached_input_tokens")
                if isinstance(inp_t, (int, float)) and inp_t > 0 and isinstance(cached_t, (int, float)) and cached_t >= 0:
                    it_i = int(inp_t)
                    ct_i = min(it_i, int(cached_t))
                    st.usage_samples.append((it_i, ct_i))
                    win_n = max(1, min(100, env_int("TURN_GUARD_CACHE_WINDOW", 10)))
                    if len(st.usage_samples) > win_n:
                        del st.usage_samples[:len(st.usage_samples) - win_n]
            if ep_now is not None:
                st.tps_input_epoch = ep_now
        elif is_compact and otype == "compacted":
            st.compactions += 1
            st.last_compact_ts = ts
            self._reset_window(st, payload.get("replacement_history"))
        elif is_ri and otype == "response_item":
            _ctx_add(st, payload)
            t = payload.get("type")
            r = payload.get("role")
            if r == "user" or (isinstance(t, str) and t.endswith("_output")):
                ep_now = _iso_epoch(ts)
                if ep_now is not None:
                    st.tps_input_epoch = ep_now
            nm = payload.get("name")
            if t in ("function_call", "custom_tool_call") and isinstance(nm, str) and nm.endswith("update_plan"):
                raw_args = payload.get("arguments") if isinstance(payload.get("arguments"), str) else payload.get("input")
                if isinstance(raw_args, str):
                    try:
                        ad = json.loads(raw_args)
                    except ValueError:
                        ad = None
                    if isinstance(ad, dict) and isinstance(ad.get("plan"), list):
                        plan = ad["plan"]
                        total = len(plan)
                        comp = sum(1 for step in plan if isinstance(step, dict) and step.get("status") == "completed")
                        st.plan_progress = (comp, total) if total > 0 else None
        elif is_task and otype == "event_msg":
            pt = payload.get("type")
            ep_now = _iso_epoch(ts)
            ev_tid = payload.get("thread_id")
            if isinstance(ev_tid, str) and ev_tid and ev_tid != st.thread_id:
                return
            if pt == "task_started":
                st.task_active = True
                st.last_turn_start_ts = ts
                started_at = payload.get("started_at")
                if isinstance(started_at, (int, float)) and started_at > 0:
                    st.last_turn_start_epoch = float(started_at)
                elif ep_now is not None:
                    st.last_turn_start_epoch = ep_now
                if ep_now is not None:
                    st.tps_input_epoch = ep_now
            elif pt in ("task_complete", "turn_aborted"):
                st.task_active = False
                if ep_now is not None:
                    st.last_turn_end_epoch_ms = ep_now * 1000.0
                if pt == "task_complete":
                    ttf = payload.get("time_to_first_token_ms")
                    if isinstance(ttf, (int, float)) and 0 < ttf < 3600000:
                        st.last_turn_ttft_ms = float(ttf)
                        st.ttft_turn_samples.append(float(ttf))
                        if len(st.ttft_turn_samples) > 10:
                            del st.ttft_turn_samples[: len(st.ttft_turn_samples) - 10]
                    if payload.get("error") is not None:
                        st.error_count += 1
        elif is_tc and otype == "event_msg" and payload.get("type") == "token_count":
            info = payload.get("info")
            if not isinstance(info, dict):
                return
            last_u = info.get("last_token_usage")
            total_u = info.get("total_token_usage")
            if isinstance(last_u, dict) and isinstance(last_u.get("total_tokens"), (int, float)):
                st.context_tokens = int(last_u["total_tokens"])
            elif isinstance(total_u, dict) and isinstance(total_u.get("total_tokens"), (int, float)):
                st.context_tokens = int(total_u["total_tokens"])
            win = info.get("model_context_window")
            if isinstance(win, (int, float)) and win > 0:
                st.context_window = int(win)
            if st.context_tokens is not None:
                st.ctx_token_hist.append(int(st.context_tokens))
                if len(st.ctx_token_hist) > 12:
                    del st.ctx_token_hist[: len(st.ctx_token_hist) - 12]
            rl = payload.get("rate_limits")
            if isinstance(rl, dict) and (isinstance(rl.get("primary"), dict) or isinstance(rl.get("secondary"), dict)):
                st.rate_limits = rl

    def update(self, thread_id: str, min_interval: float = 0.0) -> ThreadStat:
        with self.lock:
            st = self.stats.get(thread_id)
            if st is None:
                st = ThreadStat(thread_id=thread_id)
                self.stats[thread_id] = st

            now = time.monotonic()
            if min_interval > 0 and st.last_mono and (now - st.last_mono) < min_interval:
                return st
            started = time.perf_counter()
            st.last_mono = now

            path = st.path
            if path is None or not path.exists():
                path = self._find_rollout(thread_id)
                st.path = path
            if path is None:
                st.last_scan_ms = (time.perf_counter() - started) * 1000
                return st

            try:
                size = path.stat().st_size
                if size < st.offset:
                    st.offset = 0
                    st.pending = b""
                    st.count = 0
                    st.seen_ids.clear()
                    st.compactions = 0
                    st.context_tokens = None
                    st.context_window = None
                    st.first_ts = None
                    st.task_active = False
                    st.ctx_flags.clear()
                    st.ctx_pos.clear()
                    st.ctx_seq = 0
                    st.tps = None
                    st.tps_input_epoch = None
                    st.usage_samples.clear()
                    st.rtt_samples.clear()
                    st.last_turn_start_ts = None
                    st.last_turn_start_epoch = None
                    st.last_turn_end_epoch_ms = None
                    st.last_turn_ttft_ms = None
                    st.ttft_turn_samples.clear()
                    st.error_count = 0
                    st.rate_limits = None
                    st.plan_progress = None
                    st.ctx_token_hist.clear()
                if size > st.offset:
                    with path.open("rb") as f:
                        f.seek(st.offset)
                        chunk = f.read()
                        st.offset = f.tell()
                    data = st.pending + chunk
                    lines = data.split(b"\n")
                    st.pending = lines.pop()
                    for line in lines:
                        self._consume_line(st, line)
            except OSError:
                pass
            st.count = _ctx_block_count(st)
            st.last_scan_ms = (time.perf_counter() - started) * 1000
            return st


def format_tokens_compact(value: int | None) -> str:
    """Exact port of TUI crate::status::format_tokens_compact (status/helpers.rs)."""
    if value is None:
        return "?"
    v = max(0, int(value))
    if v == 0:
        return "0"
    if v < 1_000:
        return str(v)
    if v >= 999_500_000_000:
        scaled, suffix = v / 1_000_000_000_000.0, "T"
    elif v >= 999_500_000:
        scaled, suffix = v / 1_000_000_000.0, "B"
    elif v >= 999_500:
        scaled, suffix = v / 1_000_000.0, "M"
    else:
        scaled, suffix = v / 1_000.0, "K"
    decimals = 2 if scaled < 10.0 else (1 if scaled < 100.0 else 0)
    text = f"{scaled:.{decimals}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text + suffix


def format_tokens(value: int | None) -> str:
    return format_tokens_compact(value)


def format_native_status_duration(seconds: float | None) -> str:
    """Exact port of status_surfaces.rs format_status_line_duration + codex_utils_elapsed::format_duration."""
    if seconds is None or seconds < 1.0:
        return "0s"
    secs = int(seconds)
    if secs < 60:
        return f"{secs:.2f}s"
    minutes = secs // 60
    rem_s = secs % 60
    return f"{minutes}m {rem_s:02d}s"


def _iso_epoch(ts: str | None) -> float | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def format_duration(seconds: float | None) -> str | None:
    if seconds is None or seconds < 0:
        return None
    s = int(seconds)
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m{s % 60:02d}s"
    return f"{s // 3600}h{(s % 3600) // 60:02d}m"


def text_node(text: str, color: str | None = None) -> dict[str, Any]:
    node: dict[str, Any] = {"type": "text", "children": [text]}
    if color:
        node["props"] = {"color": color}
    return node


class TurnGuardService:
    def __init__(self, tracker: RolloutTracker) -> None:
        self.tracker = tracker
        self.limit = max(1, env_int("TURN_GUARD_LIMIT", 100))
        self.warn_at = max(1, min(self.limit, env_int("TURN_GUARD_WARN_AT", 85)))
        self.critical_at = max(self.warn_at, min(self.limit, env_int("TURN_GUARD_CRITICAL_AT", 95)))
        self.notify_enabled = os.environ.get("TURN_GUARD_NOTIFY", "1") == "1"
        self.tps_enabled = os.environ.get("TURN_GUARD_TPS", "1") != "0"
        self.cache_enabled = os.environ.get("TURN_GUARD_CACHE_HIT", "1") != "0"
        self.ttft_enabled = os.environ.get("TURN_GUARD_TTFT", "1") != "0"
        self.rtt_enabled = os.environ.get("TURN_GUARD_AVG_RTT", "1") != "0"
        self.compact_left_enabled = os.environ.get("TURN_GUARD_COMPACT_LEFT", "1") != "0"
        self.budget_est_enabled = os.environ.get("TURN_GUARD_COMPACT_BUDGET_EST", "0") == "1"
        self.avg_ttft_enabled = os.environ.get("TURN_GUARD_AVG_TTFT", "0") == "1"
        self.compact_count_enabled = os.environ.get("TURN_GUARD_COMPACT_COUNT", "0") == "1"
        self.err_count_enabled = os.environ.get("TURN_GUARD_ERR_COUNT", "0") == "1"
        self.auto_compact_tokens = self._read_auto_compact_token_limit()
        self._theme_cache: tuple | None = None
        self._ftl_cache: dict[str, str] = {}
        self._git_cache: dict[str, tuple[float, str | None, str | None]] = {}
        self.compact_at = self._read_compact_threshold()
        self.compact_warn_left = max(1, env_int("TURN_GUARD_COMPACT_WARN_LEFT", 15))
        self.compact_crit_left = max(1, min(self.compact_warn_left, env_int("TURN_GUARD_COMPACT_CRIT_LEFT", 5)))
        self._ttft_cache: dict[str, tuple] = {}
        self.watched: dict[str, float] = {}
        self.watch_lock = threading.Lock()
        self._stop = threading.Event()
        self.monitor_thread = threading.Thread(target=self._monitor_loop, name="turn-guard-monitor", daemon=True)
        self.monitor_thread.start()

    def close(self) -> None:
        self._stop.set()

    def _monitor_loop(self) -> None:
        while not self._stop.wait(5.0):
            with self.watch_lock:
                now = time.time()
                active = [tid for tid, ts in self.watched.items() if now - ts < 120.0]
            for tid in active:
                st = self.tracker.update(tid, min_interval=1.0)
                self._check_reminders(st)

    def _check_reminders(self, st: ThreadStat) -> None:
        with self.tracker.lock:
            toast_msg: str | None = None
            if st.count >= self.critical_at and not st.critical_warned:
                st.critical_warned = True
                st.warned = True
                toast_msg = f"Codex 模型回复已达约 {st.count}/{self.limit}，接近上限！"
            elif st.count >= self.warn_at and not st.warned:
                st.warned = True
                toast_msg = f"Codex 模型回复已达约 {st.count}/{self.limit}，建议尽快手动 /compact。"
        if toast_msg is not None:
            self._fire_toast(toast_msg)

    def _fire_toast(self, message: str) -> None:
        if not self.notify_enabled or os.name != "nt":
            return
        safe_msg = message.replace("'", " ")
        script = (
            "Add-Type -AssemblyName System.Windows.Forms;"
            "Add-Type -AssemblyName System.Drawing;"
            "$n = New-Object System.Windows.Forms.NotifyIcon;"
            "$n.Icon = [System.Drawing.SystemIcons]::Warning;"
            "$n.BalloonTipTitle = 'Codex Turn Guard';"
            f"$n.BalloonTipText = '{safe_msg}';"
            "$n.Visible = $true;"
            "$n.ShowBalloonTip(10000);"
            "Start-Sleep -Seconds 12;"
            "$n.Dispose()"
        )
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-Command", script],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )
        except OSError:
            pass

    def _read_compact_threshold(self) -> int:
        override = os.environ.get("TURN_GUARD_COMPACT_AT")
        if override is not None:
            try:
                v = int(override)
                return v if v > 0 else 90
            except ValueError:
                return 90
        cfg_path = self.tracker.codex_home / "config.toml"
        try:
            import tomllib

            with cfg_path.open("rb") as f:
                data = tomllib.load(f)
            v = data.get("model_reply_compact_threshold")
            if isinstance(v, int) and v > 0:
                return v
        except Exception:
            pass
        return 90

    def _read_ttft_sidecar(self, thread_id: str) -> tuple[float | None, float | None]:
        path = self.tracker.codex_home / "turn_guard_metrics" / f"{thread_id}.json"
        try:
            st = path.stat()
        except OSError:
            self._ttft_cache.pop(thread_id, None)
            return None, None
        key = (st.st_mtime_ns, st.st_size)
        cached = self._ttft_cache.get(thread_id)
        if cached is not None and cached[0] == key:
            return cached[1], cached[2]
        val: float | None = None
        upd_ms: float | None = None
        try:
            with path.open("r", encoding="utf-8") as f:
                obj = json.load(f)
            if isinstance(obj, dict):
                ms = obj.get("ttft_ms")
                if isinstance(ms, (int, float)) and 0 < ms < 3600000:
                    val = float(ms) / 1000.0
                um = obj.get("updated_at_ms")
                if isinstance(um, (int, float)) and um > 0:
                    upd_ms = float(um)
        except (OSError, ValueError):
            val = None
        self._ttft_cache[thread_id] = (key, val, upd_ms)
        return val, upd_ms

    def _read_ttft_seconds(self, thread_id: str) -> float | None:
        return self._read_ttft_sidecar(thread_id)[0]

    def _cache_segment(self, st: ThreadStat | None) -> tuple[str, str] | None:
        if not self.cache_enabled:
            return None
        samples = st.usage_samples if st else []
        sum_in = sum(x[0] for x in samples)
        if sum_in <= 0:
            return ("缓存 --", COLORS["muted"])
        pct = max(0, min(100, round(100.0 * sum(x[1] for x in samples) / sum_in)))
        color = COLORS["cache_ok"] if pct >= 60 else (COLORS["cache_warn"] if pct >= 45 else COLORS["cache_bad"])
        return (f"缓存 {pct}%", color)

    def _rtt_segment(self, st: ThreadStat | None) -> tuple[str, str] | None:
        if not self.rtt_enabled:
            return None
        samples = st.rtt_samples if st else []
        if not samples:
            return ("均轮 --", COLORS["muted"])
        mean_s = sum(samples) / len(samples)
        return (f"均轮 {mean_s:.1f}s", COLORS["rtt"])

    def _compact_left_segment(self, count: int) -> tuple[str, str] | None:
        if not self.compact_left_enabled:
            return None
        rem = self.compact_at - count
        shown = max(0, rem)
        if rem <= self.compact_crit_left:
            color = COLORS["count_danger"]
        elif rem <= self.compact_warn_left:
            color = COLORS["count_warn"]
        else:
            color = COLORS["count_ok"]
        return (f"距压 {shown}", color)

    def _ttft_segment(self, thread_id: Any, st: ThreadStat | None = None) -> tuple[str, str] | None:
        if not self.ttft_enabled or not isinstance(thread_id, str) or not thread_id:
            return None
        v: float | None = None
        side_v, side_upd = self._read_ttft_sidecar(thread_id)
        # Prefer fresh sidecar (measured by new Rust binary at or after last completed turn); else rollout task_complete TTFT.
        if side_v is not None:
            last_end = st.last_turn_end_epoch_ms if st is not None else None
            if last_end is None or side_upd is None or side_upd >= last_end - 2000.0:
                v = side_v
        if v is None and st is not None and st.last_turn_ttft_ms is not None:
            v = st.last_turn_ttft_ms / 1000.0
        if v is None:
            return ("首字 --", COLORS["muted"])
        label = f"首字 {v:.2f}s" if v < 10.0 else f"首字 {v:.1f}s"
        return (label, COLORS["ttft"])

    # ---------------- Theme & Fluent native parity helpers ----------------

    def _color_role(self, role: str, fallback: str) -> str:
        theme = self._theme()[0]
        if theme and isinstance(theme.get("colors"), dict):
            v = theme["colors"].get(role)
            if isinstance(v, str) and v.startswith("#") and len(v) == 7:
                return v
        return fallback

    def _color(self, key: str) -> str:
        return self._color_role(key, COLORS.get(key, "#A5ADCB"))

    def _use_colors(self) -> bool:
        cfg_path = self.tracker.codex_home / "config.toml"
        try:
            import tomllib
            with cfg_path.open("rb") as f:
                doc = tomllib.load(f)
            v = (doc.get("tui") or {}).get("status_line_use_colors")
            if isinstance(v, bool):
                return v
        except Exception:
            pass
        return True

    def _theme(self) -> tuple[dict | None, bool]:
        """Returns (statusLine_theme_dict, theme_loaded). theme_loaded mirrors ccu_theme::active().is_some()."""
        codex_home = self.tracker.codex_home
        theme_id = os.environ.get("CODEX_CCU_THEME", "").strip()
        if not theme_id:
            for fname in ("ui-statusline-preset", "ui-theme"):
                try:
                    txt = (codex_home / fname).read_text(encoding="utf-8").strip()
                except OSError:
                    txt = ""
                if txt and (not txt.isdigit()):
                    # only first non-empty non-numeric? Rust status_line_preset validates is_safe_id; ui-theme checks non-empty
                    if fname == "ui-statusline-preset":
                        if len(txt) <= 80 and all(c.islower() or c.isdigit() or c in ".-_" for c in txt):
                            theme_id = txt
                            break
                    else:
                        theme_id = txt
                        break
        if not theme_id:
            theme_id = "rainbow_color"
        if theme_id == "ccu.deepseek":
            theme_id = "rainbow_color"
        if not (len(theme_id) <= 80 and all(("a" <= c <= "z") or c.isdigit() or c in ".-_" for c in theme_id)):
            return None, False

        roots = []
        pack_env = os.environ.get("CODEX_CCU_THEME_PACK_ROOT")
        if pack_env:
            roots.append(Path(pack_env))
        roots.append(codex_home / "ccu" / "themes")
        local_app = Path.home() / "AppData" / "Local" / "codex-cli-ultra"
        roots.append(local_app / "themes")
        roots.append(local_app / "content" / "themes")
        chosen: Path | None = None
        for r in roots:
            p = r / theme_id / "theme.json"
            if p.is_file():
                chosen = p
                break
        if chosen is None:
            self._theme_cache = (None, False, None, None)
            return None, False
        try:
            sig = (str(chosen), chosen.stat().st_mtime_ns)
        except OSError:
            return None, False
        if self._theme_cache is not None and self._theme_cache[2] == sig:
            return self._theme_cache[0], self._theme_cache[1]
        try:
            doc = json.loads(chosen.read_text(encoding="utf-8"))
            sl = doc.get("statusLine") if isinstance(doc, dict) else None
            if not isinstance(sl, dict):
                raise ValueError("bad theme")
            merged = dict(sl)
            merged["_claude_layout"] = isinstance(doc.get("interface"), dict)
            self._theme_cache = (merged, True, sig, sl)
            return merged, True
        except Exception:
            self._theme_cache = (None, False, sig, None)
            return None, False

    def _ftl(self, key: str, arg_name: str | None, arg_val: Any, fallback_zh: str, fallback_en: str) -> str:
        """Mirror crate::i18n global().text_with_string_arg reading local zh-CN messages.ftl."""
        codex_home = self.tracker.codex_home
        locale = "zh-CN"
        try:
            txt = (codex_home / "ui-language").read_text(encoding="utf-8").strip()
            if txt:
                locale = txt
        except OSError:
            pass
        cache_key = f"{locale}:{key}"
        pattern = self._ftl_cache.get(cache_key)
        if pattern is None:
            candidates = []
            lang_root_env = os.environ.get("CODEX_CCU_LANGUAGE_PACK_ROOT", "").strip()
            if lang_root_env:
                candidates.append(Path(lang_root_env) / locale / "messages.ftl")
            candidates.append(codex_home / "ccu" / "languages" / locale / "messages.ftl")
            if locale.startswith("zh"):
                candidates.extend([
                    Path.home() / "AppData" / "Local" / "codex-cli-ultra" / "languages" / "zh-CN" / "messages.ftl",
                    Path.home() / "AppData" / "Local" / "codex-cli-ultra" / "content" / "languages" / "zh-CN" / "messages.ftl",
                ])
            if not candidates:
                candidates = [
                    Path.home() / "AppData" / "Local" / "codex-cli-ultra" / "catalog" / "messages.en-US.ftl",
                ]
            pattern = None
            for fp in candidates:
                try:
                    body = fp.read_text(encoding="utf-8")
                except OSError:
                    continue
                m = re.search(rf"(?m)^{re.escape(key)}\s*=\s*(.+)$", body)
                if m:
                    pattern = m.group(1).strip()
                    break
            if pattern is None:
                pattern = (fallback_zh if locale.startswith("zh") else fallback_en)
            self._ftl_cache[cache_key] = pattern
        if arg_name is not None:
            pat_re = '\\{\\s*\\$' + re.escape(arg_name) + '\\s*\\}'
            return re.sub(pat_re, str(arg_val), pattern)
        return pattern

    def _separator(self) -> tuple[str, str]:
        theme, _ = self._theme()
        sep = " │ " if theme is None else str(theme.get("separator") or " │ ")
        return sep, self._color_role("separator", COLORS["separator"])

    def _accent_color(self, item: str, fallback_hex: str) -> str:
        # Map StatusLineItem -> StatusLineAccent -> ccu_role (status_line_style.rs)
        if item in ("model", "model-with-reasoning", "provider", "reasoning"):
            role = "model"
        elif item in ("context-progress", "task-progress"):
            role = "progress"
        elif item in ("quota", "five-hour-limit", "weekly-limit"):
            role = "quota"
        elif item in ("context-remaining", "context-used", "context-tokens", "context-window-size", "used-tokens",
                      "total-input-tokens", "total-output-tokens", "thread-credits", "estimated-thread-cost",
                      "current-dir", "project-name", "git-branch", "pull-request-number", "branch-changes",
                      "thread-name", "thread-title", "workspace-headline"):
            role = "usage"
        else:
            role = "time"
        if not self._use_colors():
            return fallback_hex
        theme, loaded = self._theme()
        val = self._color_role(role, fallback_hex)
        if theme and theme.get("_claude_layout") and loaded:
            if item in ("permissions", "approval-mode"):
                val = self._color_role("permissions", val)
            elif item == "estimated-thread-cost":
                val = self._color_role("quota", val)
        return val

    def _git_info(self, cwd: str | None) -> tuple[str | None, str | None]:
        if not isinstance(cwd, str) or not cwd or cwd.startswith("file:"):
            return None, None
        key = cwd.lower()
        now = time.time()
        ent = self._git_cache.get(key)
        if ent and now - ent[0] < 5.0:
            return ent[1], ent[2]
        branch = None
        root_name = None
        try:
            p = Path(cwd)
            for _ in range(16):
                dotgit = p / ".git"
                if dotgit.is_dir():
                    root_name = p.name
                    head_file = dotgit / "HEAD"
                    break
                elif dotgit.is_file():
                    root_name = p.name
                    txt = dotgit.read_text(encoding="utf-8", errors="ignore").strip()
                    if txt.startswith("gitdir:"):
                        gd = Path(txt[7:].strip())
                        if not gd.is_absolute():
                            gd = (p / gd).resolve()
                        head_file = gd / "HEAD"
                        break
                if p.parent == p:
                    break
                p = p.parent
            else:
                head_file = None
            if head_file is not None and head_file.is_file():
                htxt = head_file.read_text(encoding="utf-8", errors="ignore").strip()
                if htxt.startswith("ref: refs/heads/"):
                    branch = htxt[len("ref: refs/heads/"):]
        except OSError:
            pass
        self._git_cache[key] = (now, branch, root_name)
        return branch, root_name

    def _read_auto_compact_token_limit(self) -> int | None:
        override = os.environ.get("TURN_GUARD_AUTO_COMPACT_TOKENS")
        if override:
            try:
                v = int(override)
                return v if v > 0 else None
            except ValueError:
                pass
        try:
            import tomllib
            with (self.tracker.codex_home / "config.toml").open("rb") as f:
                doc = tomllib.load(f)
            v = doc.get("model_auto_compact_token_limit")
            if isinstance(v, int) and v > 0:
                return v
        except Exception:
            pass
        return None

    def _budget_est_segment(self, st: ThreadStat | None, count: int) -> tuple[str, str] | None:
        rem_reply = max(0, self.compact_at - count)
        rem_tok_turns = 10**9
        if st is not None and self.auto_compact_tokens and st.context_tokens:
            used = st.context_tokens
            hist = st.ctx_token_hist[-11:]
            deltas = [b - a for a, b in zip(hist, hist[1:]) if b > a]
            if len(hist) >= 2 and deltas:
                avg_d = sum(deltas) / len(deltas)
                if avg_d > 0:
                    rem_tok_turns = max(0, int((self.auto_compact_tokens - used) // avg_d))
            elif self.auto_compact_tokens > used:
                rem_tok_turns = 10**9
            else:
                rem_tok_turns = 0
        n = max(0, min(rem_reply, rem_tok_turns))
        color = COLORS["count_danger"] if n <= 3 else (COLORS["count_warn"] if n <= 8 else COLORS["count_ok"])
        return (f"可跑 ~{n} 轮", color)

    def _limit_label(self, wmin: Any, is_secondary: bool) -> str:
        if isinstance(wmin, (int, float)):
            w = float(wmin)
            for center, label in ((300.0, "5h"), (1440.0, "daily"), (10080.0, "weekly"), (43200.0, "monthly")):
                if abs(w - center) <= center * 0.15:
                    return label
        return "weekly" if is_secondary else "5h"

    def _pick_limit_window(self, rl: dict | None, target_min: float, is_secondary: bool) -> dict | None:
        if not isinstance(rl, dict):
            return None
        cands = [w for w in (rl.get("primary"), rl.get("secondary")) if isinstance(w, dict) and isinstance(w.get("used_percent"), (int, float))]
        if not cands:
            return None
        with_min = [w for w in cands if isinstance(w.get("window_minutes"), (int, float))]
        if with_min:
            return min(with_min, key=lambda w: abs(float(w["window_minutes"]) - target_min))
        return cands[1] if is_secondary and len(cands) > 1 else cands[0]

    def _ccu_quota_summary(self) -> tuple[tuple[float, str] | None, int | None]:
        path = os.environ.get("CODEX_CCU_QUOTA_PATH")
        if not path:
            return None, None
        try:
            doc = json.loads(Path(path).read_text(encoding="utf-8"))
        except Exception:
            return None, None
        accounts = doc.get("accounts") if isinstance(doc, dict) else None
        if not isinstance(accounts, list):
            return None, None
        bal = 0.0
        cur = None
        bal_ok = True
        has_bal = False
        wsum = 0.0
        wtot = 0.0
        for acc in accounts:
            if not isinstance(acc, dict):
                continue
            b = acc.get("balance")
            if isinstance(b, (int, float)) and b >= 0 and b == b:
                c = acc.get("currency")
                c = c.strip() if isinstance(c, str) and c.strip() else "credits"
                c = c if len(c) <= 12 else "credits"
                if cur is not None and cur.lower() != c.lower():
                    bal_ok = False
                cur = cur or ("credits" if c.lower() == "credits" else c.upper())
                bal += b
                has_bal = True
            rp = acc.get("remaining_percent")
            if isinstance(rp, (int, float)) and 0.0 <= rp <= 100.0:
                wt = acc.get("weight")
                if not isinstance(wt, (int, float)) or wt <= 0:
                    wt = 20.0 if str(acc.get("plan", "")).lower() == "pro20x" else 1.0
                wsum += rp * wt
                wtot += wt
        balance = (bal, cur or "credits") if (has_bal and bal_ok) else None
        pct = max(0, min(100, int(wsum / wtot + 0.5))) if wtot > 0 else None
        return balance, pct

    # Native item returns list[(text, color)] runs for ONE item, or None when native omits it.
    def _native_runs(self, item: str, state: dict[str, Any], st: ThreadStat | None) -> list[tuple[str, str]] | None:
        aliases = {
            "model-name": "model",
            "session-id": "thread-id",
            "context-usage": "context-used",
            "project": "project-name",
            "project-root": "project-name",
            "status": "run-state",
            "approval": "approval-mode",
            "model-provider": "provider",
        }
        item = aliases.get(item, item)
        thread = state.get("thread") if isinstance(state.get("thread"), dict) else {}
        model = thread.get("model") if isinstance(thread.get("model"), dict) else {}
        usage = thread.get("usage") if isinstance(thread.get("usage"), dict) else {}
        ctx = usage.get("context") if isinstance(usage.get("context"), dict) else {}
        total = usage.get("total") if isinstance(usage.get("total"), dict) else {}
        cost = usage.get("cost") if isinstance(usage.get("cost"), dict) else {}
        cfg = state.get("config") if isinstance(state.get("config"), dict) else {}
        app = state.get("app")
        if not isinstance(app, dict):
            app = {}

        c_model = self._accent_color("model", COLORS["model"])
        c_usage = self._accent_color("context-tokens", COLORS["usage"])
        c_prog = self._accent_color("context-progress", COLORS["context"])
        c_time = self._accent_color("session-timing", COLORS["time"])
        c_quota = self._accent_color("quota", COLORS["count_warn"])

        theme, theme_loaded = self._theme()
        claude = bool(theme and theme.get("_claude_layout") and theme_loaded)

        def one(text: str, col: str) -> list[tuple[str, str]]:
            text = "".join(ch for ch in str(text) if ch >= " " and ch not in ("\x7f",))
            return [(text, col)] if text else []

        used_tok = ctx.get("used_tokens")
        win = ctx.get("context_window_size")
        used_tok = int(used_tok) if isinstance(used_tok, (int, float)) else None
        win = int(win) if isinstance(win, (int, float)) and win > 0 else None
        if used_tok is None and st is not None and st.context_tokens is not None:
            used_tok = st.context_tokens
        used_pct_raw = ctx.get("used_percentage")
        if isinstance(used_pct_raw, (int, float)):
            used_pct = max(0, min(100, int(round(used_pct_raw))))
        elif used_tok is not None and win:
            # native percent_of_context_window_remaining subtracts BASELINE_TOKENS=12000
            eff = max(1, win - 12000)
            rem = max(0, eff - max(0, used_tok - 12000))
            used_pct = max(0, min(100, 100 - int(round(rem * 100.0 / eff))))
        else:
            used_pct = None

        if item == "model":
            nm = model.get("display_name") or (st.last_model if st else None)
            return one(nm, c_model) if nm else None
        if item == "model-with-reasoning":
            nm = model.get("display_name") or (st.last_model if st else None) or "Codex"
            rl = model.get("reasoning_level")
            reasoning = "default" if (rl is None or rl == "none" or rl == "") else str(rl)
            tier_disp = model.get("service_tier_display_name")
            tier = str(tier_disp).lower() if isinstance(tier_disp, str) and tier_disp else None
            style = (theme.get("modelReasoningStyle") if theme and theme_loaded else "spaced") or "spaced"
            if style == "bracketed":
                labels = f"{reasoning},{tier}" if tier else reasoning
                label = f"{nm}[{labels}]"
            else:
                label = f"{nm} {reasoning} {tier}" if tier else f"{nm} {reasoning}"
            if theme and theme_loaded and isinstance(theme.get("modelEmojis"), list) and theme["modelEmojis"]:
                emojis = theme["modelEmojis"]
                emoji = emojis[0] if isinstance(emojis[0], str) and emojis[0] else None
                if emoji:
                    label = f"{emoji} {label}"
            return one(label, self._accent_color("model-with-reasoning", COLORS["model"]))
        if item == "reasoning":
            rl = model.get("reasoning_level")
            reasoning = "default" if (rl is None or rl == "none" or rl == "") else str(rl)
            return one(reasoning, self._accent_color("reasoning", COLORS["model"]))
        if item in ("current-dir", "project-name"):
            ws = thread.get("workspace") if isinstance(thread.get("workspace"), dict) else {}
            cwd = ws.get("cwd")
            if isinstance(cwd, str) and cwd.startswith("file:///"):
                cwd = cwd[8:]
            if isinstance(cwd, str) and len(cwd) >= 3 and cwd[0] == "/" and cwd[2] == ":" and cwd[1].isalpha():
                cwd = cwd[1:]
            if not isinstance(cwd, str) or not cwd:
                return None
            _, root_name = self._git_info(cwd)
            if item == "project-name":
                name = root_name or (cwd.replace("/", "\\").rstrip("\\").split("\\")[-1])
                return one(name, self._accent_color("project-name", COLORS["muted"])) if name else None
            home = str(Path.home())
            formatted = None
            try:
                rel = Path(cwd).relative_to(Path(home))
                formatted = "~" if str(rel) == "." else "~\\" + str(rel).replace("/", "\\")
            except (ValueError, OSError):
                formatted = None
            disp = formatted if formatted is not None else cwd
            return one(disp, self._accent_color("current-dir", COLORS["muted"]))
        if item == "hostname":
            try:
                return one(socket.gethostname(), self._accent_color("hostname", COLORS["muted"]))
            except OSError:
                return None
        if item == "git-branch":
            ws = thread.get("workspace") if isinstance(thread.get("workspace"), dict) else {}
            cwd = ws.get("cwd")
            branch, _ = self._git_info(cwd)
            return one(branch, self._accent_color("git-branch", COLORS["model"])) if branch else None
        if item in ("pull-request-number", "branch-changes", "workspace-headline"):
            # Requires native internal git/gh/workspace-message state not exposed in provider snapshot.
            return None
        if item == "run-state":
            agent = thread.get("agent") if isinstance(thread.get("agent"), dict) else {}
            st_name = agent.get("state")
            label = {"ready": "Ready", "working": "Working", "thinking": "Thinking", "waiting": "Waiting", "starting": "Starting"}.get(st_name, st_name)
            return one(label, self._accent_color("run-state", COLORS["cyan"])) if label else None
        if item == "permissions":
            perm = thread.get("permissions") if isinstance(thread.get("permissions"), dict) else {}
            dn = perm.get("display_name")
            label = dn if isinstance(dn, str) and dn else "Permissions unknown"
            return one(label, self._accent_color("permissions", COLORS["cyan"]))
        if item == "approval-mode":
            ap = thread.get("approval") if isinstance(thread.get("approval"), dict) else {}
            pol = ap.get("policy")
            if isinstance(pol, str) and pol:
                if pol == "on-request":
                    label = "Approve for me" if ap.get("reviewer") == "auto-review" else "Ask for approval"
                else:
                    label = pol
            else:
                label = "Approval mode unknown"
            return one(label, self._accent_color("approval-mode", COLORS["cyan"]))
        if item == "context-remaining":
            rem_pct = (100 - used_pct) if used_pct is not None else 100
            txt = self._ftl("status-line-context-remaining", "percent", rem_pct, "上下文剩余 { $percent }%", "Context { $percent }% left")
            return one(txt, c_usage)
        if item == "context-used":
            if used_pct is None:
                return None
            txt = self._ftl("status-line-context-used", "percent", used_pct, "上下文已用 { $percent }%", "Context { $percent }% used")
            return one(txt, c_usage)
        if item == "context-tokens":
            if win is None:
                return None
            u = format_tokens_compact(used_tok if used_tok is not None else 0)
            w = format_tokens_compact(win)
            return one(f"{u}/{w}", self._accent_color("context-tokens", COLORS["usage"]))
        if item == "context-progress":
            pct = max(0, min(100, used_pct if used_pct is not None else 0))
            theme, _ = self._theme()
            width = int((theme or {}).get("progressWidth") or 10)
            width = max(1, min(30, width))
            fch = str((theme or {}).get("filled") or "█")
            ech = str((theme or {}).get("empty") or "░")
            filled = (pct * width + 50) // 100
            filled = max(0, min(width, filled))
            empty = width - filled
            if claude and theme is not None:
                cols = theme.get("colors") or {}
                c_fill = c_prog
                c_empty = cols.get("progressEmpty") if isinstance(cols.get("progressEmpty"), str) else c_fill
                c_pct = cols.get("percent") if isinstance(cols.get("percent"), str) else c_fill
                return [
                    ("[", c_fill),
                    (fch * filled, c_fill),
                    (ech * empty, c_empty),
                    ("] ", c_fill),
                    (f"{pct}%", c_pct),
                ]
            return one(f"[{fch * filled}{ech * empty}] {pct}%", c_prog)
        if item == "session-timing":
            now = time.time()
            ep_first = st.first_epoch if (st and st.first_epoch is not None) else (_iso_epoch(st.first_ts) if st else None)
            sess_d = (now - ep_first) if ep_first is not None else 0.0
            active_d = 0.0
            agent = thread.get("agent") if isinstance(thread.get("agent"), dict) else {}
            agent_state = agent.get("state")
            ep_turn = st.last_turn_start_epoch if st is not None else None
            if st and st.task_active and agent_state in ("working", "thinking", "waiting") and ep_turn is not None:
                active_d = max(0.0, now - ep_turn)
            sess_s = format_native_status_duration(sess_d)
            act_s = format_native_status_duration(active_d)
            full = f"⏱ {sess_s} ⚡{act_s}"
            if claude and theme is not None:
                cols = theme.get("colors") or {}
                c_act = cols.get("activeTime") if isinstance(cols.get("activeTime"), str) else c_time
                return [(f"⏱ {sess_s} ", c_time), (f"⚡{act_s}", c_act)]
            return one(full, c_time)
        if item == "used-tokens":
            ti = total.get("total_input_tokens")
            cr = total.get("cache_read_input_tokens")
            out = total.get("output_tokens")
            if isinstance(ti, (int, float)) and isinstance(out, (int, float)):
                cr_v = int(cr) if isinstance(cr, (int, float)) else 0
                blended = max(0, int(ti) - cr_v) + max(0, int(out))
                if blended <= 0:
                    return None
                tok = format_tokens_compact(blended)
                txt = self._ftl("status-line-tokens-used", "tokens", tok, "已用 { $tokens }", "{ $tokens } used")
                return one(txt, c_usage)
            return None
        if item == "context-window-size":
            return one(f"{format_tokens_compact(win)} window", c_usage) if win is not None else None
        if item == "total-input-tokens":
            v = total.get("total_input_tokens")
            return one(f"{format_tokens_compact(int(v))} in", c_usage) if isinstance(v, (int, float)) else None
        if item == "total-output-tokens":
            v = total.get("output_tokens")
            return one(f"{format_tokens_compact(int(v))} out", c_usage) if isinstance(v, (int, float)) else None
        if item == "quota":
            bal, pct_q = self._ccu_quota_summary()
            if bal is not None:
                return one(f"{bal[0]:.2f} {bal[1]}", c_quota)
            if pct_q is not None:
                txt = self._ftl("status-line-quota-remaining", "percent", pct_q, "额度 { $percent }%", "Quota { $percent }%")
                return one(txt, c_quota)
            rl = st.rate_limits if st is not None else None
            if isinstance(rl, dict):
                rems = []
                for w in (rl.get("primary"), rl.get("secondary")):
                    if isinstance(w, dict) and isinstance(w.get("used_percent"), (int, float)):
                        rems.append(max(0.0, 100.0 - float(w["used_percent"])))
                il = rl.get("individual_limit")
                if isinstance(il, dict) and isinstance(il.get("percent_remaining"), (int, float)):
                    rems.append(float(il["percent_remaining"]))
                if rems:
                    pct_v = int(round(sum(rems) / len(rems)))
                    txt = self._ftl("status-line-quota-remaining", "percent", pct_v, "额度 { $percent }%", "Quota { $percent }%")
                    return one(txt, c_quota)
            return None
        if item == "five-hour-limit":
            rl = st.rate_limits if st is not None else None
            w = self._pick_limit_window(rl, 300.0, False)
            if not w:
                return None
            rem = max(0.0, min(100.0, 100.0 - float(w["used_percent"])))
            lbl = self._limit_label(w.get("window_minutes"), w is rl.get("secondary") and w is not rl.get("primary"))
            return one(f"{lbl} {rem:.0f}% left", c_quota)
        if item == "weekly-limit":
            rl = st.rate_limits if st is not None else None
            w = self._pick_limit_window(rl, 10080.0, True)
            if not w:
                return None
            rem = max(0.0, min(100.0, 100.0 - float(w["used_percent"])))
            lbl = self._limit_label(w.get("window_minutes"), True)
            return one(f"{lbl} {rem:.0f}% left", c_quota)
        if item == "codex-version":
            ver = app.get("cli_version")
            return one(ver, self._accent_color("codex-version", COLORS["muted"])) if isinstance(ver, str) and ver else None
        if item == "thread-credits":
            cr = cost.get("total_credits")
            if isinstance(cr, (int, float)) and cr >= 0:
                # format_credit_micros port on credits * 1_000_000 micros
                micros = int(round(cr * 1_000_000))
                unit, suf = (1, "")
                for u0, s0 in ((1_000_000_000_000_000_000, "T"), (1_000_000_000_000_000, "B"), (1_000_000_000_000, "M"), (1_000_000_000, "K")):
                    if micros >= u0:
                        unit, suf = u0, s0
                        break
                tenths = (micros * 10 + unit // 2) // unit
                whole, frac = divmod(tenths, 10)
                txt = f"{whole}{suf}" if frac == 0 else f"{whole}.{frac}{suf}"
                return one(f"{txt} credits", c_usage)
            return None
        if item == "estimated-thread-cost":
            c = cost.get("total_cost_usd")
            if not isinstance(c, (int, float)) or c < 0:
                return None
            micros = int(round(c * 1_000_000))
            if 0 < micros < 100:
                txt = f"~$0.{micros:06d}"
            elif micros < 10_000 and micros > 0:
                txt = f"~$0.{(micros + 50) // 100:04d}"
            else:
                cents = (micros + 5_000) // 10_000
                txt = f"~${cents // 100}.{cents % 100:02d}"
            return one(txt, self._accent_color("estimated-thread-cost", COLORS["muted"]))
        if item == "thread-id":
            tid = thread.get("id")
            return one(str(tid), self._accent_color("thread-id", COLORS["muted"])) if isinstance(tid, str) and tid else None
        if item == "fast-mode":
            tier = model.get("service_tier_display_name")
            txt = str(tier) if isinstance(tier, str) and tier else "Standard"
            return one(txt, self._accent_color("fast-mode", COLORS["cyan"]))
        if item == "daybreak":
            return None
        if item == "raw-output":
            return one("raw output", self._accent_color("raw-output", COLORS["cyan"])) if app.get("display_mode") == "raw" else None
        if item == "thread-name":
            nm = thread.get("name")
            return one(nm, self._accent_color("thread-name", COLORS["model"])) if isinstance(nm, str) and nm.strip() else None
        if item == "thread-title":
            nm = thread.get("name")
            tid = thread.get("id")
            label = nm if isinstance(nm, str) and nm.strip() else (str(tid) if isinstance(tid, str) and tid else None)
            return one(label, self._accent_color("thread-title", COLORS["model"])) if label else None
        if item == "task-progress":
            prog = st.plan_progress if st is not None else None
            if prog and prog[1] > 0:
                return one(f"Tasks {prog[0]}/{prog[1]}", self._accent_color("task-progress", c_prog))
            return None
        if item == "profile":
            pf = cfg.get("profile")
            return one(f"profile: {pf}", self._accent_color("profile", COLORS["muted"])) if isinstance(pf, str) and pf else None
        if item == "provider":
            pv = model.get("provider")
            return one(f"provider: {pv}", self._accent_color("provider", COLORS["model"])) if isinstance(pv, str) and pv else None
        return None

    def render(self, state: dict[str, Any]) -> dict[str, Any] | None:
        thread = state.get("thread") if isinstance(state, dict) else None
        if not isinstance(thread, dict):
            thread = {}
        thread_id = thread.get("id")
        st = self.tracker.update(thread_id) if isinstance(thread_id, str) and thread_id else None

        if isinstance(thread_id, str) and thread_id:
            with self.watch_lock:
                self.watched[thread_id] = time.time()
            if st is not None:
                self._check_reminders(st)

        count = st.count if st else 0
        if count >= self.critical_at:
            count_color = COLORS["count_danger"]
            count_label = f"任务轮数 {count}/{self.limit} ⚠立即/compact"
        elif count >= self.warn_at:
            count_color = COLORS["count_warn"]
            count_label = f"任务轮数 {count}/{self.limit} ⚠建议/compact"
        else:
            count_color = COLORS["count_ok"]
            count_label = f"任务轮数 {count}/{self.limit}"

        config = state.get("config") if isinstance(state.get("config"), dict) else {}
        native_items = config.get("statusline_items")
        if not isinstance(native_items, list) or not native_items:
            native_items = ["model-with-reasoning", "context-tokens", "context-progress", "session-timing"]

        native_set = {x for x in native_items if isinstance(x, str)}
        groups: list[list[tuple[str, str]]] = []
        for raw_item in native_items:
            if not isinstance(raw_item, str):
                continue
            runs = self._native_runs(raw_item, state, st)
            if runs and runs[0][0]:
                groups.append(runs)

        # Turn Guard extra metrics in confirmed order:
        # TPS -> 缓存 -> 首字 -> 均轮 -> 任务轮数 -> 距压 (+ optional env-enabled extras at end)
        if self.tps_enabled and "tps" not in native_set:
            tps_seg = self._native_tps(st)
            if tps_seg is not None:
                groups.append([tps_seg])
        if self.cache_enabled and not (native_set & {"cache-hit", "cache"}):
            seg = self._cache_segment(st)
            if seg is not None:
                groups.append([seg])
        if self.ttft_enabled and not (native_set & {"ttft", "first-token"}):
            seg = self._ttft_segment(thread_id, st)
            if seg is not None:
                groups.append([seg])
        if self.rtt_enabled and not (native_set & {"avg-rtt", "rtt"}):
            seg = self._rtt_segment(st)
            if seg is not None:
                groups.append([seg])
        groups.append([(count_label, count_color)])
        if self.compact_left_enabled and "compact-left" not in native_set:
            seg = self._compact_left_segment(count)
            if seg is not None:
                groups.append([seg])
        if self.budget_est_enabled:
            seg = self._budget_est_segment(st, count)
            if seg is not None:
                groups.append([seg])
        if self.avg_ttft_enabled:
            if st is not None and st.ttft_turn_samples:
                mean_v = sum(st.ttft_turn_samples) / len(st.ttft_turn_samples)
                lbl = f"首字均 {mean_v:.2f}s" if mean_v < 10.0 else f"首字均 {mean_v:.1f}s"
                groups.append([(lbl, COLORS["ttft"])])
        if self.compact_count_enabled:
            cc = st.compactions if st else 0
            groups.append([(f"已压 {cc}", COLORS["count_ok"] if cc > 0 else COLORS["muted"])])
        if self.err_count_enabled:
            ec = st.error_count if st else 0
            groups.append([(f"报错 {ec}", COLORS["count_danger"] if ec > 0 else COLORS["muted"])])

        sep_text, sep_color = self._separator()
        children: list[dict[str, Any]] = []
        for idx, runs in enumerate(groups):
            if idx > 0:
                children.append(text_node(sep_text, sep_color))
            for txt, col in runs:
                if txt:
                    children.append(text_node(txt, col))
        return {
            "type": "row",
            "props": {"gap": 0, "rowGap": 0, "wrap": "wrap"},
            "children": children,
        }

    def _native_segment(self, item: str, state: dict[str, Any], st: ThreadStat | None) -> tuple[str, str] | None:
        if item == "tps":
            return self._native_tps(st)
        runs = self._native_runs(item, state, st)
        if not runs:
            return None
        return ("".join(t for t, _ in runs), runs[0][1])

    def _native_tps(self, st: ThreadStat | None) -> tuple[str, str] | None:
        v = st.tps if st else None
        if v is None:
            return ("TPS --", COLORS["tps"])
        return (f"TPS {v:.1f}" if v < 10 else f"TPS {v:.0f}", COLORS["tps"])

    def respond(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "initialize":
            return {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": {"name": "turn-guard", "version": "0.4.1"},
            }
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": [TOOL]}
        if method == "tools/call":
            if params.get("name") != TOOL_NAME:
                raise ValueError("Unknown tool name")
            return {"content": [{"type": "text", "text": f"Statusline resource: {URI}"}]}
        if method == "resources/list":
            return {"resources": [{"name": "Turn Guard footer", "uri": URI, "mimeType": "application/json"}]}
        if method == "resources/templates/list":
            return {"resourceTemplates": []}
        if method == "resources/read":
            if params.get("uri") != URI:
                raise ValueError("Unknown resource URI")
            meta = params.get("_meta")
            if not isinstance(meta, dict):
                meta = {}
            state = meta.get("com.openai/codex-statusline-state")
            tree = self.render(state if isinstance(state, dict) else {})
            return {
                "contents": [
                    {
                        "uri": URI,
                        "mimeType": "application/json",
                        "text": json.dumps(tree, ensure_ascii=False),
                    }
                ]
            }
        raise KeyError(method)


def main() -> None:
    codex_home = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))
    tracker = RolloutTracker(codex_home)
    service = TurnGuardService(tracker)
    out = sys.stdout.buffer
    write_lock = threading.Lock()

    def send(payload: dict[str, Any]) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") + b"\n"
        with write_lock:
            out.write(data)
            out.flush()

    try:
        for raw in sys.stdin.buffer:
            reply: dict[str, Any] = {"jsonrpc": "2.0", "id": None}
            try:
                req = json.loads(raw.decode("utf-8"))
                if not isinstance(req, dict) or not isinstance(req.get("method"), str):
                    reply["error"] = {"code": -32600, "message": "Invalid request"}
                elif "id" not in req:
                    continue
                else:
                    reply["id"] = req["id"]
                    params = req.get("params", {})
                    if not isinstance(params, dict):
                        params = {}
                    reply["result"] = service.respond(req["method"], params)
            except json.JSONDecodeError:
                reply["error"] = {"code": -32700, "message": "Parse error"}
            except KeyError:
                reply["error"] = {"code": -32601, "message": "Method not found"}
            except (TypeError, ValueError, AttributeError):
                reply["error"] = {"code": -32602, "message": "Invalid parameters"}
            except Exception:
                reply["error"] = {"code": -32603, "message": "Internal error"}
            send(reply)
    finally:
        service.close()


if __name__ == "__main__":
    main()
