"""Tool tests: healthy calls produce artifacts, domain failures are verdicts."""
import pytest

from harness.schemas import BeamSpec
from harness.tools import (create_cad, extract_results, mesh,
                           run_verifiers, solve_fea)


def test_create_cad_exports_the_reference_beam(tmp_path):
    spec = BeamSpec()
    result = create_cad(spec, tmp_path)
    assert result.ok, result.reason
    assert result.tool == "create_cad"

    step = tmp_path / "beam.step"
    assert step.is_file() and step.stat().st_size > 0
    assert result.payload["step_path"] == str(step)

    # detect, never guess: the payload carries the checked geometry
    assert result.payload["volume_m3"] == pytest.approx(
        spec.L * spec.h * spec.b, rel=1e-6)
    bbox = result.payload["bbox"]
    assert bbox["x"] == pytest.approx([0.0, spec.L])   # axis 0 -> L
    assert bbox["y"] == pytest.approx([0.0, spec.h])   # height 0 -> h
    assert bbox["z"] == pytest.approx([0.0, spec.b])   # width 0 -> b


def test_create_cad_domain_failure_is_a_verdict(tmp_path, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("kernel exploded")

    monkeypatch.setattr("cadquery.exporters.export", boom)
    result = create_cad(BeamSpec(), tmp_path)
    assert not result.ok
    assert "kernel exploded" in result.reason
    assert not (tmp_path / "beam.step").exists()


def test_mesh_missing_step_is_a_verdict(tmp_path):
    result = mesh(tmp_path / "nope.step", BeamSpec(), tmp_path)
    assert not result.ok
    assert "no STEP file" in result.reason


@pytest.mark.parametrize("elem_type", ["C3D8", "C3D8R"])
def test_mesh_declares_the_requested_element_type(tmp_path, elem_type):
    # same mesh, different *ELEMENT declaration: the phase-0 lesson
    spec = BeamSpec(elem_size=0.05, elem_type=elem_type)
    assert create_cad(spec, tmp_path).ok
    result = mesh(tmp_path / "beam.step", spec, tmp_path)
    assert result.ok, result.reason
    text = (tmp_path / "mesh.inp").read_text()
    assert f"*ELEMENT, TYPE={elem_type}, ELSET=EALL" in text
    for name in ("NSUPP0", "NSUPP1", "FMID", "NANCH1", "NANCH3"):
        assert f"*NSET, NSET={name}" in text
    assert result.payload["sets"]["FMID"] == result.payload["nz"] + 1


def test_solve_fea_refuses_an_incomplete_mesh(tmp_path):
    fake = tmp_path / "mesh.inp"
    fake.write_text("*NODE, NSET=NALL\n1, 0.0, 0.0, 0.0\n"
                    "*ELEMENT, TYPE=C3D8, ELSET=EALL\n1, 1, 1, 1, 1, 1, 1, 1, 1\n"
                    "*NSET, NSET=NSUPP0\n1\n")
    result = solve_fea(fake, BeamSpec(), tmp_path)
    assert not result.ok
    assert "NSET=FMID" in result.reason      # names what is missing


def test_extract_results_empty_box_is_a_verdict(tmp_path):
    result = extract_results(tmp_path)
    assert not result.ok
    assert "found 0 .dat and 0 .frd" in result.reason


def test_run_verifiers_malformed_box_raises(tmp_path):
    # sealed-box rule: not exactly one .dat/.frd is a wiring error
    (tmp_path / "a.dat").write_text("x")
    (tmp_path / "b.dat").write_text("x")
    (tmp_path / "a.frd").write_text("x")
    with pytest.raises(ValueError):
        run_verifiers(tmp_path, BeamSpec())


def test_full_chain_college_passes_on_the_reference_beam(tmp_path):
    spec = BeamSpec(elem_size=0.02, elem_type="C3D8")
    assert create_cad(spec, tmp_path).ok
    assert mesh(tmp_path / "beam.step", spec, tmp_path).ok
    solved = solve_fea(tmp_path / "mesh.inp", spec, tmp_path)
    assert solved.ok, solved.reason
    facts = extract_results(tmp_path)
    assert facts.ok, facts.reason
    assert abs(facts.payload["reactions_fy"]["NSUPP0"] - 500.0) < 1.0

    verdict = run_verifiers(tmp_path, spec)
    assert verdict.ok, verdict.reason
    assert all(v["ok"] for v in verdict.payload["verdicts"])


def test_full_chain_coarse_c3d8_is_rejected_by_the_college(tmp_path):
    # phase-0 locking lesson, end to end: the solver succeeds, the judges say no
    spec = BeamSpec(elem_size=0.1, elem_type="C3D8")
    assert create_cad(spec, tmp_path).ok
    assert mesh(tmp_path / "beam.step", spec, tmp_path).ok
    solved = solve_fea(tmp_path / "mesh.inp", spec, tmp_path)
    assert solved.ok, solved.reason

    verdict = run_verifiers(tmp_path, spec)
    assert not verdict.ok
    failed = {v["judge"] for v in verdict.payload["verdicts"] if not v["ok"]}
    assert "bounds" in failed
