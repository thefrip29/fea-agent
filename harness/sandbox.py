"""Sandbox helpers (task 2.2): every run gets its own isolated box.

The tools only ever write inside the run_dir they are given; this module
makes that isolation concrete: a fresh, unique, empty directory per run,
so one run can never read or overwrite another run's artifacts.
"""
import tempfile
from pathlib import Path


def fresh_run_dir(root: Path) -> Path:
    """Create a unique empty run box under root and return its path."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="run_", dir=root))
