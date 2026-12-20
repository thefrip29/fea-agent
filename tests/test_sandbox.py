"""Sandbox tests (task 2.2): every run gets its own isolated box."""
from harness.sandbox import fresh_run_dir


def test_fresh_run_dirs_are_unique_and_empty(tmp_path):
    a = fresh_run_dir(tmp_path)
    b = fresh_run_dir(tmp_path)
    assert a != b
    assert a.is_dir() and b.is_dir()
    assert list(a.iterdir()) == [] and list(b.iterdir()) == []
    assert a.parent == tmp_path and b.parent == tmp_path


def test_fresh_run_dir_creates_the_root_if_missing(tmp_path):
    root = tmp_path / "deep" / "runs"
    box = fresh_run_dir(root)
    assert box.is_dir() and box.parent == root
