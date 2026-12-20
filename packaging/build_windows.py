"""Build the Windows x64 standalone GUI. Only named application assets are included."""
from importlib.metadata import distribution
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
NAME = "EvidenceOrbit-Windows-x64"


def main():
    if sys.platform != "win32" or platform.machine().upper() not in ("AMD64", "X86_64") or sys.maxsize <= 2**32:
        raise SystemExit("Use 64-bit Windows and 64-bit Python.")
    prefix = Path(sys.base_prefix)
    pkg = distribution("pyinstaller")
    with tempfile.TemporaryDirectory(prefix="orbit-") as tmp:
        licenses = Path(tmp) / "licenses.txt"
        docs = [ROOT / "LICENSE", ROOT / "THIRD_PARTY_NOTICES.md", prefix / "LICENSE.txt",
                next((prefix / "tcl").glob("tk*/license.terms")),
                pkg.locate_file(next(p for p in pkg.files if p.name == "COPYING.txt")),
                ROOT / "packaging" / "openssl.txt"]
        licenses.write_text("\n\n".join(p.read_text(encoding="utf-8",errors="replace") for p in docs),
                            encoding="utf-8")
        subprocess.run([
            sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile",
            "--windowed", "--noupx", "--name", NAME, "--workpath", tmp, "--specpath", tmp,
            "--paths", str(ROOT), "--distpath", str(ROOT / "dist"),
            "--icon", str(ROOT / "scripts/orbit.ico"),
            "--version-file", str(ROOT / "packaging/version.txt"),
            "--add-data", str(ROOT / "scripts/reader.html") + ":scripts",
            "--add-data", str(ROOT / "scripts/orbit.ico") + ":scripts",
            "--add-data", str(licenses) + ":scripts",
            "--exclude-module", "PIL", "--exclude-module", "unittest",
            str(ROOT / "EvidenceOrbit.pyw")
        ], cwd=ROOT, check=True)
    target = ROOT / "dist" / f"{NAME}.exe"
    subprocess.run([str(target), "--self-test"], cwd=ROOT, check=True, timeout=90,
                   env={**os.environ,"PATH":os.environ["SystemRoot"] + r"\System32"})
    print("Verified", target.name)


if __name__ == "__main__":
    main()
