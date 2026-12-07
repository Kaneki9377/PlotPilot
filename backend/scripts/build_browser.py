"""Add the Python side to a static build of the frontend, so PlotPilot runs entirely in the browser.

Used by the GitHub Pages workflow (.github/workflows/pages.yml) after `npm run build` with VITE_BROWSER=1.
It copies into the built site (frontend/dist):

  pyodide/      the parts of a Pyodide release that PlotPilot needs: Python compiled to WebAssembly and
                the packages pandas, numpy, FastAPI, pydantic and scikit-learn (with their dependencies)
  py/app.zip    the plotpilot package plus the pure-Python libraries in requirements-browser.txt
                (downloaded from PyPI; pycountry's translations are left out, only country codes are used)

Usage (from the backend folder):
    python scripts/build_browser.py --pyodide /path/to/pyodide --dist ../frontend/dist

--pyodide is an unpacked Pyodide release (pyodide-<version>.tar.bz2 from github.com/pyodide/pyodide/releases).
"""
import argparse
import io
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]          # backend/
CORE = ["pyodide.js", "pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip",
        "pyodide-lock.json"]
PACKAGES = ["pandas", "fastapi", "scikit-learn"]     # loaded by frontend/public/pyworker.js
SKIP_IN_APP = ("tests", "__pycache__", "data")


def norm(name: str) -> str:
    return name.lower().replace("_", "-")


def needed(lock: dict, names: list[str]) -> set[str]:
    pkgs = {norm(k): k for k in lock["packages"]}
    out: set[str] = set()

    def visit(n):
        n = norm(n)
        if n in out or n not in pkgs:
            return
        out.add(n)
        for d in lock["packages"][pkgs[n]].get("depends", []):
            visit(d)
    for n in names:
        visit(n)
    return {pkgs[n] for n in out}


def copy_pyodide(src: Path, dest: Path) -> int:
    dest.mkdir(parents=True, exist_ok=True)
    for f in CORE:
        shutil.copy2(src / f, dest / f)
    lock = json.loads((src / "pyodide-lock.json").read_text())
    total = 0
    for name in sorted(needed(lock, PACKAGES)):
        f = lock["packages"][name]["file_name"]
        shutil.copy2(src / f, dest / f)
        total += (src / f).stat().st_size
    return total


def build_app_zip(dest: Path) -> int:
    dest.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        pkg = ROOT / "plotpilot"
        for f in sorted(pkg.rglob("*.py")):
            if not any(part in SKIP_IN_APP for part in f.relative_to(pkg).parts):
                z.write(f, Path("plotpilot") / f.relative_to(pkg))
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, "-m", "pip", "download", "--no-deps", "--only-binary=:all:", "-q",
                            "-r", str(ROOT / "requirements-browser.txt"), "-d", tmp], check=True)
            for wheel in sorted(Path(tmp).glob("*.whl")):
                with zipfile.ZipFile(wheel) as w:
                    for info in w.infolist():
                        if info.is_dir() or "/locales/" in info.filename or "/tests/" in info.filename:
                            continue
                        z.writestr(info.filename, w.read(info))
    dest.write_bytes(buf.getvalue())
    return len(buf.getvalue())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pyodide", required=True, help="unpacked Pyodide release folder")
    ap.add_argument("--dist", default=str(ROOT.parent / "frontend" / "dist"))
    a = ap.parse_args()
    dist = Path(a.dist)
    if not (dist / "index.html").exists():
        sys.exit(f"{dist} has no index.html: run `npm run build` in frontend first (with VITE_BROWSER=1).")
    n = copy_pyodide(Path(a.pyodide), dist / "pyodide")
    m = build_app_zip(dist / "py" / "app.zip")
    (dist / ".nojekyll").write_text("")          # GitHub Pages: serve every file as it is
    print(f"pyodide packages {n / 1e6:.1f} MB, app.zip {m / 1e6:.1f} MB -> {dist}")


if __name__ == "__main__":
    main()
