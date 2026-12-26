"""Install the deep reader (Qwen3-VL 2B run by llama.cpp) for PageTurner.

    python tools/get_deep_reader.py                      download everything (about 2.3 GB)
    python tools/get_deep_reader.py --models-from DIR    copy the two .gguf files from DIR (searched recursively,
                                                         e.g. a Hugging Face cache) instead of downloading them
    python tools/get_deep_reader.py --dest DIR           install somewhere else (then set deep_read_dir to it)

Files go to %LOCALAPPDATA%/PageTurner/engines (llama/ and qwen/) - outside the app folder, which may be synced.
Downloads resume if interrupted. They are fixed versions, and each is checked against its published fingerprint (SHA-256)
before it is used: one that does not match is deleted. Nothing personal is sent anywhere: these are plain file downloads from GitHub
(llama.cpp release) and Hugging Face (the Qwen model).
"""
import argparse, hashlib, shutil, sys, urllib.error, urllib.request, zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from deep_read import FILES, default_engine_dir  # noqa: E402

# to move to a newer version, change the address and the fingerprint together (GitHub and Hugging Face both show it)
LLAMA = ("https://github.com/ggml-org/llama.cpp/releases/download/b13579/llama-b13579-bin-win-cpu-x64.zip",
         "3b7c4304e8dfd557af9f7d7c935d54409ee01ac464c06b79504132274660904a")
MODEL_URL = "https://huggingface.co/Qwen/Qwen3-VL-2B-Instruct-GGUF/resolve/52d6c8ffea26cc873ac5ad116f8631268d7eb503/{name}"
MODEL_SHA = {"model": "1e8db19207c8ce0733ddd78c2eff8a9e22c27c82f4443df94c25792ed8fe04f2",
             "mmproj": "f9a68fabba69c3b81e153367b2c7521030b0fa8bb0de400c9599c8e6725f9c82"}
UA = {"User-Agent": "PageTurner-setup"}


def fingerprint(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def download(url, dest, sha):
    """Fetch url to dest, carrying on from a download that was cut short. dest only appears once it is whole and is what
    was expected; anything else raises OSError."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    have = part.stat().st_size if part.exists() else 0
    req = urllib.request.Request(url, headers={**UA, **({"Range": f"bytes={have}-"} if have else {})})
    try:
        r = urllib.request.urlopen(req, timeout=60)
    except urllib.error.HTTPError as e:
        if e.code != 416 or not have:            # 416: there is nothing after what is here already, so it only needs checking
            raise
        r = None
    if r:
        _save(r, part, have, dest.name)
    print(f"  checking {dest.name}")
    if fingerprint(part) != sha:
        part.unlink()
        raise OSError(f"{dest.name} is not the file expected, so it was deleted. Run this again to download it afresh.")
    part.replace(dest)


def _save(r, part, have, name):
    with r:
        mode = "ab" if have and r.status == 206 else "wb"
        done = have if mode == "ab" else 0
        total = done + int(r.headers.get("Content-Length") or 0)
        with open(part, mode) as f:
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                f.write(b)
                done += len(b)
                if total:
                    print(f"\r  {name}: {done / total:5.1%} of {total / 1e9:.2f} GB", end="", flush=True)
    print()
    if total and done < total:
        raise OSError(f"The download of {name} was cut short. Run this again to carry on from there.")


def get_llama(dest):
    server = dest / FILES["server"][0] / FILES["server"][1]
    if server.exists():
        print("llama.cpp: already installed")
        return
    url, sha = LLAMA
    print(f"llama.cpp: {url.rsplit('/', 1)[1]}")
    z = dest / "llama-b13579.zip"                 # named by version: never carries on from part of another one
    download(url, z, sha)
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
            if found and fingerprint(found) != MODEL_SHA[key]:
                print(f"{name}: the copy in {found.parent} is a different version, so it is not used")
            elif found:
                target.parent.mkdir(parents=True, exist_ok=True)
                print(f"{name}: copying from {found}")
                shutil.copyfile(found.resolve(), target)
                continue
        print(f"{name}: downloading")
        download(MODEL_URL.format(name=name), target, MODEL_SHA[key])


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dest", default=str(default_engine_dir()))
    ap.add_argument("--models-from", default=None)
    a = ap.parse_args()
    dest = Path(a.dest)
    try:
        get_llama(dest)
        get_models(dest, a.models_from)
    except OSError as e:                          # also no connection, and a disk that is full
        sys.exit(f"\nNot finished: {e}")
    print(f"Done: {dest}")


if __name__ == "__main__":
    main()
