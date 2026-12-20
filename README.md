# FEA-Agent

![FEA-Agent](docs/banner.png)

> An LLM agent that runs mechanical simulations end to end:
> geometry → meshing → CalculiX → post-processing,
> **with verifiers that prove every result.**

## The idea

An LLM can write a CalculiX deck in seconds. The real question is no longer "can it compute?" but "**can it be trusted?**" This project's answer: trust does not come from the model, it comes from **hand-written verifiers** — physics judges (equilibrium, analytic bounds, convergence, sanity) that accept or reject every run with a quantified reason. Around them, three building blocks:

- **verifiers** (Phase 1): the physics judges, each tested against healthy *and* poisoned cases;
- **harness** (Phase 2): the agent loop — plan → simulate → verify → replan;
- **benchmark** (Phase 3): verifiable tasks with hand-computed ground truths, up to an RLVR reward model where the training reward is a verifier saying PASS.

## Expected workflow

```mermaid
flowchart LR
    T["natural-language brief"] --> CAD["parametric CAD generation"]
    CAD --> M["Gmsh meshing"]
    M --> S["CalculiX solve"]
    S --> R["results .dat / .frd"]
    R --> V{"college of verifiers"}
    V -->|PASS| OK["answer + proof"]
    V -->|FAIL + reason| CAD
```

## Progress

```text
Phase 0  Reference study          [████████████████████] 100%  (tag 0.1)
Phase 1  Verifiers module         [████████████████████] 100%  (tag 1.0)
Phase 2  Agent harness            [████████████████████] 100%  (tag 2.0)
Phase 3  Dataset & benchmark      [░░░░░░░░░░░░░░░░░░░░]  0/6
Phase 4  SFT / RLVR (optional)    [░░░░░░░░░░░░░░░░░░░░]  0/6
```

The detailed plan lives in a private tracker; this README is its public mirror, updated at every step.

## Phase 0 — reference study (tag `0.1`)

Understand the solver and its traps on a textbook case **before** trusting an agent: three-point bending beam, 1000 N, steel 100×100 mm, L = 1 m. A 9-run campaign C3D8 vs C3D8R at increasing mesh densities (nx = 10 → 160), mid-span deflection compared to the Euler-Bernoulli formula (11.9 µm).

![convergence study](docs/convergence.png)

**Lessons** (which became the oracles of the Phase 1 tests):

- **C3D8 shear locking**: a coarse mesh is an over-stiff model (8.84 µm at nx = 10, i.e. −26% vs analytic);
- **deceptive C3D8R**: seemingly accurate on coarse meshes but non-monotonic — three points would have wrongly concluded "stable";
- **Euler-Bernoulli is a lower bound**: the converged 3D answer sits ~4.5% above it (shear strain neglected by the theory), reference deflection ≈ **12.4 µm** (last refinement gap < 1%).

## Phase 1 — the verifiers module (closed, tag `1.0`)

A college of judges, each tested against healthy cases **and** poisoned cases ("detect, never crash"):

| Verifier | Rule | Example of rejected poison |
| --- | --- | --- |
| `equilibrium` | Σ reactions = applied load, relative tolerance | reactions 400 + 500 vs load 1000 |
| `bounds` | multiplicative band `[ref/1.15 ; ref×1.15]`, two-sided | mm↔m (ratio ×1000), locked mesh (ratio 0.74) |
| `convergence` | last refinement moves the quantity by < 2% | oscillating series, reversed series |
| `ccx_io` | parse `.dat` into clean dicts | stray numeric line → `ValueError` with line number |
| `cli` | `python -m verifiers run_dir`: one verdict per judge + exit code 0/1 | run box without exactly one `.dat` → `ValueError` |
| `stress` | tension fiber sigma_xx vs closed-form sigma_max (Saint-Venant) | load-zone peaks, stresses 1000x off |

Status: **44 tests green**. Oracles are the real Phase 0 numbers (hand-computed or measured), never copies of the code under test.

## Phase 2 — the agent harness (closed, tag `2.0`)

An LLM drives the toolchain by itself: natural-language brief → plan → simulate → verify → replan, every run judged by the Phase 1 college. Five tools around one sealed run box, contracts first (`BeamSpec` validated at the door in SI, `ToolResult(tool, ok, reason, payload)` uniform — domain failures are verdicts, wiring errors are `ValueError`):

