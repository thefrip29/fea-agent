"""Chain tests: the suite tests the COMPLETE chain, not individual functions.

One test = one run of the whole pipeline (spec -> CAD -> mesh -> ccx ->
facts -> college), healthy or poisoned. When a chain test fails, the
judge's quantified reason names the broken link - that is the diagnostic.
Adding a feature must not require adding a test file: new scenarios are
new runs of this same chain.
"""
import json
from pathlib import Path

import pytest
from conftest import FakeClient, call

from harness.agent import run_agent
from harness.schemas import BeamSpec
from harness.tools import (create_cad, extract_results, mesh,
                           run_verifiers, solve_fea)
from verifiers.convergence import check_convergence


def run_chain(spec, run_dir):
    """Drive the five tools in order; return {tool: ToolResult}."""
    results = {}
    results["create_cad"] = create_cad(spec, run_dir)
    if not results["create_cad"].ok:
        return results
    results["mesh"] = mesh(run_dir / "beam.step", spec, run_dir)
    if not results["mesh"].ok:
        return results
    results["solve_fea"] = solve_fea(run_dir / "mesh.inp", spec, run_dir)
    if not results["solve_fea"].ok:
        return results
    results["extract_results"] = extract_results(run_dir)
    results["run_verifiers"] = run_verifiers(run_dir, spec)
    return results


def judges(verdict):
    return {v["judge"]: v for v in verdict.payload["verdicts"]}


def solve_only(spec, run_dir):
    """CAD + mesh + solve, without judging (for mismatch poisons)."""
    assert create_cad(spec, run_dir).ok
    assert mesh(run_dir / "beam.step", spec, run_dir).ok
    solved = solve_fea(run_dir / "mesh.inp", spec, run_dir)
    assert solved.ok, solved.reason


# --- healthy chain -------------------------------------------------------

def test_chain_reference_beam_passes(tmp_path):
    spec = BeamSpec(elem_size=0.02)
    r = run_chain(spec, tmp_path)
    assert all(res.ok for res in r.values()), \
        {k: v.reason for k, v in r.items() if not v.ok}
    j = judges(r["run_verifiers"])
    assert set(j) == {"equilibrium", "bounds", "stress"}
    assert all(v["ok"] for v in j.values()), j
    facts = r["extract_results"].payload
    assert abs(facts["reactions_fy"]["NSUPP0"] - 500.0) < 1.0
    assert abs(facts["reactions_fy"]["NSUPP1"] - 500.0) < 1.0


def test_chain_refinement_series_converges(tmp_path):
    # the convergence judge, exercised through the chain itself:
    # three complete runs at increasing density must stabilise
    deltas = []
    for i, size in enumerate((0.04, 0.02, 0.01)):
        r = run_chain(BeamSpec(elem_size=size), tmp_path / f"refine_{i}")
        assert r["run_verifiers"].ok, r["run_verifiers"].reason
        deltas.append(r["extract_results"].payload["deflection_m"])
    ok, reason = check_convergence(deltas)
    assert ok, reason


# --- poisoned chains: the solver succeeds, the college must say no -------

def test_chain_coarse_c3d8_locking_is_rejected(tmp_path):
    r = run_chain(BeamSpec(elem_size=0.1, elem_type="C3D8"), tmp_path)
    assert r["solve_fea"].ok                      # the solver succeeds...
    j = judges(r["run_verifiers"])
    assert not j["bounds"]["ok"]                  # ...the college says no
    assert "below the" in j["bounds"]["reason"]


def test_chain_load_mismatch_is_rejected(tmp_path):
    # wiring poison: the deck carries 1000 N, the spec claims 500 N
    solve_only(BeamSpec(elem_size=0.02, P=1000.0), tmp_path)
    verdict = run_verifiers(tmp_path, BeamSpec(P=500.0))
    j = judges(verdict)
    assert not j["equilibrium"]["ok"]
    assert "applied load 500" in j["equilibrium"]["reason"]


