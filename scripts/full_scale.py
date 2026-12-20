#!/usr/bin/env python3
"""Task 2.7 - full-scale test: N consecutive agent runs on one brief,
no human intervention.

Brief: "Does this beam hold 500 N with a mid-span deflection below 1 mm?"
The spec carries P = 500 N. A run succeeds when the college of verifiers
PASSes AND the extracted deflection is below 1 mm.

Usage: python scripts/full_scale.py [--runs 5] [--model mistral-small-latest]
Exit code 0 only if every run succeeded (the phase-2 exit criterion).
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.agent import run_agent
from harness.schemas import BeamSpec

BRIEF = ("Does this beam hold 500 N with a mid-span deflection below 1 mm? "
         "Run the simulation and answer with the verified numbers.")
DEFLECTION_LIMIT_M = 1e-3


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--model", default="mistral-small-latest")
    parser.add_argument("--run-root", default="runs/full_scale")
    args = parser.parse_args(argv)

    spec = BeamSpec(P=500.0)
    results = []
    for i in range(1, args.runs + 1):
        outcome = run_agent(BRIEF, spec=spec, run_root=Path(args.run_root),
                           model=args.model)
        deflection = None
        for step in outcome.trace:
            if step["tool"] == "extract_results" and step.get("payload"):
                deflection = step["payload"].get("deflection_m")
        college_ok = bool(outcome.verdict and outcome.verdict.ok)
        ok = college_ok and deflection is not None \
            and deflection < DEFLECTION_LIMIT_M
        results.append(ok)
        print(f"run {i}/{args.runs}: {'SUCCESS' if ok else 'FAILURE'} "
              f"(college {'PASS' if college_ok else 'FAIL'}, "
              f"deflection={deflection if deflection is None else f'{deflection:.3e}'} m, "
              f"turns={outcome.turns}, reason={outcome.reason})")
        if outcome.final_answer:
            print(f"  final answer: {outcome.final_answer}")

    passed = sum(results)
    print(f"\nfull-scale: {passed}/{args.runs} consecutive successful runs "
          f"(criterion: {args.runs}/{args.runs})")
    return 0 if passed == args.runs else 1


if __name__ == "__main__":
    sys.exit(main())