| Tool | Role | Key rule |
| --- | --- | --- |
| `create_cad` | CadQuery box → `beam.step` | geometry checked (bounding box, volume) before `ok` |
| `mesh` | Gmsh transfinite hexes → `mesh.inp` | node sets reconstituted geometrically, counts verified; `elem_type` honored (C3D8 / C3D8R) |
| `solve_fea` | full CalculiX deck + `ccx` subprocess | timeout; solver failure = verdict with stderr tail |
| `extract_results` | `.dat` / `.frd` → facts | file counts detected, never guessed |
| `run_verifiers` | sealed box → the college | verdicts as payload = the future RLVR reward signal |

Around them, the loop (`harness/agent.py`): the model drives the tools by native function calling, but **never touches paths** — the harness injects the run box and the spec; its only choices are which tool to call and the mesh parameters. A FAIL verdict is fed back as an observable to replan from (refine the mesh, switch formulation); N consecutive failures of one tool stop the loop. Every run writes `trace.json` (steps with payloads, API tokens, duration, verdict, final answer); `harness/metrics.py` aggregates them; `scripts/full_scale.py` runs the exit-criterion brief N times.

**Proofs.** Live full-scale test: **5/5 consecutive runs** on "Does this beam hold 500 N with deflection < 1 mm?" — college PASS each time (equilibrium 250+250 N, stress ratio 0.984), deflection 6.04 µm, final answer in natural language. Chain-level poisons in the suite: coarse C3D8 locking rejected (ratio 0.722), load mismatch rejected by equilibrium, stiffness/units mismatch rejected by bounds, C3D8R deception caught by the stress judge.

Status: **closed 2026-12-20** (tag `2.0`, commit `e14c6f9`) — exit criterion met 15 days ahead of plan: 5 consecutive successful runs with exploitable traces. **38 tests green in 4 files** — the suite tests the complete chain, not individual functions.

## Getting started

```bash
git clone https://github.com/thefrip29/fea-agent
cd fea-agent
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
python -m pytest -v        # 39 tests
```

The harness tools need `cadquery` and `gmsh` (installed with the package); running the solver itself requires `ccx` (CalculiX). See `scripts/make_beam_inp.py` and `scripts/status.sh`.

## Repository layout

```text
fea-agent/
├── solutions/    the answer key: closed-form analytic formulas (3PB bending, tension)
├── verifiers/    the judges: equilibrium, bounds, convergence + .ccx parser
├── tests/        the chain suite: full-pipeline runs, healthy + poisoned
├── tasks/        benchmark briefs in YAML (phase 3)
├── results/      benchmark CSV + report (phase 3)
├── scripts/      parametric deck generator, status snapshot, plots
├── harness/      the five agent tools + contracts + agent loop + benchmark runner
└── Output/       Phase 0 runs (not versioned)
```

## Reports

> One dated report per work session: objective, method, results, proof.

### 2026-12-20 — Phase 3 kickoff: task format, first tasks, benchmark runner (session 7)

**Objective.** Open phase 3: the benchmark. First sprint — ontology, task format, first hand-computed tasks, and the runner.

**Method.** Ontology (3.1): level 1 verification (execute a known case, college PASS + numeric criteria), level 2 sizing (agent chooses parameters — needs spec-editing tools, not yet exposed), level 3 full modelling (out of reach of the beam-family harness). Tasks are YAML files in `tasks/` with brief, spec overrides, machine-checkable success criteria (`college_pass`, deflection max/min) and hand-computed ground truth. Runner `harness/benchmark.py`: every task × every model through the real agent loop, one isolated run directory each, criteria evaluated from the trace, failure classes assigned from the trace (`success | tool_failure | no_verdict | college_reject | criterion_miss`), CSV output. CLI: `python -m harness.benchmark`.

**Results.** 4 level-1 tasks written with hand-computed ground truths (reference 1000 N, hold 500 N, hold 2000 N, detect overload 150 kN — the last with a NEGATIVE expected answer). **Live benchmark: 4/4 successful runs** on mistral-small-latest; measured deflections all inside the analytic band of the hand-computed ground truths (1.208e-5 vs 1.19e-5; 6.16e-6 vs 5.95e-6; 2.42e-5 vs 2.38e-5; 1.85e-3 vs 1.79e-3 m). CSV: `results/benchmark.csv`. 39 tests green (benchmark runner tested end-to-end with a scripted model). Proof: `39 passed in 9.07s` + benchmark transcript + CSV.

