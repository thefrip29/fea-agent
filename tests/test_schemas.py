"""Contract tests: garbage is refused at the door, the five tools exist."""
import pytest

from harness import tools
from harness.schemas import BeamSpec, ToolResult


def test_default_beam_is_the_reference_case():
    s = BeamSpec()
    assert s.E == 2.1e11 and s.P == 1000.0 and s.L == 1.0


def test_negative_dimension_is_refused():
    with pytest.raises(Exception):
        BeamSpec(L=-1.0)


def test_poisson_stays_physical():
    with pytest.raises(Exception):
        BeamSpec(nu=0.5)       # incompressible: out of range
    BeamSpec(nu=0.49)          # nearly incompressible: allowed


def test_toolresult_envelope():
    r = ToolResult(tool="solve_fea", ok=False, reason="ccx exited 1")
    assert not r.ok and r.tool == "solve_fea" and r.payload == {}


def test_the_five_tools_are_declared_and_documented():
    for name in ("create_cad", "mesh", "solve_fea",
                 "extract_results", "run_verifiers"):
        fn = getattr(tools, name)
        assert fn.__doc__.strip(), f"{name} must carry its contract"
