"""Tool tests: healthy calls produce artifacts, domain failures are verdicts."""
import pytest

from harness.schemas import BeamSpec
from harness.tools import create_cad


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
