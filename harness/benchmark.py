"""The benchmark runner (phase 3, tasks 3.1-3.4).

Ontology (3.1):
- level 1 - verification: the brief gives the case; a run succeeds when
  the college PASSes and the numeric criteria hold. The agent executes a
  known case and reports verified numbers.
- level 2 - sizing: the agent must CHOOSE parameters (h, P, ...) to meet
  a criterion. Requires spec-editing tools exposed to the model - not yet
  available (the dispatch only allows mesh parameters today).
- level 3 - full modelling: from a natural-language description alone.
  Out of reach of the current beam-family harness.

Task format (tasks/*.yaml):
    id: unique slug
    level: 1
    brief: the natural-language question put to the agent
    spec: BeamSpec overrides (SI)
    success:
      college_pass: true          # run_verifiers must PASS
      deflection_max_m: 0.001     # extracted deflection must be below
      deflection_min_m: 0.001     # ...or above (overload-detection tasks)
    ground_truth:                 # hand-computed, feeds the report (3.6)
      deflection_m: 5.95e-6
      note: "delta = PL^3/(48EI)"

Failure classes (3.4 preview), assigned from the trace:
    success | tool_failure | no_verdict | college_reject | criterion_miss

CLI: python -m harness.benchmark [--tasks tasks] [--models m1,m2]
     [--run-root runs/benchmark] [--out results/benchmark.csv]
"""
import csv
import json
from pathlib import Path

import yaml

from harness.agent import run_agent
from harness.schemas import BeamSpec

CSV_FIELDS = ["task_id", "level", "model", "success", "failure_class",
              "turns", "duration_s", "tokens_total", "deflection_m",
              "college_pass", "run_dir"]


def load_tasks(task_dir) -> list[dict]:
    """Load every tasks/*.yaml (files starting with _ are skipped)."""
    tasks = []
    for p in sorted(Path(task_dir).glob("*.yaml")):
        if p.name.startswith("_"):
            continue
        task = yaml.safe_load(p.read_text())
        for key in ("id", "brief"):
            if key not in task:
                raise ValueError(f"{p.name}: missing required key {key!r}")
        task.setdefault("level", 1)
        task.setdefault("spec", {})
        task.setdefault("success", {"college_pass": True})
        tasks.append(task)
    return tasks


def evaluate(outcome, task) -> tuple[bool, str, dict]:
    """Judge one run against the task's success criteria.

    Returns (success, failure_class, facts). The failure class comes from
    the trace, not from guesses: which tool failed, whether a verdict
    exists, whether the college said no.
    """
    facts = {}
    any_tool_failure = False
    for step in outcome.trace:
        if not step["ok"]:
            any_tool_failure = True
        if step["tool"] == "extract_results" and step.get("payload"):
            facts = step["payload"]
    deflection = facts.get("deflection_m")
    college_ok = bool(outcome.verdict and outcome.verdict.ok)

    crit = task.get("success", {})
    missed = []
    if crit.get("college_pass", True) and not college_ok:
        missed.append("college")
    if "deflection_max_m" in crit and not (
            deflection is not None and deflection < crit["deflection_max_m"]):
        missed.append("deflection_max")
    if "deflection_min_m" in crit and not (
            deflection is not None and deflection > crit["deflection_min_m"]):
        missed.append("deflection_min")

    if not missed:
        return True, "success", facts
    if outcome.verdict is None:
        cls = "tool_failure" if any_tool_failure else "no_verdict"
    elif not college_ok:
        cls = "college_reject"
    else:
        cls = "criterion_miss"
    return False, cls, facts


def run_benchmark(task_dir, models, run_root="runs/benchmark",
                  out_csv="results/benchmark.csv", client_factory=None,
                  max_turns: int = 12) -> list[dict]:
    """Run every task x model; write the CSV; return the rows."""
    tasks = load_tasks(task_dir)
    rows = []
    for task in tasks:
        for model in models:
            spec = BeamSpec(**{**BeamSpec().model_dump(), **task["spec"]})
            client = client_factory() if client_factory else None
            run_dir = Path(run_root) / task["id"] / model
            outcome = run_agent(task["brief"], spec=spec,
                                run_root=run_dir, client=client,
                                model=model, max_turns=max_turns)
            success, cls, facts = evaluate(outcome, task)
            duration = None
            if outcome.trace_path:
                doc = json.loads(Path(outcome.trace_path).read_text())
                duration = doc.get("duration_s")
            row = {
                "task_id": task["id"], "level": task["level"],
                "model": model, "success": int(success),
                "failure_class": cls, "turns": outcome.turns,
                "duration_s": duration,
                "tokens_total": (outcome.tokens or {}).get("total", 0),
                "deflection_m": facts.get("deflection_m"),
                "college_pass": int(bool(outcome.verdict and outcome.verdict.ok)),
                "run_dir": str(run_dir),
            }
            rows.append(row)
            print(f"[{task['id']} x {model}] "
                  f"{'SUCCESS' if success else 'FAIL'} ({cls}) "
                  f"turns={outcome.turns} deflection={row['deflection_m']}")
    out = Path(out_csv)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"CSV written: {out} ({len(rows)} rows)")
    return rows


def main(argv=None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Run the benchmark: every task x every model (phase 3).")
    parser.add_argument("--tasks", default="tasks")
    parser.add_argument("--models", default="mistral-small-latest",
                        help="comma-separated model names")
    parser.add_argument("--run-root", default="runs/benchmark")
    parser.add_argument("--out", default="results/benchmark.csv")
    parser.add_argument("--max-turns", type=int, default=12)
    args = parser.parse_args(argv)

    models = [m.strip() for m in args.models.split(",") if m.strip()]
    rows = run_benchmark(args.tasks, models, run_root=args.run_root,
                         out_csv=args.out, max_turns=args.max_turns)
    successes = sum(r["success"] for r in rows)
    print(f"benchmark: {successes}/{len(rows)} successful runs")
    return 0 if successes == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
