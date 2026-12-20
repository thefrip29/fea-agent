"""Metrics tests (task 2.6): aggregation over trace.json files."""
import json

import pytest

from harness.metrics import summarize


def _write_trace(root, name, ok, turns, tokens, duration):
    d = root / name
    d.mkdir(parents=True)
    (d / "trace.json").write_text(json.dumps({
        "turns": turns, "duration_s": duration,
        "tokens": {"prompt": tokens // 2, "completion": tokens // 2,
                   "total": tokens},
        "verdict": {"ok": ok},
    }))


def test_summarize_aggregates_runs(tmp_path):
    _write_trace(tmp_path, "run_a", True, 5, 1000, 10.0)
    _write_trace(tmp_path, "run_b", True, 7, 3000, 20.0)
    _write_trace(tmp_path, "run_c", False, 12, 5000, 30.0)
    s = summarize(tmp_path)
    assert s["runs"] == 3 and s["successes"] == 2
    assert s["success_rate"] == pytest.approx(2 / 3, abs=1e-3)
    assert s["avg_turns"] == pytest.approx(8.0)
    assert s["avg_duration_s"] == pytest.approx(20.0)
    assert s["avg_tokens_per_success"] == pytest.approx(2000.0)
    assert s["total_tokens"] == 9000


def test_summarize_empty_root(tmp_path):
    s = summarize(tmp_path)
    assert s["runs"] == 0 and s["success_rate"] == 0.0
    assert s["avg_tokens_per_success"] == 0.0
