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
    x = beam axis (0 -> L), y = height (0 -> h), z = width (0 -> b),
    corner at the origin, load along -y at x = L/2, top edge.

    Detect, never guess: the exported solid is checked (bounding box,
    volume vs L*h*b, non-empty STEP) before ok=True. Domain failures
    come back as ok=False + reason; a missing cadquery install is a
    wiring error and raises ValueError.
    """
    try:
        import cadquery as cq
    except ImportError as exc:
        raise ValueError(
            "create_cad requires cadquery (pip install cadquery)"
        ) from exc

    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    step_path = run_dir / "beam.step"
    try:
        solid = cq.Workplane("XY").box(
            spec.L, spec.h, spec.b, centered=(False, False, False)
        )
        shape = solid.val()
        cq.exporters.export(shape, str(step_path))
    except Exception as exc:
        return ToolResult(tool="create_cad", ok=False,
                          reason=f"cadquery build/export failed: {exc}")

    if not step_path.is_file() or step_path.stat().st_size == 0:
        return ToolResult(tool="create_cad", ok=False,
                          reason=f"no usable STEP file at {step_path}")

    box = shape.BoundingBox()
    expected = {"x": (0.0, spec.L), "y": (0.0, spec.h), "z": (0.0, spec.b)}
    actual = {"x": (box.xmin, box.xmax),
              "y": (box.ymin, box.ymax),
              "z": (box.zmin, box.zmax)}
    for axis, (lo, hi) in expected.items():
        if (abs(actual[axis][0] - lo) > 1e-9
                or abs(actual[axis][1] - hi) > 1e-9):
            return ToolResult(
                tool="create_cad", ok=False,
                reason=f"bounding box {axis}={actual[axis]} "
                       f"!= expected {(lo, hi)}")

    volume = shape.Volume()
    ref_volume = spec.L * spec.h * spec.b
    if abs(volume - ref_volume) > 1e-6 * ref_volume:
        return ToolResult(tool="create_cad", ok=False,
                          reason=f"volume {volume:.6e} != L*h*b "
                                 f"{ref_volume:.6e}")

    return ToolResult(
        tool="create_cad", ok=True,
        reason=f"beam.step exported ({step_path.stat().st_size} bytes)",
        payload={"step_path": str(step_path),
                 "volume_m3": volume,
                 "bbox": {k: [lo, hi] for k, (lo, hi) in actual.items()}})


def mesh(step_path: Path, spec: BeamSpec, run_dir: Path) -> ToolResult:
    """Mesh beam.step with Gmsh and export run_dir/mesh.inp for CalculiX.

    The spec carries the two mesh choices the phase-0 campaign proved
    matter: elem_size (target size - call with decreasing sizes to build
    the refinement series the convergence judge eats) and elem_type
    (C3D8 fully integrated vs C3D8R reduced: locking vs deceptive
    coarse-mesh accuracy). Both must be supported, never hardcoded.

    Physical groups become node sets with the phase-0 names the college
    expects: NSUPP0, NSUPP1 (supports), FMID (loaded edge), plus NANCH
    anchors for the rigid body modes - reconstituted geometrically,
    never trusted from the STEP names.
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
