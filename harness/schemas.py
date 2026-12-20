"""Typed contracts for the five agent tools (phase 2, task 2.1).

Design rules, carried over from phase 1:
- tools never raise domain errors at the agent: they return a ToolResult
  with ok=False and a quantified reason the model can read and act on;
- every quantity is SI, validated at the door: the mm<->m poison of
  phase 1 dies here, before any file is written.
"""
from typing import Any, Literal

from pydantic import BaseModel, Field, PositiveFloat


class BeamSpec(BaseModel):
    """The beam case, SI units. Defaults = the phase-0 reference beam."""
    L: PositiveFloat = 1.0             # length (m)
    b: PositiveFloat = 0.1             # width (m)
    h: PositiveFloat = 0.1             # height (m)
    E: PositiveFloat = 2.1e11          # Young modulus (Pa)
    nu: float = Field(0.3, gt=-1.0, lt=0.5)   # Poisson ratio, physical range
    P: PositiveFloat = 1000.0          # total applied load (N)
    elem_size: PositiveFloat = 0.008    # target mesh size (m)
    elem_type: Literal["C3D8", "C3D8R"] = "C3D8"   # hex formulation, phase-0 lessons


class ToolResult(BaseModel):
    """Uniform envelope for every tool call: the agent reads this, or nothing."""
    tool: str
    ok: bool
    reason: str = ""                   # quantified when it fails
    payload: dict[str, Any] = Field(default_factory=dict)
