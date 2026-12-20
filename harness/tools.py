"""The five tools of the FEA agent: create_cad -> mesh -> solve_fea ->
extract_results -> run_verifiers.

Each tool takes what the previous one produced, inside one sealed run box,
and returns a ToolResult. Domain failures are ok=False + reason: the agent
replans (2.4), nothing crashes the loop. Wiring errors (missing dependency,
malformed run box) raise ValueError.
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
    (C3D8 fully integrated vs C3D8R reduced: same mesh, different
    *ELEMENT declaration - locking vs deceptive coarse-mesh accuracy).
    Both are honored, never hardcoded.

    The box is meshed with transfinite hexes. Node sets are
    reconstituted geometrically from node coordinates, never trusted
    from STEP names: NSUPP0 (face x=0), NSUPP1 (face x=L), FMID (top
    edge x=L/2, y=h), NANCH1/NANCH3 (rigid-body anchors). Every set is
    verified (non-empty, expected counts) before ok=True.
    """
    try:
        import gmsh
    except ImportError as exc:
        raise ValueError("mesh requires gmsh (pip install gmsh)") from exc

    step_path = Path(step_path)
    run_dir = Path(run_dir)
    if not step_path.is_file():
        return ToolResult(tool="mesh", ok=False,
                          reason=f"no STEP file at {step_path}")
    run_dir.mkdir(parents=True, exist_ok=True)

    try:
        gmsh.initialize()
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.occ.importShapes(str(step_path))
        gmsh.model.occ.synchronize()

        # detect, never guess: the solid must carry the case conventions
        tol = 1e-6 * max(spec.L, spec.h, spec.b)
        got = gmsh.model.getBoundingBox(-1, -1)
        expected = (0.0, 0.0, 0.0, spec.L, spec.h, spec.b)
        if any(abs(g - e) > tol for g, e in zip(got, expected)):
            return ToolResult(tool="mesh", ok=False,
                              reason=f"STEP bounding box {got} != "
                                     f"conventions {expected}")

        # structured hex mesh; nx even guarantees a node plane at x = L/2,
        # ny/nz >= 2 guarantee mid-face nodes for the NANCH anchors
        nx = max(2, round(spec.L / spec.elem_size))
        nx += nx % 2
        ny = max(2, round(spec.h / spec.elem_size))
        nz = max(2, round(spec.b / spec.elem_size))
        for dim, tag in gmsh.model.getEntities(1):
            bx = gmsh.model.getBoundingBox(dim, tag)
            extents = (bx[3] - bx[0], bx[4] - bx[1], bx[5] - bx[2])
            n = (nx, ny, nz)[extents.index(max(extents))] + 1
            gmsh.model.mesh.setTransfiniteCurve(tag, n)
        for dim, tag in gmsh.model.getEntities(2):
            gmsh.model.mesh.setTransfiniteSurface(tag)
            gmsh.model.mesh.setRecombine(2, tag)
        for dim, tag in gmsh.model.getEntities(3):
            gmsh.model.mesh.setTransfiniteVolume(tag)
        gmsh.model.mesh.generate(3)

        node_tags, coords, _ = gmsh.model.mesh.getNodes()
        elem_types, _, elem_nodes = gmsh.model.mesh.getElements(3)
        if list(elem_types) != [5]:
            return ToolResult(tool="mesh", ok=False,
                              reason=f"expected only 8-node hexes (gmsh type 5), "
                                     f"got element types {list(elem_types)}")
        conn = elem_nodes[0]
        elements = [conn[i:i + 8] for i in range(0, len(conn), 8)]

        new_id = {t: i + 1 for i, t in enumerate(node_tags)}
        xyz = {new_id[t]: (coords[3 * i], coords[3 * i + 1], coords[3 * i + 2])
               for i, t in enumerate(node_tags)}

        # node sets reconstituted geometrically from coordinates
        def near(a, b):
            return abs(a - b) <= tol

        supp0 = [n for n, (x, _, _) in xyz.items() if near(x, 0.0)]
        supp1 = [n for n, (x, _, _) in xyz.items() if near(x, spec.L)]
        fmid = [n for n, (x, y, _) in xyz.items()
                if near(x, spec.L / 2) and near(y, spec.h)]

        def nearest(target):
            return min(xyz, key=lambda n: sum((c - t) ** 2
                                              for c, t in zip(xyz[n], target)))

        nanch1 = nearest((0.0, spec.h / 2, spec.b / 2))
        nanch3 = nearest((0.0, 0.0, 0.0))

        # verify every set before claiming success
        problems = []
        if len(supp0) != (ny + 1) * (nz + 1):
            problems.append(f"NSUPP0 has {len(supp0)} nodes, "
                            f"expected {(ny + 1) * (nz + 1)}")
        if len(supp1) != len(supp0):
            problems.append(f"NSUPP1 has {len(supp1)} nodes vs NSUPP0 {len(supp0)}")
        if len(fmid) != nz + 1:
            problems.append(f"FMID has {len(fmid)} nodes, expected {nz + 1}")
        if nanch1 == nanch3:
            problems.append("NANCH1 and NANCH3 coincide")
        if problems:
            return ToolResult(tool="mesh", ok=False, reason="; ".join(problems))

        lines = ["*HEADING", "fea-agent harness mesh (gmsh) - SI units",
                 "*NODE, NSET=NALL"]
        for n in sorted(xyz):
            x, y, z = xyz[n]
            lines.append(f"{n}, {x:.6e}, {y:.6e}, {z:.6e}")
        lines.append(f"*ELEMENT, TYPE={spec.elem_type}, ELSET=EALL")
        for k, el in enumerate(elements, start=1):
            lines.append(f"{k}, " + ", ".join(str(new_id[t]) for t in el))
        for name, nodes in (("NSUPP0", supp0), ("NSUPP1", supp1),
                            ("FMID", fmid), ("NANCH1", [nanch1]),
                            ("NANCH3", [nanch3])):
            lines.append(f"*NSET, NSET={name}")
            lines.extend(str(n) for n in sorted(nodes))
        mesh_inp = run_dir / "mesh.inp"
        mesh_inp.write_text("\n".join(lines) + "\n")

        return ToolResult(
            tool="mesh", ok=True,
            reason=f"mesh.inp: {len(elements)} {spec.elem_type} elements, "
                   f"{len(xyz)} nodes (nx={nx}, ny={ny}, nz={nz})",
            payload={"mesh_inp": str(mesh_inp), "nodes": len(xyz),
                     "elements": len(elements), "nx": nx, "ny": ny, "nz": nz,
                     "sets": {"NSUPP0": len(supp0), "NSUPP1": len(supp1),
                              "FMID": len(fmid)}})
    except Exception as exc:
        return ToolResult(tool="mesh", ok=False, reason=f"gmsh failed: {exc}")
    finally:
        gmsh.finalize()