def test_chain_stiffness_mismatch_is_rejected(tmp_path):
    # units poison: deck solved with E = 2.1e11 Pa, judged against a spec
    # that carries the MPa number 2.1e5 -> deflection ~1e6x off the reference
    solve_only(BeamSpec(elem_size=0.02), tmp_path)
    verdict = run_verifiers(tmp_path, BeamSpec(E=2.1e5))
    j = judges(verdict)
    assert not j["bounds"]["ok"]
    assert "band" in j["bounds"]["reason"]


def test_chain_c3d8r_deceives_on_deflection_but_stress_watches(tmp_path):
    # phase-0 lesson through the chain: reduced integration looks fine on
    # deflection at this density, and the stress judge catches it
    r = run_chain(BeamSpec(elem_size=0.02, elem_type="C3D8R"), tmp_path)
    assert r["solve_fea"].ok
    j = judges(r["run_verifiers"])
    assert j["bounds"]["ok"]                      # deceptive deflection
    assert not j["stress"]["ok"]                  # caught by the stress judge


def test_chain_sealed_box_rule(tmp_path):
    # wiring error, not a verdict: a box that is not exactly one .dat/.frd
    (tmp_path / "a.dat").write_text("x")
    (tmp_path / "b.dat").write_text("x")
    (tmp_path / "a.frd").write_text("x")
    with pytest.raises(ValueError):
        run_verifiers(tmp_path, BeamSpec())


def test_chain_spec_garbage_is_refused_at_the_door():
    with pytest.raises(Exception):
        BeamSpec(L=-1.0)
    with pytest.raises(Exception):
        BeamSpec(elem_type="C3D4")


# --- the agent drives the same chain --------------------------------------

def test_agent_drives_the_complete_chain_and_traces_it(tmp_path):
    client = FakeClient([
        call("create_cad"),
        call("mesh", {"elem_size": 0.02}),
        call("solve_fea"),
        call("extract_results"),
        call("run_verifiers"),
        {"role": "assistant", "content": "PASS: deflection within band.",
         "tool_calls": []},
    ])
    outcome = run_agent("Does the reference beam pass?", spec=BeamSpec(),
                        run_root=tmp_path, client=client)
    assert outcome.done and outcome.verdict.ok, outcome.reason
    assert outcome.final_answer == "PASS: deflection within band."
    doc = json.loads(Path(outcome.trace_path).read_text())
    assert [s["tool"] for s in doc["steps"]] == [
        "create_cad", "mesh", "solve_fea", "extract_results", "run_verifiers"]
    assert doc["verdict"]["ok"] is True
    assert all(s["ok"] for s in doc["steps"])


def test_agent_replans_after_a_fail_verdict(tmp_path):
    # coarse mesh -> college FAILs (locking) -> model refines -> PASS
    client = FakeClient([
        call("create_cad"),
        call("mesh", {"elem_size": 0.1}),
        call("solve_fea"),
        call("run_verifiers"),
        call("mesh", {"elem_size": 0.02}),
        call("solve_fea"),
        call("run_verifiers"),
    ])
    outcome = run_agent("Does the beam pass?", spec=BeamSpec(),
                        run_root=tmp_path, client=client, max_turns=10)
    assert outcome.done and outcome.verdict.ok, outcome.reason
    verdicts = [s for s in outcome.trace if s["tool"] == "run_verifiers"]
    assert len(verdicts) == 2
    assert not verdicts[0]["ok"] and verdicts[1]["ok"]
    fed_back = json.dumps(client.requests[-1])
    assert "below the" in fed_back or "FAIL" in fed_back


def test_agent_stops_after_consecutive_tool_failures(tmp_path):
    client = FakeClient([call("solve_fea")] * 10)
    outcome = run_agent("fail repeatedly", spec=BeamSpec(),
                        run_root=tmp_path, client=client,
                        max_consecutive_failures=3)
    assert not outcome.done
    assert outcome.turns == 3
    assert "solve_fea failed 3 consecutive times" in outcome.reason


