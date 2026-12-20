"""Agent loop tests (task 2.3): a scripted fake model drives the real tools.

No API key needed: FakeClient plays the model. The tools under the loop
are the real ones (CadQuery, Gmsh, ccx, the college), so these tests are
end-to-end through the solver.
"""
import json
from pathlib import Path

from harness.agent import run_agent
from harness.schemas import BeamSpec


class FakeClient:
    """Pops one scripted assistant message per call; then stays silent."""

    def __init__(self, script):
        self.script = list(script)
        self.requests = []

    def chat_complete(self, model, messages, tools):
        self.requests.append([dict(m) for m in messages])
        if self.script:
            return self.script.pop(0)
        return {"role": "assistant", "content": "I give up.", "tool_calls": []}


def call(name, arguments=None):
    return {"role": "assistant", "content": "",
            "tool_calls": [{"id": f"call_{name}", "type": "function",
                            "function": {"name": name,
                                         "arguments": json.dumps(arguments or {})}}]}


def test_loop_runs_the_full_chain_to_a_pass(tmp_path):
    client = FakeClient([
        call("create_cad"),
        call("mesh", {"elem_size": 0.02}),
        call("solve_fea"),
        call("extract_results"),
        call("run_verifiers"),
    ])
    outcome = run_agent("Does the reference beam pass?", spec=BeamSpec(),
                        run_root=tmp_path, client=client)
    assert outcome.done and outcome.verdict is not None
    assert outcome.verdict.ok, outcome.reason
    assert [s["tool"] for s in outcome.trace] == [
        "create_cad", "mesh", "solve_fea", "extract_results", "run_verifiers"]
    assert all(s["ok"] for s in outcome.trace)


def test_loop_replans_after_a_fail_verdict(tmp_path):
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
    # the FAIL reason was fed back to the model as an observable
    fed_back = json.dumps(client.requests[-1])
    assert "below the" in fed_back or "FAIL" in fed_back


def test_loop_stops_at_max_turns_without_a_pass(tmp_path):
    client = FakeClient([call("create_cad")] * 50)
    outcome = run_agent("loop forever", spec=BeamSpec(),
                        run_root=tmp_path, client=client, max_turns=3)
    assert not outcome.done
    assert outcome.turns == 3
    assert "max_turns" in outcome.reason


def test_garbage_mesh_parameters_are_refused_as_a_verdict(tmp_path):
    client = FakeClient([
        call("create_cad"),
        call("mesh", {"elem_size": -5.0}),
    ])
    outcome = run_agent("break the mesh", spec=BeamSpec(),
                        run_root=tmp_path, client=client)
    assert outcome.done  # model gave up after the refusal
    refused = [s for s in outcome.trace if not s["ok"]]
    assert len(refused) == 1
    assert "refused mesh parameters" in refused[0]["reason"]


def test_loop_stops_after_consecutive_tool_failures(tmp_path):
    # task 2.4: no infinite burning - 3 solve_fea failures in a row stop it
    client = FakeClient([call("solve_fea")] * 10)
    outcome = run_agent("fail repeatedly", spec=BeamSpec(),
                        run_root=tmp_path, client=client,
                        max_consecutive_failures=3)
    assert not outcome.done
    assert outcome.turns == 3
    assert "solve_fea failed 3 consecutive times" in outcome.reason


def test_trace_json_is_written_per_run(tmp_path):
    # task 2.5: brief, steps with payloads, verdict, duration on disk
    client = FakeClient([call("create_cad"), call("mesh", {"elem_size": 0.05})])
    outcome = run_agent("trace me", spec=BeamSpec(),
                        run_root=tmp_path, client=client)
    assert outcome.trace_path is not None
    doc = json.loads(Path(outcome.trace_path).read_text())
    assert doc["brief"] == "trace me"
    assert doc["done"] is True
    assert [s["tool"] for s in doc["steps"]] == ["create_cad", "mesh"]
    assert doc["steps"][0]["payload"]          # sorties recorded
    assert doc["steps"][1]["arguments"] == {"elem_size": 0.05}
    assert doc["verdict"] is None
    assert doc["duration_s"] >= 0
    assert Path(doc["run_dir"]).parent == tmp_path


def test_model_concludes_with_a_final_answer_after_a_pass(tmp_path):
    client = FakeClient([
        call("create_cad"),
        call("mesh", {"elem_size": 0.02}),
        call("solve_fea"),
        call("run_verifiers"),
        {"role": "assistant",
         "content": "Oui : fleche 6.0e-6 m < 1 mm, college PASS.",
         "tool_calls": []},
    ])
    outcome = run_agent("Does it hold 500 N?", spec=BeamSpec(P=500.0),
                        run_root=tmp_path, client=client)
    assert outcome.done and outcome.verdict.ok
    assert outcome.reason == "final answer after PASS"
    assert outcome.final_answer is not None
    assert "1 mm" in outcome.final_answer
