"""The agent loop (task 2.3): a Mistral model drives the five tools.

The model never touches paths: the harness injects the sealed run box and
the BeamSpec. The model's only choices are *which* tool to call and the
mesh parameters (elem_size, elem_type) - which is exactly the replanning
surface of task 2.4: a FAIL verdict comes back as a quantified reason the
model can read and act on (refine the mesh, switch formulation, retry).

The loop stops on a run_verifiers PASS, on a final answer without tool
calls, or at max_turns. A FAIL verdict does NOT stop the loop: it is fed
back to the model as an observable to replan from.
"""
import json
import os
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from harness import tools as T
from harness.sandbox import fresh_run_dir
from harness.schemas import BeamSpec, ToolResult

MODEL = "mistral-small-latest"

TOOL_SCHEMAS = [
    {"type": "function", "function": {
        "name": "create_cad",
        "description": "Build the beam solid from the current spec and "
                       "export beam.step into the run box. No arguments.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "mesh",
        "description": "Mesh beam.step with Gmsh and export mesh.inp. "
                       "Optionally override the target element size "
                       "(meters, SI) and the element formulation.",
        "parameters": {"type": "object", "properties": {
            "elem_size": {"type": "number",
                          "description": "target element size in meters"},
            "elem_type": {"type": "string", "enum": ["C3D8", "C3D8R"],
                          "description": "C3D8 fully integrated, "
                                         "C3D8R reduced integration"}}}}},
    {"type": "function", "function": {
        "name": "solve_fea",
        "description": "Assemble the CalculiX deck around mesh.inp and run "
                       "the solver in the run box.",
        "parameters": {"type": "object", "properties": {
            "timeout": {"type": "number",
                        "description": "solver timeout in seconds"}}}}},
    {"type": "function", "function": {
        "name": "extract_results",
        "description": "Read the solver outputs (.dat/.frd) and return the "
                       "facts: support reactions and mid-span deflection.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "run_verifiers",
        "description": "Hand the sealed run box to the college of physics "
                       "judges. Returns PASS/FAIL per judge with a "
                       "quantified reason. This verdict is final.",
        "parameters": {"type": "object", "properties": {}}}},
]


def _system_prompt(spec: BeamSpec) -> str:
    return f"""You are FEA-Agent: a mechanical simulation engineer who answers
engineering questions by running CalculiX finite-element simulations and
having them judged by independent physics verifiers.

You drive one sealed run box through five tools, in this order:
1. create_cad - build the beam solid (beam.step) from the current spec.
2. mesh - mesh it; you may override elem_size (meters) and elem_type.
3. solve_fea - assemble the CalculiX deck and run the solver.
4. extract_results - read the facts (reactions, deflection).
5. run_verifiers - the college of judges returns PASS/FAIL per judge with
   a quantified reason. This verdict is final: report it to the user.

Rules:
- All quantities are SI (meters, newtons, pascals).
- Each tool needs the previous one's output; call them in order.
- If a tool returns ok=false, read the reason: it is quantified and
  actionable. Replan (e.g. refine the mesh with a smaller elem_size, or
  switch elem_type between C3D8 and C3D8R) and retry the chain.
- Never claim success without a run_verifiers PASS.

Current beam spec: L={spec.L} m, b={spec.b} m, h={spec.h} m, steel
E={spec.E} Pa, nu={spec.nu}, total load P={spec.P} N (three-point
bending, mid-span, simply supported)."""


class AgentOutcome(BaseModel):
    """What the loop hands back: the verdict, the trace, the stop reason."""
    done: bool
    turns: int
    reason: str
    verdict: ToolResult | None = None
    final_answer: str | None = None
    tokens: dict[str, int] = Field(default_factory=dict)
    trace_path: str | None = None
    trace: list[dict[str, Any]] = Field(default_factory=list)