def test_agent_refuses_garbage_mesh_parameters(tmp_path):
    client = FakeClient([call("create_cad"), call("mesh", {"elem_size": -5.0})])
    outcome = run_agent("break the mesh", spec=BeamSpec(),
                        run_root=tmp_path, client=client)
    refused = [s for s in outcome.trace if not s["ok"]]
    assert len(refused) == 1
    assert "refused mesh parameters" in refused[0]["reason"]


# --- small contracts the chain cannot reach on its own --------------------
# (folded here so the suite stays in one main file)

def test_chain_door_guards(tmp_path):
    # the spec door: physical ranges and contract vocabulary
    with pytest.raises(Exception):
        BeamSpec(nu=0.5)                       # incompressible: out of range
    BeamSpec(nu=0.49)                          # nearly incompressible: allowed
    with pytest.raises(Exception):
        BeamSpec(elem_type="c3d8")             # case matters: never guess
    from harness import tools
    for name in ("create_cad", "mesh", "solve_fea",
                 "extract_results", "run_verifiers"):
        assert getattr(tools, name).__doc__.strip()


def test_chain_run_boxes_are_isolated(tmp_path):
    from harness.sandbox import fresh_run_dir
    a, b = fresh_run_dir(tmp_path), fresh_run_dir(tmp_path)
    assert a != b and list(a.iterdir()) == [] and list(b.iterdir()) == []


def test_chain_metrics_aggregate_traces(tmp_path):
    from harness.metrics import summarize
    for name, ok, turns, tokens in (("run_a", True, 5, 1000),
                                    ("run_b", True, 7, 3000),
                                    ("run_c", False, 12, 5000)):
        d = tmp_path / name
        d.mkdir()
        (d / "trace.json").write_text(json.dumps({
            "turns": turns, "duration_s": 10.0,
            "tokens": {"total": tokens}, "verdict": {"ok": ok}}))
    s = summarize(tmp_path)
    assert s["runs"] == 3 and s["successes"] == 2
    assert s["success_rate"] == pytest.approx(2 / 3, abs=1e-3)
    assert s["avg_tokens_per_success"] == pytest.approx(2000.0)


def test_chain_cli_verdict_on_a_real_run(tmp_path, capsys):
    # the phase-1 CLI, exercised on a box the chain just produced
    from verifiers.cli import main
    r = run_chain(BeamSpec(elem_size=0.02), tmp_path)
    assert r["run_verifiers"].ok
    assert main([str(tmp_path)]) == 0           # exit code 0 = PASS
    out = capsys.readouterr().out
    assert "[PASS] equilibrium" in out and "PASS" in out


def test_chain_benchmark_runner_end_to_end(tmp_path):
    # phase 3: the runner drives a real task file x a scripted model and
    # writes the CSV - the whole benchmark loop in one test
    from harness.benchmark import run_benchmark
    task_dir = tmp_path / "tasks"
    task_dir.mkdir()
    (task_dir / "t1.yaml").write_text(
        "id: t1\n"
        "brief: Does the beam hold 500 N below 1 mm?\n"
        "spec: {P: 500.0}\n"
        "success: {college_pass: true, deflection_max_m: 0.001}\n")

    def factory():
        return FakeClient([
            call("create_cad"),
            call("mesh", {"elem_size": 0.02}),
            call("solve_fea"),
            call("extract_results"),
            call("run_verifiers"),
            {"role": "assistant", "content": "holds: 6 um < 1 mm",
             "tool_calls": []},
        ])

    rows = run_benchmark(task_dir, ["fake-model"],
                         run_root=tmp_path / "runs",
                         out_csv=tmp_path / "results" / "bench.csv",
                         client_factory=factory)
    assert len(rows) == 1
    assert rows[0]["success"] == 1 and rows[0]["failure_class"] == "success"
    assert rows[0]["deflection_m"] < 0.001
    csv_text = (tmp_path / "results" / "bench.csv").read_text()
    assert "task_id,level,model,success" in csv_text
    assert "t1,1,fake-model,1,success" in csv_text
