"""Install the small models behind Analysis > Entities, Network and Translation (the app can also do this itself).

    python tools/get_language_models.py                    everything (about 350 MB)
    python tools/get_language_models.py names places       only these parts: names, places, fr, de

Files go to %LOCALAPPDATA%/PageTurner/engines/language (or deep_read_dir, if you set it in Settings).
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pageturner import language_models as lm                              # noqa: E402
from pageturner.settings import CFG_PATH, read_json                  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("parts", nargs="*", metavar="part", help=f"any of: {', '.join(lm.PARTS)}")
    a = ap.parse_args()
    if bad := [p for p in a.parts if p not in lm.PARTS]:
        ap.error(f"unknown part: {', '.join(bad)}")
    cfg = read_json(CFG_PATH) or {}
    todo = lm.missing(cfg, a.parts or list(lm.PARTS))
    if todo:
        lm.install(cfg, todo, lambda text, done, total: print(f"\r  {text or 'Done':42} {done:4} of {total} MB", end="", flush=True))
        print()
    print("Installed in", lm.folder(cfg))


if __name__ == "__main__":
    main()