**Next.** 3.2 continued: grow to 20–40 tasks (level 2 sizing tasks need spec-editing tools exposed to the model); 3.5 model comparison (mistral-large-latest); 3.4 failure taxonomy on real failures; 3.6 the report.

### 2026-12-20 — Test suite rebuilt around the complete chain (session 6)

**Objective.** Stop the test count from growing with the file count: replace per-function tests with tests that run the complete chain.

**Method.** New `tests/test_chain.py`: one test = one full run of the pipeline (spec → CAD → mesh → ccx → facts → college), healthy or poisoned; when it fails, the judge's quantified reason names the broken link. Hybrid decision: keep only the poisons a single-run chain cannot reach — `test_convergence.py` (inverted/oscillating series), `test_ccx_io.py` + `test_frd.py` (corrupted parser inputs). Small contracts the chain cannot reach alone (spec door, sandbox isolation, metrics aggregation, CLI exit code) are folded into `test_chain.py`. Nine redundant files deleted.

**Results.** 38 tests in 4 files (was 85 in 13), all green in ~7 s — including the chain-level poisons: locking rejected, load mismatch rejected by equilibrium, stiffness/units mismatch rejected by bounds, C3D8R deception caught by the stress judge, refinement convergence through three real runs. Proof: `38 passed in 7.01s`.

**Next.** Phase 3 benchmark — new tasks will need no new test files.

### 2026-12-20 — Phase 2 closed: error recovery, traces, metrics, full-scale test (session 5)

**Objective.** Close tasks 2.4–2.7 and with them phase 2: formalized error recovery, per-run JSON traces, aggregate metrics, and the full-scale exit criterion.

**Method.** 2.4: the loop stops when one tool fails N times in a row (default 3) — no infinite burning; the quantified reason becomes the stop reason. 2.5: every run writes `run_dir/trace.json` (brief, spec, steps with arguments and payloads, tokens captured from the API usage, duration, verdict, final answer); a PASS lets the model conclude with a final natural-language answer. 2.6: `harness/metrics.py` aggregates traces (success rate, tokens per success, turns, duration); CLI `python -m harness.metrics`. 2.7: `scripts/full_scale.py` runs the brief N times with P = 500 N; a run succeeds when the college PASSes and the deflection is < 1 mm.

**Results.** 73 tests green (5 new). **Full-scale live: 5/5 consecutive successful runs** on "Does this beam hold 500 N with deflection < 1 mm?" — each run: college PASS (equilibrium 250+250 = 500 N, stress ratio 0.984), deflection 6.04 µm << 1 mm, final answer in natural language. Real metrics over the 5 traces: success rate 1.0, avg 6.0 turns, avg 5.66 s, 36 957 tokens total (~7 391/success). Proof: `73 passed in 4.96s` + full-scale transcript + metrics CLI output. **Phase 2 exit criterion met: 5 consecutive successful runs with exploitable traces.**

**Next.** Phase 3: the benchmark (20–40 YAML tasks with hand-computed ground truths, runner, failure taxonomy, model comparison).

### 2026-12-20 — The agent loop runs live (session 4, tasks 2.2 + 2.3)

**Objective.** Close task 2.2 (sandbox) and task 2.3 (the agent loop): a Mistral model drives the five tools by itself, end to end.

**Method.** 2.2: `harness/sandbox.py` — `fresh_run_dir()` gives every run a unique, empty, isolated box (tools only ever write inside their run_dir; `solve_fea` already runs ccx in a subprocess with timeout). 2.3: `harness/agent.py` — the loop sends the brief + tool schemas to the model (native function calling), executes each call through a dispatch table, and feeds every `ToolResult` back as a tool message. The model never touches paths: the harness injects the run box and the spec; its only choices are *which* tool to call and the mesh parameters (`elem_size`, `elem_type`) — the replanning surface of task 2.4. The loop stops on a `run_verifiers` PASS, on a final answer without tool calls, or at `max_turns`; a FAIL verdict does **not** stop it — it is fed back as an observable to replan from. CLI: `python -m harness "<brief>"`.

**Results.** 68 tests green (6 new: sandbox isolation, full chain driven by a scripted fake model, replan after a FAIL verdict, max_turns stop, garbage mesh parameters refused as a verdict). **Live smoke test with `mistral-small-latest`**: the model drove create_cad → mesh → solve_fea → extract_results → run_verifiers in 5 turns, all three judges PASS (deflection ratio 1.015, stress 0.984). Proof: `68 passed in 5.75s` + live transcript above.

