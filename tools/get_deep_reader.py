"""Install the deep reader for PageTurner. Settings has a button that does the same.

    python tools/get_deep_reader.py                      download everything (about 1.4 GB)
    python tools/get_deep_reader.py --model qwen         the other model, Qwen3-VL 2B (about 2.3 GB): choose it in Settings too
    python tools/get_deep_reader.py --models-from DIR    copy the two .gguf files from DIR (searched recursively,
                                                         e.g. a Hugging Face cache) instead of downloading them
    python tools/get_deep_reader.py --dest DIR           install somewhere else (then set deep_read_dir to it)

Files go to %LOCALAPPDATA%/PageTurner/engines (llama/, and glm/ or qwen/) - outside the app folder, which may be synced. See deep_install.py for
where they come from and how they are checked.
"""
import argparse, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pageturner.deep_install import get_llama, get_models  # noqa: E402
from pageturner.deep_read import MODELS, default_engine_dir  # noqa: E402

_said = [""]


def show(text, done, total):
    if text != _said[0]:
        print(("\n" if _said[0] else "") + f"  {text}", end="", flush=True)
        _said[0] = text
    if done:
        print(f"\r  {text}: {done / total:5.1%} of {total / 1000:.2f} GB", end="", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dest", default=str(default_engine_dir()))
    ap.add_argument("--model", choices=list(MODELS), default=next(iter(MODELS)))
    ap.add_argument("--models-from", default=None)
    a = ap.parse_args()
    dest = Path(a.dest)
    try:
        get_llama(dest, show)
        get_models(dest, a.model, a.models_from, show)
    except OSError as e:                          # also no connection, and a disk that is full
        sys.exit(f"\nNot finished: {e}")
    print(f"\nDone: {dest}")


if __name__ == "__main__":
    main()
