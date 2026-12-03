"""The five tools of the FEA agent: contracts first (task 2.1).

The chain: create_cad -> mesh -> solve_fea -> extract_results -> run_verifiers.
Each tool takes what the previous one produced, inside one sealed run box,
and returns a ToolResult. Domain failures are ok=False + reason: the agent
replans (2.4), nothing crashes the loop.
"""
from pathlib import Path

from harness.schemas import BeamSpec, ToolResult


def create_cad(spec: BeamSpec, run_dir: Path) -> ToolResult:
    """Build the beam solid with CadQuery and export run_dir/beam.step.

    The geometry carries the case conventions the college relies on:
    x = beam axis, y = height, load along -y at x = L/2, top edge.
    """
    raise NotImplementedError("sprint after the design freeze")


def mesh(step_path: Path, run_dir: Path) -> ToolResult:
    """Mesh beam.step with Gmsh and export run_dir/mesh.inp for CalculiX.

    Physical groups become node sets with the phase-0 names the college
    expects: NSUPP0, NSUPP1 (supports), FMID (loaded edge), plus NANCH
    anchors for the rigid body modes.
    """
    raise NotImplementedError("sprint after the design freeze")


def solve_fea(mesh_inp: Path, spec: BeamSpec, run_dir: Path) -> ToolResult:
    """Assemble the full deck (material, BCs, load, output requests) around
    mesh.inp, then run ccx in run_dir with a timeout (task 2.2).

    On solver failure: ok=False with the tail of stderr, never a raise.
    """
    raise NotImplementedError("sprint after the design freeze")


def extract_results(run_dir: Path) -> ToolResult:
    """Read run_dir/*.dat and *.frd into the plain dicts of verifiers.ccx_io.

    Returns the facts: reactions, deflections, stresses - or ok=False
    with which file is missing and why.
    """
    raise NotImplementedError("sprint after the design freeze")


def run_verifiers(run_dir: Path, spec: BeamSpec) -> ToolResult:
    """Hand the sealed box to the college of judges (phase 1 CLI).

    The verdict list and the exit reason come back as the payload: this is
    the reward signal of the future RLVR loop (phase 4).
    """
    raise NotImplementedError("sprint after the design freeze")
