#!/usr/bin/env python3
"""Run the safe local checks for Evidence Orbit."""
from __future__ import annotations
import py_compile
import subprocess
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
MODULES = ["build_site.py", "export_share.py", "llm_client.py", "radar_ops.py", "radar_llm_writer.py", "render_daily.py", "specials_ops.py", "specials_llm_writer.py", "tabloid_ops.py"]

def main() -> int:
    for module in MODULES:
        py_compile.compile(str(ROOT / module), doraise=True)
    steps = [
        [sys.executable, "radar_ops.py", "validate", "--sync-csv"],
        [sys.executable, "build_site.py"],
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
    ]
    for command in steps:
        result = subprocess.run(command, cwd=ROOT)
        if result.returncode:
            return result.returncode
    print("[OK] Evidence Orbit checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
