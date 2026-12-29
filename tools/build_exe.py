"""Make PageTurner-VERSION-windows.zip: PageTurner as a program, for people without Python. GitHub does this for every version
(.github/workflows/release.yml); to do it here:

    pip install -r requirements-build.txt
    python tools/build_exe.py [folder]          (default: dist)

The program is tried before it is zipped (app.py --check). Google's adb is not in it: PageTurner downloads that when it is needed.
"""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main():
    from pageturner.settings import VERSION
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("out", nargs="?", default=str(ROOT / "dist"))
    out = Path(ap.parse_args().out).resolve()
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN", "--distpath", str(out), "--workpath", str(out / "work"),
                    str(ROOT / "tools" / "pageturner.spec")], check=True)
    said = out / "check.txt"
    said.unlink(missing_ok=True)
    r = subprocess.run([str(out / "PageTurner" / "PageTurner.exe"), "--check", str(said)], timeout=300)
    print(said.read_text(encoding="utf-8") if said.exists() else "The program did not start.")
    if r.returncode or not said.exists():
        sys.exit("The program does not work, so it was not zipped.")
    z = shutil.make_archive(str(out / f"PageTurner-{VERSION}-windows"), "zip", out, "PageTurner")
    print(f"{z}: {Path(z).stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