def solve_fea(mesh_inp: Path, spec: BeamSpec, run_dir: Path,
             timeout: float = 120.0) -> ToolResult:
    """Assemble the full deck (material, BCs, load, output requests) around
    mesh.inp, then run ccx in run_dir with a timeout (task 2.2).

    The deck tail mirrors the proven phase-0 script: supports NSUPP0/NSUPP1
    blocked along y, NANCH1/NANCH3 kill the rigid-body modes, the load is
    spread over every FMID node (no point singularity), and the output
    requests are exactly what the college reads (.dat: U on FMID, RF totals
    on the supports; .frd: U and S fields).

    On solver failure: ok=False with the tail of stderr, never a raise.
    A missing ccx binary is a wiring error and raises ValueError.
    """
    import subprocess
    import time

    mesh_inp = Path(mesh_inp)
    run_dir = Path(run_dir)
    if not mesh_inp.is_file():
        return ToolResult(tool="solve_fea", ok=False,
                          reason=f"no mesh at {mesh_inp}")
    text = mesh_inp.read_text()
    if not text.endswith("\n"):
        text += "\n"

    # detect, never guess: the mesh must fulfill its contract
    required = ("*NODE", "*ELEMENT", "ELSET=EALL", "NSET=NSUPP0",
                "NSET=NSUPP1", "NSET=FMID", "NSET=NANCH1", "NSET=NANCH3")
    missing = [k for k in required if k not in text]
    if missing:
        return ToolResult(tool="solve_fea", ok=False,
                          reason=f"mesh.inp misses {missing}: "
                                 f"the mesh contract is not fulfilled")

    # count the FMID nodes to spread the load over all of them
    lines = text.splitlines()
    n_fmid = 0
    for i, ln in enumerate(lines):
        if ln.strip() == "*NSET, NSET=FMID":
            j = i + 1
            while j < len(lines) and not lines[j].lstrip().startswith("*"):
                n_fmid += len([p for p in lines[j].split(",") if p.strip()])
                j += 1
            break
    if n_fmid == 0:
        return ToolResult(tool="solve_fea", ok=False,
                          reason="FMID set is empty: nothing to load")

    p_node = -spec.P / n_fmid
    deck = (
        "*MATERIAL, NAME=STEEL\n"
        "*ELASTIC\n"
        f"{spec.E:.1f}, {spec.nu}\n"
        "*SOLID SECTION, ELSET=EALL, MATERIAL=STEEL\n"
        "*BOUNDARY\n"
        "NSUPP0, 2, 2, 0.0\n"
        "NSUPP1, 2, 2, 0.0\n"
        "NANCH1, 1, 1, 0.0\n"
        "NANCH3, 3, 3, 0.0\n"
        "*STEP\n"
        "*STATIC\n"
        "*CLOAD\n"
        f"FMID, 2, {p_node:.6e}\n"
        "*NODE PRINT, NSET=FMID\n"
        "U\n"
        "*NODE PRINT, NSET=NSUPP0, TOTALS=YES\n"
        "RF\n"
        "*NODE PRINT, NSET=NSUPP1, TOTALS=YES\n"
        "RF\n"
        "*NODE FILE\n"
        "U\n"
        "*EL FILE\n"
        "S\n"
        "*END STEP\n"
    )

    run_dir.mkdir(parents=True, exist_ok=True)
    for stale in run_dir.glob("job.*"):     # a re-solve replaces its outputs
        if stale.suffix != ".inp":
            stale.unlink()
    (run_dir / "job.inp").write_text(text + deck)

    t0 = time.monotonic()
    try:
        proc = subprocess.run(["ccx", "-i", "job"], cwd=run_dir,
                              capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError as exc:
        raise ValueError(
            "solve_fea requires ccx (CalculiX) on PATH") from exc
    except subprocess.TimeoutExpired:
        return ToolResult(tool="solve_fea", ok=False,
                          reason=f"ccx exceeded the {timeout:.0f}s timeout "
                                 f"(process killed)")
    dt = time.monotonic() - t0
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-500:]
        return ToolResult(tool="solve_fea", ok=False,
                          reason=f"ccx exited {proc.returncode} after "
                                 f"{dt:.1f}s: {tail}")

    dat, frd = run_dir / "job.dat", run_dir / "job.frd"
    unusable = [f.name for f in (dat, frd)
                if not f.is_file() or f.stat().st_size == 0]
    if unusable:
        return ToolResult(tool="solve_fea", ok=False,
                          reason=f"ccx exited 0 but produced no usable "
                                 f"{unusable}")
    return ToolResult(tool="solve_fea", ok=True,
                      reason=f"ccx solved in {dt:.1f}s",
                      payload={"dat": str(dat), "frd": str(frd),
                               "seconds": round(dt, 2)})


