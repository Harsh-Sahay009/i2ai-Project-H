"""What differs on Windows: no fcntl, git may be missing, and text files default to the locale's code page."""
from __future__ import annotations

import ast
import subprocess
import sys
import textwrap
from pathlib import Path

from itemizer import pipeline
from itemizer.bootstrap import data

ROOT = Path(__file__).resolve().parents[1]


def test_the_spend_ledger_locks_without_fcntl(tmp_path):
    script = textwrap.dedent(f"""
        import sys, types
        sys.modules["fcntl"] = None  # as on Windows
        import subprocess, itemizer.providers  # before the stand-in below, which would make them take their Windows paths
        calls = []
        sys.modules["msvcrt"] = types.SimpleNamespace(LK_LOCK=1, LK_UNLCK=0, locking=lambda fd, mode, n: calls.append((mode, n)))
        import itemizer.paid as paid
        del sys.modules["msvcrt"]
        with open({str(tmp_path / "ledger.lock")!r}, "a+") as handle:
            paid._lock(handle)
            paid._unlock(handle)
        assert calls == [(1, 1), (0, 1)], calls
        import itemizer.cli, itemizer.ui.app, itemizer.algorithm_comparison  # every entry point loads
    """)
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 0, done.stderr[-2000:]


def test_a_machine_without_git_still_works(tmp_path, monkeypatch):
    def no_git(*args, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(data.subprocess, "run", no_git)
    monkeypatch.setattr(pipeline.subprocess, "run", no_git)
    data.Workspace(data.Config(source_file="export.xlsx"), tmp_path)  # a ZIP download: nothing can track the folder
    assert pipeline._code_identity(tmp_path)[1:] == ("no-git", False)


def test_text_files_are_read_and_written_as_utf8():
    lazy = []
    for path in sorted((ROOT / "src" / "itemizer").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("read_text", "write_text")
                    and not any(keyword.arg == "encoding" for keyword in node.keywords)):
                lazy.append(f"{path.relative_to(ROOT).as_posix()}:{node.lineno}")
    assert lazy == []
