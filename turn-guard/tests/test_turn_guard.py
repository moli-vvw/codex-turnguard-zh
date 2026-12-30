import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SERVER_PATH = ROOT / "plugins" / "turn-guard" / "mcp" / "statusline_server.py"
SCRATCH_TMP = Path(os.environ.get("TURN_GUARD_TEST_TMP", str(ROOT / "tests" / ".tmp")))

spec = importlib.util.spec_from_file_location("turn_guard_server", SERVER_PATH)
mod = importlib.util.module_from_spec(spec)
sys.modules["turn_guard_server"] = mod
assert spec.loader is not None
spec.loader.exec_module(mod)


def ri_line(item: dict, ts: str = "2026-01-01T00:00:00Z") -> bytes:
    return (json.dumps({"timestamp": ts, "type": "response_item", "payload": item}) + "\n").encode()


def tu_line(tid: str, rid: str, model: str = "test-model", out_tokens: int = 100, ts: str = "2026-01-01T00:00:05Z") -> bytes:
    return (json.dumps({
        "timestamp": ts,
        "type": "token_usage_record",
        "payload": {"thread_id": tid, "session_id": tid, "response_id": rid, "model": model,
                    "usage": {"output_tokens": out_tokens, "total_tokens": 100}},
    }) + "\n").encode()


def compact_line(replacement: list | None = None) -> bytes:
    return (json.dumps({"timestamp": "2026-01-01T00:01:00Z", "type": "compacted",
                        "payload": {"message": "summary", "replacement_history": replacement or []}}) + "\n").encode()


def item_groups(tree):
    """Group adjacent text runs into one (text, first_color) per status item, splitting on separator nodes."""
    out = []
    cur = []
    cur_col = None
    for c in tree.get("children", []):
        if c.get("type") != "text":
            continue
        txt = c["children"][0]
        col = (c.get("props") or {}).get("color")
        if txt in (" │ ", "│"):
            if cur:
                out.append(("".join(cur), cur_col))
                cur, cur_col = [], None
        else:
            cur.append(txt)
            if cur_col is None:
                cur_col = col
    if cur:
        out.append(("".join(cur), cur_col))
    return out


def text_labels(tree):
    return [txt for txt, _ in item_groups(tree)]