**Next.** Task 2.4 error recovery (replan after N failures — the surface already exists), 2.5 trace JSON, 2.6 metrics, 2.7 the full-scale test: 5 consecutive successful runs on "Does this beam hold 500 N with deflection < 1 mm?".

### 2026-12-20 — The full chain runs end to end (session 3)

**Objective.** Implement the four remaining tools — `mesh`, `solve_fea`, `extract_results`, `run_verifiers` — so the harness drives CAD → mesh → CalculiX → verdict without human hands.

**Method.** `mesh`: Gmsh imports `beam.step` and builds a transfinite hex mesh sized by `elem_size` (nx even for the mid-span load plane, ny/nz ≥ 2 for the anchors); node sets are reconstituted **geometrically from node coordinates** and verified (expected counts) before ok=True. `solve_fea`: deck tail mirroring the proven phase-0 script (supports, rigid-body anchors, load spread over every FMID node, output requests exactly what the college reads), ccx run in a subprocess with timeout; a missing ccx binary is a wiring error (ValueError). `extract_results`: facts (reactions, deflection) via the phase-1 parsers, with detected file counts. `run_verifiers`: hands the sealed box to `run_checks` with the spec as judgment context; a malformed box raises ValueError (sealed-box rule).

**Results.** 62 tests green, including two end-to-end runs through the real solver: the reference beam (elem_size 0.02, C3D8) **PASSes all three judges** (deflection ratio 1.015, stress 0.984); a coarse C3D8 mesh (0.1) is solved without error but **REJECTED** by the college (bounds 0.722, stress 0.670) — the phase-0 locking lesson, now reproduced by the harness itself. Default spec (0.008): PASS, stress ratio 0.993. C3D8R at 0.02: deflection passes (1.094) but stress is rejected (0.805) — the college discriminates formulations. Proof: `62 passed in 3.07s` + driver transcripts.

**Next.** Task 2.2 sandbox hardening (isolated directory), 2.3 the mistral-small agent loop (function calling), 2.4 error recovery (replan on quantified reasons).

### 2026-12-20 — Mesh types enter the contract (session 2)

**Objective.** Make the element type a first-class citizen of the harness, so the agent can *choose* it and the judges can *see* it. The phase-0 campaign proved the mesh changes the answer: C3D8 locks on coarse meshes (over-stiff, −26%), C3D8R is deceptively accurate and non-monotonic.

**Method.** `BeamSpec` gains `elem_type` (`Literal["C3D8", "C3D8R"]`, validated at the door — "C3D4" or "c3d8" are refused, never guessed). The `mesh` contract now takes the spec: `elem_size` drives the refinement series the convergence judge eats, `elem_type` the element formulation. Both must be supported by the implementation, never hardcoded. Physical groups will be reconstituted geometrically, never trusted from STEP names.

**Results.** 54 tests green (3 new: validation at the door, both phase-0 types accepted via a parametrized test). Proof: `54 passed in 2.36s`.

**Next.** The `mesh` sprint itself: Gmsh reads `beam.step`, physical groups → NSUPP0/NSUPP1/FMID/NANCH, export `mesh.inp`, for both element types and a refinement series.

### 2026-12-20 — First tool implemented: create_cad

**Objective.** Close the `create_cad` sprint and repair the public mirror: two dated reports (2026-11-27, 2026-12-03) had been lost from this README and are reinserted below.

**Method.** CadQuery box L×h×b, corner at the origin (x 0→L, y 0→h, z 0→b — the case conventions). *Detect, never guess*: before `ok=True` the exported solid is checked — bounding box against the conventions, volume against L·h·b, non-empty STEP file. Domain failures return `ToolResult(ok=False, reason=...)`; a missing cadquery install is a wiring error and raises `ValueError`. Dependencies engraved in `pyproject.toml`: pydantic, cadquery, gmsh; `harness` added to the packaged modules.

**Results.** 51 tests green (2 new in `tests/test_tools.py`: healthy export with geometry checks, poisoned export returning a verdict instead of raising). Proof: `51 passed in 1.97s`.

**Next.** `mesh`: Gmsh reads `beam.step`, physical groups reconstituted geometrically (face x=0 → NSUPP0, x=L → NSUPP1, edge x=L/2,y=h → FMID, plus NANCH anchors), export `mesh.inp` for CalculiX.