class MistralClient:
    """Thin adapter over the mistralai SDK, kept fakeable for tests.

    chat_complete returns the assistant message in raw API format so it
    can be appended to the conversation as-is.
    """

    def __init__(self, api_key: str):
        try:
            from mistralai import Mistral
        except ImportError:                      # SDK >= 3.x layout
            from mistralai.client.sdk import Mistral
        self._client = Mistral(api_key=api_key)

    def chat_complete(self, model, messages, tools):
        r = self._client.chat.complete(model=model, messages=messages,
                                       tools=tools)
        m = r.choices[0].message
        calls = []
        for tc in (m.tool_calls or []):
            args = tc.function.arguments
            if not isinstance(args, str):
                args = json.dumps(args)
            calls.append({"id": tc.id, "type": "function",
                          "function": {"name": tc.function.name,
                                       "arguments": args}})
        u = getattr(r, "usage", None)
        prompt = getattr(u, "prompt_tokens", 0) or 0
        completion = getattr(u, "completion_tokens", 0) or 0
        return {"role": "assistant", "content": m.content or "",
                "tool_calls": calls,
                "usage": {"prompt": prompt, "completion": completion,
                          "total": prompt + completion}}


def _dispatch(name: str, args: dict, spec: BeamSpec, run_dir: Path):
    """Execute one tool call. Returns (ToolResult, possibly updated spec)."""
    if name == "create_cad":
        return T.create_cad(spec, run_dir), spec
    if name == "mesh":
        updates = {k: v for k, v in args.items()
                   if k in ("elem_size", "elem_type")}
        if updates:
            try:
                spec = BeamSpec(**{**spec.model_dump(), **updates})
            except Exception as exc:
                return ToolResult(tool="mesh", ok=False,
                                  reason=f"refused mesh parameters: {exc}"), spec
        return T.mesh(run_dir / "beam.step", spec, run_dir), spec
    if name == "solve_fea":
        timeout = float(args.get("timeout", 120.0))
        return T.solve_fea(run_dir / "mesh.inp", spec, run_dir,
                          timeout=timeout), spec
    if name == "extract_results":
        return T.extract_results(run_dir), spec
    if name == "run_verifiers":
        return T.run_verifiers(run_dir, spec), spec
    return ToolResult(tool=name, ok=False,
                      reason=f"unknown tool {name!r}"), spec