class TrackerTests(unittest.TestCase):
    def setUp(self):
        SCRATCH_TMP.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=SCRATCH_TMP)
        self.home = Path(self.tmp.name)
        self.tid = "11111111-2222-3333-4444-555555555555"
        self.sdir = self.home / "sessions" / "2026" / "01" / "01"
        self.sdir.mkdir(parents=True)
        self.rollout = self.sdir / f"rollout-2026-01-01T00-00-00-{self.tid}.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def test_context_blocks_dedupe_partial_append_and_replacement_seed(self):
        # Two model blocks: (rs1 + ct1) broken by out1, then rs2.
        raw = b"".join([
            ri_line({"type": "reasoning", "id": "rs1"}),
            ri_line({"type": "custom_tool_call", "id": "ct1", "call_id": "c1"}),
            ri_line({"type": "custom_tool_call_output", "id": "o1", "call_id": "c1"}),
            ri_line({"type": "reasoning", "id": "rs2"}),
        ])
        self.rollout.write_bytes(raw)
        tracker = mod.RolloutTracker(self.home)
        st = tracker.update(self.tid)
        self.assertEqual(st.count, 2, "reasoning+call in one run must count as one model turn block")
        self.assertIsNotNone(st.first_ts)

        # Partial append of a tool output (block separator) must not apply until newline.
        tail = ri_line({"type": "function_call_output", "id": "o2"})[:-1]
        with self.rollout.open("ab") as f:
            f.write(tail[:20])
        self.assertEqual(tracker.update(self.tid).count, 2)
        with self.rollout.open("ab") as f:
            f.write(tail[20:] + b"\n")
        self.assertEqual(tracker.update(self.tid).count, 2)

        # Append rs3 -> third block.
        with self.rollout.open("ab") as f:
            f.write(ri_line({"type": "reasoning", "id": "rs3"}))
        self.assertEqual(tracker.update(self.tid).count, 3)

        # Compaction seeds from replacement_history (1 model block) instead of blind zero.
        rep_items = [
            {"type": "message", "role": "user", "content": []},
            {"type": "reasoning", "id": "r_keep"},
            {"type": "function_call", "id": "f_keep", "call_id": "fk"},
        ]
        with self.rollout.open("ab") as f:
            f.write(compact_line(rep_items) + ri_line({"type": "custom_tool_call", "id": "c_after"}))
        st = tracker.update(self.tid)
        self.assertEqual(st.compactions, 1)
        self.assertEqual(st.count, 1, "compaction replacement has 1 model block plus adjacent call")

    def test_coexist_preserves_native_order_and_appends_tps_and_count(self):
        self.rollout.write_bytes(
            b"".join([
                ri_line({"type": "reasoning", "id": "r1"}, "2026-01-01T00:00:00Z"),
                ri_line({"type": "function_call", "id": "f1"}, "2026-01-01T00:00:01Z"),
                ri_line({"type": "function_call_output", "id": "o1"}, "2026-01-01T00:00:02Z"),
                tu_line(self.tid, "resp1", out_tokens=100, ts="2026-01-01T00:00:04Z"),
            ])
        )
        os.environ["TURN_GUARD_NOTIFY"] = "0"
        tracker = mod.RolloutTracker(self.home)
        service = mod.TurnGuardService(tracker)
        try:
            native = ["model-with-reasoning", "context-tokens", "context-progress", "session-timing",
                      "total-input-tokens", "total-output-tokens", "thread-id", "run-state"]
            state = {
                "config": {"statusline_items": native},
                "thread": {
                    "id": self.tid,
                    "model": {"display_name": "gpt-test", "reasoning_level": "xhigh"},
                    "agent": {"state": "working"},
                    "usage": {"context": {"used_tokens": 50000, "context_window_size": 100000, "used_percentage": 50},
                              "total": {"total_input_tokens": 1500000, "output_tokens": 23000}},
                },
            }
            labels = text_labels(service.render(state))
            self.assertIn("gpt-test", labels[0])
            self.assertIn("xhigh", labels[0])
            self.assertTrue(labels[1].startswith("50K/100K"), labels)
            self.assertTrue(labels[2].startswith("[") and "50%" in labels[2], labels)
            self.assertIn("1.5M in", labels)
            self.assertIn("23K out", labels)
            self.assertIn(self.tid, labels)
            # 100 output tokens / (4s - 2s) = 50 TPS
            self.assertIn("TPS 50", labels, labels)
            self.assertTrue(any(x.startswith("任务轮数 1/100") for x in labels), labels)
            self.assertEqual(sum(1 for x in labels if x.startswith("任务轮数")), 1)
            self.assertEqual(sum(1 for x in labels if x.startswith("TPS")), 1)
            # Speed/cache group precedes count group; 距压 follows 任务轮数
            idx_tps = next(i for i, x in enumerate(labels) if x.startswith("TPS"))
            idx_cache = next(i for i, x in enumerate(labels) if x.startswith("缓存"))
            idx_ttft = next(i for i, x in enumerate(labels) if x.startswith("首字"))
            idx_rtt = next(i for i, x in enumerate(labels) if x.startswith("均轮"))
            idx_cnt = next(i for i, x in enumerate(labels) if x.startswith("任务轮数"))
            idx_left = next(i for i, x in enumerate(labels) if x.startswith("距压"))
            self.assertTrue(idx_tps < idx_cache < idx_ttft < idx_rtt < idx_cnt < idx_left, labels)
        finally:
            service.close()
            os.environ.pop("TURN_GUARD_NOTIFY", None)

    def test_reminder_thresholds_fire_once_per_window(self):
        self.rollout.write_bytes(b"")
        os.environ["TURN_GUARD_LIMIT"] = "100"
        os.environ["TURN_GUARD_WARN_AT"] = "2"
        os.environ["TURN_GUARD_CRITICAL_AT"] = "3"
        os.environ["TURN_GUARD_NOTIFY"] = "0"
        try:
            tracker = mod.RolloutTracker(self.home)
            service = mod.TurnGuardService(tracker)
            sent = []
            service._fire_toast = lambda msg: sent.append(msg)
            try:
                items = [
                    ri_line({"type": "reasoning", "id": "a1"}),
                    ri_line({"type": "custom_tool_call_output", "id": "ao1"}),
                    ri_line({"type": "reasoning", "id": "a2"}),
                    ri_line({"type": "custom_tool_call_output", "id": "ao2"}),
                    ri_line({"type": "reasoning", "id": "a3"}),
                ]
                for item_bytes in items:
                    with self.rollout.open("ab") as f:
                        f.write(item_bytes)
                    st = tracker.update(self.tid)
                    service._check_reminders(st)
                    service._check_reminders(st)
                self.assertEqual(len(sent), 2, sent)
                with self.rollout.open("ab") as f:
                    f.write(compact_line([]))
                st = tracker.update(self.tid)
                self.assertEqual(st.count, 0)
                self.assertFalse(st.warned)
                with self.rollout.open("ab") as f:
                    f.write(ri_line({"type": "reasoning", "id": "b1"}) + ri_line({"type": "custom_tool_call_output", "id": "bo1"}) + ri_line({"type": "reasoning", "id": "b2"}))
                service._check_reminders(tracker.update(self.tid))
                self.assertEqual(len(sent), 3, sent)
            finally:
                service.close()
        finally:
            for k in ("TURN_GUARD_LIMIT", "TURN_GUARD_WARN_AT", "TURN_GUARD_CRITICAL_AT", "TURN_GUARD_NOTIFY"):
                os.environ.pop(k, None)