def extract_results(run_dir: Path) -> ToolResult:
    """Read run_dir/*.dat and *.frd into the plain dicts of verifiers.ccx_io.

    Returns the facts: reactions, deflections, stresses - or ok=False
    with which file is missing and why. A box that does not contain
    exactly one .dat and one .frd is reported with the detected counts
    (detect, never guess).
    """
    from verifiers.ccx_io import read_dat, read_frd

    run_dir = Path(run_dir)
    dats = sorted(run_dir.glob("*.dat"))
    frds = sorted(run_dir.glob("*.frd"))
    if len(dats) != 1 or len(frds) != 1:
        return ToolResult(tool="extract_results", ok=False,
                          reason=f"expected exactly one .dat and one .frd "
                                 f"in {run_dir}, found {len(dats)} .dat "
                                 f"and {len(frds)} .frd")
    try:
        d = read_dat(dats[0])
        read_frd(frds[0])          # parsed for validity; judged by run_verifiers
    except ValueError as exc:
        return ToolResult(tool="extract_results", ok=False,
                          reason=f"unparseable solver output: {exc}")

    sets = d.get("sets", {})
    absent = [s for s in ("NSUPP0", "NSUPP1", "FMID") if s not in sets]
    if absent:
        return ToolResult(tool="extract_results", ok=False,
                          reason=f"no {absent} block in {dats[0].name}: "
                                 f"the deck did not request these outputs")
    reactions = {s: sets[s]["total_force"][1] for s in ("NSUPP0", "NSUPP1")}
    disp = sets["FMID"]["displacements"]
    deflection = max(abs(v[1]) for v in disp.values())
    return ToolResult(tool="extract_results", ok=True,
                      reason=f"facts extracted from {dats[0].name} + "
                             f"{frds[0].name}",
                      payload={"reactions_fy": reactions,
                               "deflection_m": deflection,
                               "dat": str(dats[0]), "frd": str(frds[0])})


def run_verifiers(run_dir: Path, spec: BeamSpec) -> ToolResult:
    """Hand the sealed box to the college of judges (phase 1 CLI).

    The verdict list and the exit reason come back as the payload: this is
    the reward signal of the future RLVR loop (phase 4). A malformed run
    box (not exactly one .dat and one .frd) is a wiring error: the college
    raises ValueError, per the sealed-box rule.
    """
    from verifiers.cli import run_checks

    beam = {"P": spec.P, "L": spec.L, "E": spec.E, "b": spec.b, "h": spec.h}
    all_ok, verdicts = run_checks(Path(run_dir), beam=beam)
    reason = ("all judges PASS" if all_ok else
              "FAIL: " + " | ".join(f"{n}: {r}" for n, ok, r in verdicts
                                    if not ok))
    return ToolResult(tool="run_verifiers", ok=all_ok, reason=reason,
                      payload={"all_ok": all_ok,
                               "verdicts": [{"judge": n, "ok": ok,
                                             "reason": r}
                                            for n, ok, r in verdicts]})
