"""Metrics over run traces (task 2.6): success rate, tokens per success,
turns, duration. Reads the trace.json files written by run_agent (2.5).

CLI: python -m harness.metrics [run_root]   (default: runs/)
"""
import json
import sys
from pathlib import Path


def load_traces(run_root: Path) -> list[dict]:
    """Load every trace.json under run_root; unreadable ones are skipped."""
    traces = []
    for p in sorted(Path(run_root).rglob("trace.json")):
        try:
            traces.append(json.loads(p.read_text()))
        except (json.JSONDecodeError, OSError):
            continue
    return traces


def summarize(run_root: Path) -> dict:
    """Aggregate the metrics the phase-2 plan asks for."""
    traces = load_traces(run_root)
    n = len(traces)
    successes = [t for t in traces if (t.get("verdict") or {}).get("ok")]

    def mean(xs):
        return sum(xs) / len(xs) if xs else 0.0

    return {
        "runs": n,
        "successes": len(successes),
        "success_rate": round(len(successes) / n, 3) if n else 0.0,
        "avg_turns": round(mean([t.get("turns", 0) for t in traces]), 2),
        "avg_duration_s": round(mean([t.get("duration_s", 0)
                                      for t in traces]), 2),
        "total_tokens": sum((t.get("tokens") or {}).get("total", 0)
                            for t in traces),
        "avg_tokens_per_success": round(mean(
            [(t.get("tokens") or {}).get("total", 0) for t in successes]), 1),
    }


def main(argv=None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Aggregate metrics over run traces (task 2.6).")
    parser.add_argument("run_root", nargs="?", default="runs")
    args = parser.parse_args(argv)
    print(json.dumps(summarize(args.run_root), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