def tu_full_line(tid: str, rid: str, inp: int, cached: int, out_tokens: int, ts: str) -> bytes:
    return (json.dumps({
        "timestamp": ts,
        "type": "token_usage_record",
        "payload": {"thread_id": tid, "session_id": tid, "response_id": rid, "model": "test-model",
                    "usage": {"input_tokens": inp, "cached_input_tokens": cached,
                              "output_tokens": out_tokens, "total_tokens": inp + out_tokens}},
    }) + "\n").encode()


def ev_line(ptype: str, ts: str) -> bytes:
    return (json.dumps({"timestamp": ts, "type": "event_msg", "payload": {"type": ptype}}) + "\n").encode()


class MetricTests(unittest.TestCase):
    def setUp(self):
        SCRATCH_TMP.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=SCRATCH_TMP)
        self.home = Path(self.tmp.name)
        self.tid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        self.sdir = self.home / "sessions" / "2026" / "01" / "01"
        self.sdir.mkdir(parents=True)
        self.rollout = self.sdir / f"rollout-2026-01-01T00-00-00-{self.tid}.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def _render_labels_and_colors(self, service):
        state = {
            "config": {"statusline_items": ["model"]},
            "thread": {"id": self.tid, "model": {"display_name": "gpt-test"}},
        }
        tree = service.render(state)
        return item_groups(tree)

    def test_cache_rtt_ttft_compact_left_and_tool_time_excluded(self):
        # Tool output at 00:00:30 after 30s tool run; model reply at 00:00:34 -> rtt must be 4.0s (tool time excluded).
        raw = b"".join([
            ev_line("task_started", "2026-01-01T00:00:00Z"),
            ri_line({"type": "custom_tool_call", "id": "c1", "call_id": "c1"}, "2026-01-01T00:00:00Z"),
            ri_line({"type": "custom_tool_call_output", "id": "o1", "call_id": "c1"}, "2026-01-01T00:00:30Z"),
            tu_full_line(self.tid, "r1", inp=10000, cached=9000, out_tokens=100, ts="2026-01-01T00:00:34Z"),
            ri_line({"type": "function_call_output", "id": "o2", "call_id": "c2"}, "2026-01-01T00:00:40Z"),
            ri_line({"type": "custom_tool_call", "id": "c2", "call_id": "c2"}, "2026-01-01T00:00:41Z"),
            tu_full_line(self.tid, "r2", inp=10000, cached=5000, out_tokens=200, ts="2026-01-01T00:00:46Z"),
        ])
        self.rollout.write_bytes(raw)
        os.environ["TURN_GUARD_NOTIFY"] = "0"
        os.environ["TURN_GUARD_COMPACT_AT"] = "90"
        try:
            tracker = mod.RolloutTracker(self.home)
            service = mod.TurnGuardService(tracker)
            try:
                pairs = dict(self._render_labels_and_colors(service))
                self.assertIn("缓存 70%", pairs)  # (9000+5000)/(10000+10000)
                self.assertEqual(pairs["缓存 70%"], mod.COLORS["cache_ok"])
                self.assertIn("均轮 5.0s", pairs, pairs)  # mean(4s, 6s), tool's 30s excluded
                self.assertIn("首字 --", pairs)
                self.assertIn("任务轮数 2/100", pairs)  # two runs separated by tool outputs
                self.assertIn("距压 88", pairs)

                # Write TTFT sidecar and verify read + cache refresh
                mdir = self.home / "turn_guard_metrics"
                mdir.mkdir(parents=True, exist_ok=True)
                fpath = mdir / f"{self.tid}.json"
                fpath.write_text(json.dumps({"ttft_ms": 1250}), encoding="utf-8")
                pairs = dict(self._render_labels_and_colors(service))
                self.assertIn("首字 1.25s", pairs, pairs)
                fpath.write_text(json.dumps({"ttft_ms": 250, "pad": 1}), encoding="utf-8")
                pairs = dict(self._render_labels_and_colors(service))
                self.assertIn("首字 0.25s", pairs, pairs)

                # Window cap: append 12 more samples with low cache ratio -> last 10 only kept (window=10)
                more = []
                for k in range(12):
                    ts = f"2026-01-01T00:0{6 + k}:00Z" if k < 4 else f"2026-01-01T00:1{k-4}:00Z"
                    more.append(ri_line({"type": "function_call_output", "id": f"x{k}", "call_id": f"x{k}"}, ts))
                    more.append(tu_full_line(self.tid, f"rx{k}", inp=10000, cached=2000, out_tokens=50, ts=ts))
                with self.rollout.open("ab") as f:
                    f.write(b"".join(more))
                tracker.update(self.tid)
                self.assertEqual(len(tracker.stats[self.tid].usage_samples), 10)
                # Last 10 all have cached=2000 of 10000 -> 20% -> red cache_bad
                pairs = dict(self._render_labels_and_colors(service))
                self.assertIn("缓存 20%", pairs, pairs)
                self.assertEqual(pairs["缓存 20%"], mod.COLORS["cache_bad"])

                # Compact-left thresholds & auto-read from config.toml
                (self.home / "config.toml").write_text("model_reply_compact_threshold = 85", encoding="utf-8")
                os.environ.pop("TURN_GUARD_COMPACT_AT", None)
                svc2 = mod.TurnGuardService(tracker)
                try:
                    self.assertEqual(svc2.compact_at, 85)
                    self.assertEqual(svc2._compact_left_segment(70), ("距压 15", mod.COLORS["count_warn"]))
                    self.assertEqual(svc2._compact_left_segment(82), ("距压 3", mod.COLORS["count_danger"]))
                    self.assertEqual(svc2._compact_left_segment(90), ("距压 0", mod.COLORS["count_danger"]))
                    self.assertEqual(svc2._compact_left_segment(40), ("距压 45", mod.COLORS["count_ok"]))
                finally:
                    svc2.close()
            finally:
                service.close()
        finally:
            for k in ("TURN_GUARD_NOTIFY", "TURN_GUARD_COMPACT_AT"):
                os.environ.pop(k, None)


