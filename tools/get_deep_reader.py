"""Install the deep reader (Qwen3-VL 2B run by llama.cpp) for PageTurner.

    python tools/get_deep_reader.py                      download everything (about 2.3 GB)
    python tools/get_deep_reader.py --models-from DIR    copy the two .gguf files from DIR (searched recursively,
                                                         e.g. a Hugging Face cache) instead of downloading them
    python tools/get_deep_reader.py --dest DIR           install somewhere else (then set deep_read_dir to it)

Files go to %LOCALAPPDATA%/PageTurner/engines (llama/ and qwen/) - outside the app folder, which may be synced.
Downloads resume if interrupted. Nothing personal is sent anywhere: these are plain file downloads from GitHub
(llama.cpp release) and Hugging Face (the Qwen model).
"""
import argparse, json, shutil, sys, urllib.request, zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from deep_read import FILES, default_engine_dir  # noqa: E402

LLAMA_API = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=10"
MODEL_URL = "https://huggingface.co/Qwen/Qwen3-VL-2B-Instruct-GGUF/resolve/main/{name}"
UA = {"User-Agent": "PageTurner-setup"}


def download(url, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    have = part.stat().st_size if part.exists() else 0
    req = urllib.request.Request(url, headers={**UA, **({"Range": f"bytes={have}-"} if have else {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        total = have + int(r.headers.get("Content-Length") or 0)
        mode = "ab" if have and r.status == 206 else "wb"
        done = have if mode == "ab" else 0
        with open(part, mode) as f:
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                f.write(b)
                done += len(b)
                if total:
                    print(f"\r  {dest.name}: {done / total:5.1%} of {total / 1e9:.2f} GB", end="", flush=True)
    print()
    part.replace(dest)


def get_llama(dest):
    server = dest / FILES["server"][0] / FILES["server"][1]
    if server.exists():
        print("llama.cpp: already installed")
        return
    releases = json.load(urllib.request.urlopen(urllib.request.Request(LLAMA_API, headers=UA), timeout=60))
    asset = next(a for r in releases for a in r["assets"] if a["name"].endswith("-bin-win-cpu-x64.zip"))
    print(f"llama.cpp: {asset['name']}")
    z = dest / "llama.zip"
    download(asset["browser_download_url"], z)
    with zipfile.ZipFile(z) as zf:
        zf.extractall(server.parent)
    z.unlink()


def get_models(dest, models_from=None):
    for key in ("model", "mmproj"):
        sub, name = FILES[key]
        target = dest / sub / name
        if target.exists():
            print(f"{name}: already installed")
            continue
        if models_from:
            found = next(Path(models_from).rglob(name), None)
            if found:
                target.parent.mkdir(parents=True, exist_ok=True)
                print(f"{name}: copying from {found}")
                shutil.copyfile(found.resolve(), target)
                continue
        print(f"{name}: downloading")
        download(MODEL_URL.format(name=name), target)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dest", default=str(default_engine_dir()))
    ap.add_argument("--models-from", default=None)
    a = ap.parse_args()
    dest = Path(a.dest)
    get_llama(dest)
    get_models(dest, a.models_from)
    print(f"Done: {dest}")


if __name__ == "__main__":
    main()