### 2026-12-03 — Phase 2 kickoff: five contracts, one rule

**Objective.** Open phase 2: the harness that lets an LLM agent drive the toolchain (CAD → mesh → CalculiX → verification).

**Method.** Contracts before code. `harness/schemas.py` defines `BeamSpec` (Pydantic, SI validated at the door — the mm↔m poison of phase 1 dies here) and `ToolResult(tool, ok, reason, payload)`. `harness/tools.py` declares the five tools — `create_cad`, `mesh`, `solve_fea`, `extract_results`, `run_verifiers` — each with its documented contract, all still `NotImplementedError` until their sprint. One rule carried over from phase 1: **tools never raise domain errors at the agent** — a domain failure is `ok=False` with a quantified reason the model can act on; a wiring error is a `ValueError`.

**Results.** 49 tests green (5 new contract tests in `tests/test_schemas.py`). Commits `206d8c4` (contracts + deps), `ba95ac0` (U and S fields requested in the .frd), `6d15662` (schemas rename + README mirror).

**Next.** Implement `create_cad` (CadQuery box → `beam.step`), then `mesh` (Gmsh, physical groups reconstituted geometrically).

### 2026-11-27 — Judging stresses (phase 1 closed, tag `1.0`)

**Objective.** Add a stress judge so the college can reject a run whose stresses are wrong even when the deflection looks right — and close phase 1.

**Method.** Von Mises on the **tension fiber** (face y = 0, at a height h from the load, outside the Saint-Venant zone), compared to the closed-form sigma_max. The global max von Mises lives in the load zone and *grows* with refinement (2.82 MPa at nx = 160 vs 1.5 MPa analytic): it stays as information in the reason, never in the verdict.

**Results.** 44 tests green. Real ratios on the phase-0 runs: 0.873 (nx = 20), 0.993 (nx = 160) — the band [0.87 ; 1.15] accepts the converged run and rejects the locked one. The CLI speaks three voices (equilibrium, bounds, stress): `python -m verifiers runs/demo_3pb` → PASS, exit 0. Code: `30def74`, tag `1.0`.

**Next.** Phase 2: the agent harness — five tools around one sealed run box.

### 2026-11-26 — Judging simulation results

**Objective.** Decide whether a CalculiX result can be trusted *without re-running it*: the trust layer any future agent must pass through.

**Method.** Three hand-written judges, independent from the solver. **Equilibrium**: the reaction sum must match the applied load at relative tolerance. **Analytic bounds**: every quantity must live in the two-sided multiplicative band `[ref/1.15 ; ref×1.15]` around its closed-form reference — far *below* betrays an over-stiff (locked) model, far *above* betrays units or load errors. **Convergence**: a refinement series is accepted only when the last step moves the quantity by less than 2%, and the verdict carries the whole series.

**Results.** 25 tests green. Oracles are the real Phase 0 numbers: the converged run passes, the locked coarse mesh is rejected at 0.74, the mm↔m error at ~×1000, oscillating and reversed series at > 10%. Every verdict carries a quantified reason, readable by a human or an agent. Code: `b58eaae`, `<hash>`, `<hash>`.

**Next.** Parse the `.frd` field data (von Mises), orders-of-magnitude sanity checks, and a single CLI entry point so any run directory gets a PASS/FAIL verdict.

### 2026-11-24 — Data layer and analytic answer key

**Objective.** Give the pipeline its two inputs: clean structures read from the solver output, and an analytic reference to judge against.

**Method.** A state-machine parser for the `.dat` output (known blocks consumed, unknown blocks tolerated, stray numeric lines rejected with their line number) and a library of closed-form formulas (three-point bending, tension) as pure SI functions, validated once against hand computations.

**Results.** 12 tests green against hand-computed oracles (δ = 1.19e-5 m, σ = 1.5 MPa — the Phase 0 numbers); integration on the real campaign run green. Code: `b58eaae`, `be1002e`, `12b973c`.

### 2026-11-22 — Reference campaign closed (tag `0.1`)

**Summary.** 9-run C3D8 vs C3D8R convergence campaign on the textbook beam; reference deflection ≈ 12.4 µm; locking and deceptive-monotonicity lessons now embedded in the tests. Details in the Phase 0 section above.

---

*Powered by Mistral — banner assembled from a CalculiX FEA render and the Mistral logo.*