class NativeParityV041Tests(unittest.TestCase):
    def setUp(self):
        SCRATCH_TMP.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=SCRATCH_TMP)
        self.home = Path(self.tmp.name)
        self.tid = "99999999-8888-7777-6666-555555555555"
        self.sdir = self.home / "sessions" / "2026" / "01" / "01"
        self.sdir.mkdir(parents=True)
        self.rollout = self.sdir / f"rollout-2026-01-01T00-00-00-{self.tid}.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def test_ttft_rollout_fallback_subagent_filter_and_extras(self):
        def ev_task(pt, ts, tid, root_tid, extra=None):
            pay = {"type": pt, "turn_id": tid, "root_turn_id": root_tid, "thread_id": root_tid if not tid.startswith("foreign") else "foreign-thread"}
            if extra:
                pay.update(extra)
            return (json.dumps({"timestamp": ts, "type": "event_msg", "payload": pay}) + "\n").encode()

        root_tid = self.tid
        raw = b"".join([
            ev_task("task_started", "2026-01-01T00:00:00Z", root_tid, root_tid, {"started_at": 1767225600}),
            ev_task("task_complete", "2026-01-01T00:00:10Z", root_tid, root_tid, {"time_to_first_token_ms": 3456}),
            ev_task("task_started", "2026-01-01T00:01:00Z", "foreign-1", "foreign-1"),
            ev_task("task_complete", "2026-01-01T00:01:05Z", "foreign-1", "foreign-1", {"time_to_first_token_ms": 99999, "error": {"message": "sub err"}}),
            ri_line({"type": "function_call", "id": "plan1", "name": "update_plan",
                     "arguments": json.dumps({"plan": [{"step": "a", "status": "completed"}, {"step": "b", "status": "pending"}]})}, "2026-01-01T00:01:06Z"),
        ])
        self.rollout.write_bytes(raw)
        os.environ["TURN_GUARD_NOTIFY"] = "0"
        try:
            tracker = mod.RolloutTracker(self.home)
            service = mod.TurnGuardService(tracker)
            try:
                st = tracker.update(self.tid)
                self.assertFalse(st.task_active, "subagent task_complete must not corrupt root active state")
                self.assertEqual(st.last_turn_ttft_ms, 3456.0)
                self.assertEqual(st.error_count, 0, "foreign-thread error must not increment root error count")
                self.assertEqual(st.plan_progress, (1, 2))
                labels = text_labels(service.render({"config": {"statusline_items": ["task-progress"]},
                                                     "thread": {"id": self.tid}}))
                self.assertIn("首字 3.46s", labels, labels)
                self.assertIn("Tasks 1/2", labels, labels)
            finally:
                service.close()
        finally:
            os.environ.pop("TURN_GUARD_NOTIFY", None)

    def test_all_37_native_items_render_and_node_budget(self):
        all_ids = [
            "model", "model-with-reasoning", "reasoning", "current-dir", "project-name", "hostname",
            "git-branch", "pull-request-number", "branch-changes", "run-state", "permissions",
            "approval-mode", "context-remaining", "context-used", "context-tokens", "context-progress",
            "session-timing", "quota", "five-hour-limit", "weekly-limit", "codex-version",
            "context-window-size", "used-tokens", "total-input-tokens", "total-output-tokens",
            "thread-credits", "estimated-thread-cost", "thread-id", "fast-mode", "daybreak",
            "raw-output", "thread-name", "thread-title", "workspace-headline", "task-progress",
            "profile", "provider",
        ]
        self.assertEqual(len(all_ids), 37)
        repo = self.home / "repo"
        (repo / ".git").mkdir(parents=True)
        (repo / ".git" / "HEAD").write_text("ref: refs/heads/feature/test-branch\n", encoding="utf-8")
        (repo / "sub").mkdir()
        self.rollout.write_bytes(ri_line({"type": "reasoning", "id": "r1"}))
        state = {
            "config": {"statusline_items": all_ids, "profile": "p1"},
            "app": {"cli_version": "0.180.0", "display_mode": "raw"},
            "thread": {
                "id": self.tid, "name": "My Chat",
                "model": {"display_name": "gpt-test", "reasoning_level": "high", "provider": "example-provider", "service_tier_display_name": "Fast"},
                "workspace": {"cwd": str(repo / "sub")},
                "agent": {"state": "working"},
                "approval": {"policy": "on-request", "reviewer": "user"},
                "permissions": {"display_name": "Workspace Write"},
                "usage": {
                    "context": {"used_tokens": 50000, "context_window_size": 100000, "used_percentage": 40},
                    "total": {"total_input_tokens": 200000, "cache_read_input_tokens": 100000, "output_tokens": 30000},
                    "cost": {"total_cost_usd": 0.1234, "total_credits": 1234.5},
                },
            },
        }
        os.environ["TURN_GUARD_NOTIFY"] = "0"
        try:
            tracker = mod.RolloutTracker(self.home)
            service = mod.TurnGuardService(tracker)
            try:
                tree = service.render(state)
                self.assertLessEqual(len(tree["children"]), 256, len(tree["children"]))
                labels = text_labels(tree)
                self.assertTrue(any("feature/test-branch" in x for x in labels), labels)
                self.assertIn("上下文已用 40%", labels)
                self.assertIn("200K in", labels)
                self.assertTrue(any(x.startswith("~$0.12") for x in labels), labels)
                self.assertIn("My Chat", labels)
                self.assertGreaterEqual(len(labels), 28, labels)
            finally:
                service.close()
        finally:
            os.environ.pop("TURN_GUARD_NOTIFY", None)