def run_agent(brief: str, spec: BeamSpec | None = None,
              run_root: Path = Path("runs"), client=None,
              model: str = MODEL, max_turns: int = 12,
              max_consecutive_failures: int = 3) -> AgentOutcome:
    """Run the plan -> simulate -> verify -> replan loop on one brief.

    Task 2.4: a tool that fails max_consecutive_failures times in a row
    stops the loop (no infinite burning); its quantified reason is the
    stop reason. Task 2.5: every run writes run_dir/trace.json (brief,
    spec, steps with arguments and payloads, tokens, duration, verdict).
    A run_verifiers PASS lets the model conclude with a final answer;
    a FAIL is fed back as an observable to replan from.
    """
    import time
    from datetime import datetime, timezone

    spec = spec or BeamSpec()
    if client is None:
        key = os.environ.get("MISTRAL_API_KEY")
        if not key:
            raise ValueError("MISTRAL_API_KEY is not set (wiring error)")
        client = MistralClient(api_key=key)

    run_dir = fresh_run_dir(run_root)
    started_at = datetime.now(timezone.utc).isoformat()
    t0 = time.monotonic()
    messages = [{"role": "system", "content": _system_prompt(spec)},
                {"role": "user", "content": brief}]
    trace: list[dict[str, Any]] = []
    tokens = {"prompt": 0, "completion": 0, "total": 0}
    verdict: ToolResult | None = None
    passed = False
    fail_streak: dict[str, int] = {}

    def finish(outcome: AgentOutcome) -> AgentOutcome:
        doc = {
            "brief": brief, "model": model, "spec": spec.model_dump(),
            "run_dir": str(run_dir), "started_at": started_at,
            "duration_s": round(time.monotonic() - t0, 2),
            "turns": outcome.turns, "max_turns": max_turns,
            "done": outcome.done, "stop_reason": outcome.reason,
            "final_answer": outcome.final_answer, "tokens": tokens,
            "steps": trace,
            "verdict": outcome.verdict.model_dump() if outcome.verdict else None,
        }
        trace_path = run_dir / "trace.json"
        trace_path.write_text(json.dumps(doc, indent=2))
        outcome.trace_path = str(trace_path)
        outcome.tokens = dict(tokens)
        return outcome

    for turn in range(1, max_turns + 1):
        msg = client.chat_complete(model, messages, TOOL_SCHEMAS)
        usage = msg.pop("usage", None)
        if usage:
            for k in tokens:
                tokens[k] += usage.get(k, 0)
        messages.append(msg)
        calls = msg.get("tool_calls") or []
        if not calls:
            return finish(AgentOutcome(
                done=True, turns=turn, verdict=verdict,
                reason=("final answer after PASS" if passed else
                        "model answered without tool calls"),
                final_answer=msg.get("content") or None, trace=trace))
        if passed:
            return finish(AgentOutcome(
                done=True, turns=turn, verdict=verdict,
                reason="verdict PASS obtained; model called tools instead "
                       "of concluding", trace=trace))
        for call in calls:
            fn = call["function"]
            name = fn["name"]
            try:
                args = json.loads(fn["arguments"])
            except (json.JSONDecodeError, TypeError) as exc:
                args = {}
                result = ToolResult(tool=name, ok=False,
                                    reason=f"unparseable arguments: {exc}")
            else:
                result, spec = _dispatch(name, args, spec, run_dir)
            trace.append({"turn": turn, "tool": name, "arguments": args,
                          "ok": result.ok, "reason": result.reason,
                          "payload": result.payload})
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "name": name,
                             "content": result.model_dump_json()})
            # task 2.4: stop after N consecutive failures of the same tool
            if result.ok:
                fail_streak[name] = 0
            else:
                fail_streak[name] = fail_streak.get(name, 0) + 1
                if fail_streak[name] >= max_consecutive_failures:
                    return finish(AgentOutcome(
                        done=False, turns=turn, verdict=verdict,
                        reason=f"{name} failed {fail_streak[name]} "
                               f"consecutive times: {result.reason}",
                        trace=trace))
            if name == "run_verifiers":
                verdict = result
                if result.ok:
                    passed = True     # let the model conclude next turn
    return finish(AgentOutcome(
        done=False, turns=max_turns, verdict=verdict,
        reason=f"max_turns={max_turns} reached without a PASS verdict",
        trace=trace))


def main(argv=None) -> int:
    """CLI: python -m harness "<brief>" [--elem-size X] [--max-turns N]."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Run the FEA agent loop on a natural-language brief.")
    parser.add_argument("brief", help="the engineering question, in quotes")
    parser.add_argument("--elem-size", type=float, default=None,
                        help="override the target mesh size (m)")
    parser.add_argument("--elem-type", choices=["C3D8", "C3D8R"],
                        default=None)
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--max-turns", type=int, default=12)
    args = parser.parse_args(argv)

    spec = BeamSpec()
    if args.elem_size is not None or args.elem_type is not None:
        spec = BeamSpec(**{**spec.model_dump(),
                           **{k: v for k, v in
                              (("elem_size", args.elem_size),
                               ("elem_type", args.elem_type)) if v is not None}})
    outcome = run_agent(args.brief, spec=spec, model=args.model,
                       max_turns=args.max_turns)
    for step in outcome.trace:
        print(f"[turn {step['turn']}] {step['tool']} "
              f"{'ok' if step['ok'] else 'FAIL'}: {step['reason']}")
    print(f"done={outcome.done} turns={outcome.turns} reason={outcome.reason}")
    if outcome.final_answer:
        print(f"final answer: {outcome.final_answer}")
    if outcome.verdict:
        for v in outcome.verdict.payload.get("verdicts", []):
            print(f"  [{'PASS' if v['ok'] else 'FAIL'}] {v['judge']}: "
                  f"{v['reason']}")
    if outcome.trace_path:
        print(f"trace: {outcome.trace_path}")
    return 0 if (outcome.verdict and outcome.verdict.ok) else 1