class SyntheticRolloutAndMcpTests(unittest.TestCase):
    def setUp(self):
        SCRATCH_TMP.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=SCRATCH_TMP)
        self.home = Path(self.tmp.name)
        self.tid = "12345678-9abc-def0-1234-56789abcdef0"
        self.sdir = self.home / "sessions" / "2026" / "01" / "02"
        self.sdir.mkdir(parents=True)
        self.rollout = self.sdir / f"rollout-2026-01-02T03-04-05-{self.tid}.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def test_synthetic_rollout_blocks_compactions_and_independent_reference(self):
        # Build a synthetic multi-window rollout with no dependency on real user sessions.
        lines = []
        # Non-model padding lines (event messages, token_count) interleaved to simulate real log size.
        for k in range(6000):
            lines.append(ev_line("token_count", "2026-01-02T00:00:00Z"))

        def append_model_run(seq):
            # Non-model tool output separates runs; reasoning + call inside one run = 1 block.
            lines.append(ri_line({"type": "function_call_output", "id": f"sep_{seq}", "call_id": f"sep_{seq}"},
                                 f"2026-01-02T00:{(seq // 60) % 60:02d}:{seq % 60:02d}Z"))
            lines.append(ri_line({"type": "reasoning", "id": f"r_{seq}"},
                                 f"2026-01-02T00:{(seq // 60) % 60:02d}:{seq % 60:02d}Z"))
            lines.append(ri_line({"type": "function_call", "id": f"f_{seq}", "call_id": f"fc_{seq}"},
                                 f"2026-01-02T00:{(seq // 60) % 60:02d}:{seq % 60:02d}Z"))
            lines.append(tu_full_line(self.tid, f"resp_{seq}", 10000, 8000, 120, f"2026-01-02T00:{(seq // 60) % 60:02d}:{seq % 60:02d}Z"))

        seq = 0
        for _ in range(40):
            append_model_run(seq)
            seq += 1
        # Compaction #1 with a replacement_history that seeds 1 model block.
        lines.append(compact_line([
            {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "summary"}]},
            {"type": "reasoning", "id": "seed_r1"},
            {"type": "function_call", "id": "seed_f1", "call_id": "seed_c1"},
        ]))
        for _ in range(101):
            append_model_run(seq)
            seq += 1

        self.rollout.write_bytes(b"".join(lines))
        os.environ["TURN_GUARD_NOTIFY"] = "0"
        try:
            tracker = mod.RolloutTracker(self.home)
            st = tracker.update(self.tid)
            self.assertEqual(st.compactions, 1)
            self.assertEqual(st.count, 102, st.count)  # 1 replacement seed + 101 separated runs

            # Incremental append: another separated run -> 103 blocks; partial line must not apply yet.
            extra = (ri_line({"type": "function_call_output", "id": "sep_extra", "call_id": "sep_extra"})
                     + ri_line({"type": "reasoning", "id": "r_extra"}))
            with self.rollout.open("ab") as f:
                f.write(extra[:-5])
            self.assertEqual(tracker.update(self.tid).count, 102)
            with self.rollout.open("ab") as f:
                f.write(extra[-5:] + ri_line({"type": "reasoning", "id": "r_extra2"}))
            st = tracker.update(self.tid)
            self.assertEqual(st.count, 103, st.count)

            # Independent reference block counter from file on disk.
            flags = []
            pos = {}
            anon = 0
            ref_compactions = 0
            with self.rollout.open("rb") as f:
                for raw in f:
                    if b'"response_item"' not in raw and b'"compacted"' not in raw:
                        continue
                    o = json.loads(raw.decode("utf-8"))
                    t = o.get("type")
                    if t == "compacted":
                        ref_compactions += 1
                        flags, pos, anon = [], {}, 0
                        items = (o.get("payload") or {}).get("replacement_history") or []
                    elif t == "response_item":
                        items = [o.get("payload") or {}]
                    else:
                        continue
                    for it in items:
                        if not isinstance(it, dict) or "type" not in it:
                            continue
                        k = it.get("id") or f"a{anon}"
                        anon += 1
                        is_m = mod._is_model_ctx_item(it)
                        if k in pos:
                            flags[pos[k]] = is_m
                        else:
                            pos[k] = len(flags)
                            flags.append(is_m)
            ref_count = 0
            prev = False
            for fl in flags:
                if fl and not prev:
                    ref_count += 1
                prev = fl
            self.assertEqual(st.compactions, ref_compactions)
            self.assertEqual(st.count, ref_count)
            self.assertEqual(ref_count, 103)
            # Cache rate from synthetic token_usage_record: cached 8000 / input 10000 = 80% (last 10 window).
            tot_in = sum(i for i, _c in st.usage_samples)
            tot_cached = sum(c for _i, c in st.usage_samples)
            self.assertGreater(tot_in, 0)
            self.assertAlmostEqual(tot_cached * 100.0 / tot_in, 80.0, places=1)
            svc = mod.TurnGuardService(tracker)
            try:
                rendered = text_labels(svc.render({"config": {"statusline_items": []}, "thread": {"id": self.tid}}))
                self.assertIn("缓存 80%", rendered, rendered)
            finally:
                svc.close()
        finally:
            os.environ.pop("TURN_GUARD_NOTIFY", None)

    def test_mcp_stdio_roundtrip_error_recovery_and_codex_home_ftl(self):
        # Self-contained synthetic rollout + CODEX_HOME-local language pack lookup.
        (self.home / "ui-language").write_text("zh-CN\n", encoding="utf-8")
        ftl_dir = self.home / "ccu" / "languages" / "zh-CN"
        ftl_dir.mkdir(parents=True)
        (ftl_dir / "messages.ftl").write_text(
            "status-line-context-used = 本地FTL已用 { $percent }%\n", encoding="utf-8"
        )
        raw = b"".join([
            ev_line("task_started", "2026-01-02T00:00:00Z"),
            ri_line({"type": "reasoning", "id": "r1"}, "2026-01-02T00:00:00Z"),
            ri_line({"type": "function_call_output", "id": "o1", "call_id": "c1"}, "2026-01-02T00:00:01Z"),
            tu_full_line(self.tid, "r1", 10000, 9000, 100, "2026-01-02T00:00:02Z"),
            ri_line({"type": "reasoning", "id": "r2"}, "2026-01-02T00:00:03Z"),
            ri_line({"type": "function_call_output", "id": "o2", "call_id": "c2"}, "2026-01-02T00:00:04Z"),
            tu_full_line(self.tid, "r2", 10000, 7000, 200, "2026-01-02T00:00:06Z"),
            json.dumps({
                "timestamp": "2026-01-02T00:00:06Z", "type": "event_msg",
                "payload": {"type": "task_complete", "turn_id": "t1", "thread_id": self.tid,
                            "time_to_first_token_ms": 1500},
            }).encode() + b"\n",
        ])
        self.rollout.write_bytes(raw)

        env = dict(os.environ, CODEX_HOME=str(self.home), TURN_GUARD_NOTIFY="0",
                   TURN_GUARD_COMPACT_AT="90", PYTHONDONTWRITEBYTECODE="1")
        proc = subprocess.Popen(
            [sys.executable, "-u", "-X", "utf8", str(SERVER_PATH)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            cwd=str(SERVER_PATH.parents[1]), env=env,
        )
        next_id = 0

        def send_raw(obj_bytes):
            proc.stdin.write(obj_bytes + b"\n")
            proc.stdin.flush()

        def read_reply():
            line = proc.stdout.readline()
            self.assertTrue(line, "server closed stdout unexpectedly")
            return json.loads(line.decode("utf-8"))

        def rpc(method, params=None):
            nonlocal next_id
            next_id += 1
            msg = {"jsonrpc": "2.0", "method": method, "id": next_id}
            if params is not None:
                msg["params"] = params
            send_raw(json.dumps(msg).encode("utf-8"))
            return read_reply()

        try:
            init = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
            self.assertEqual(init["result"]["serverInfo"]["name"], "turn-guard")
            self.assertEqual(init["result"]["serverInfo"]["version"], "0.4.1")
            send_raw(b'{"jsonrpc":"2.0","method":"notifications/initialized"}')
            tools = rpc("tools/list", {})["result"]["tools"]
            self.assertEqual(tools[0]["name"], "statusline")
            ep = tools[0]["_meta"]["openai/ui"]["entrypoints"][0]
            self.assertEqual(ep, {"type": "statusline", "resourceUri": mod.URI})
            tc = rpc("tools/call", {"name": "statusline", "arguments": {}})
            self.assertIn("content", tc["result"])

            native = ["model-with-reasoning", "context-used", "run-state"]
            snapshot = {
                "config": {"statusline_items": native},
                "thread": {
                    "id": self.tid,
                    "model": {"display_name": "example-model", "reasoning_level": "high"},
                    "agent": {"state": "working"},
                    "usage": {"context": {"used_tokens": 40000, "context_window_size": 100000, "used_percentage": 40}},
                },
            }
            res = rpc("resources/read", {"uri": mod.URI, "_meta": {"com.openai/codex-statusline-state": snapshot}})
            contents = res["result"]["contents"]
            self.assertEqual(contents[0]["mimeType"], "application/json")
            labels = text_labels(json.loads(contents[0]["text"]))
            self.assertIn("本地FTL已用 40%", labels, labels)
            self.assertIn("Working", labels, labels)
            self.assertTrue(any(lbl.startswith("任务轮数 2/100") for lbl in labels), labels)
            self.assertIn("距压 88", labels, labels)
            self.assertIn("缓存 80%", labels, labels)
            self.assertTrue(any(lbl.startswith("首字 ") for lbl in labels), labels)
            self.assertTrue(any(lbl.startswith("均轮 ") for lbl in labels), labels)

            # Error responses must never kill the server or leak tracebacks to stderr.
            bad_tool = rpc("tools/call", {"name": "does-not-exist"})
            self.assertEqual(bad_tool["error"]["code"], -32602)
            missing_method = rpc("no/such/method", {})
            self.assertEqual(missing_method["error"]["code"], -32601)
            send_raw(b'{broken-json')
            self.assertEqual(read_reply()["error"]["code"], -32700)
            send_raw(b'{"jsonrpc":"2.0","id":999,"method":"resources/read","params":123}')
            self.assertIn("jsonrpc", read_reply())
            ping = rpc("ping", {})
            self.assertEqual(ping["result"], {})
        finally:
            proc.stdin.close()
            proc.wait(timeout=10)
            stderr = proc.stderr.read().decode("utf-8", errors="replace")
            proc.stdout.close()
            proc.stderr.close()
            self.assertEqual(proc.returncode, 0, f"server exit code {proc.returncode}")
            self.assertEqual(stderr, "", f"unexpected server stderr: {stderr}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
