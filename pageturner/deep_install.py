"""Fetching the deep reader (one of deep_read.MODELS, run by llama.cpp), from Settings or with tools/get_deep_reader.py.

The files are fixed versions, and each is checked against its published fingerprint (SHA-256) before it is used: one that does not match is
deleted. A download that was cut short is carried on with the next time. Nothing personal is sent anywhere: these are plain file downloads
from GitHub (the llama.cpp release) and Hugging Face (the models).
"""
import hashlib
import shutil
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from pageturner.deep_read import MODELS, SERVER, chosen_model, engine_dir, model_paths

# to move to a newer version, change the address and the fingerprint together (GitHub and Hugging Face both show it)
LLAMA = ("https://github.com/ggml-org/llama.cpp/releases/download/b13579/llama-b13579-bin-win-cpu-x64.zip",
         "3b7c4304e8dfd557af9f7d7c935d54409ee01ac464c06b79504132274660904a")
MODEL_URL = {"glm": "https://huggingface.co/ggml-org/GLM-OCR-GGUF/resolve/65a42de1148dbed2297e922b5dbc7d9b70c36578/{name}",
             "qwen": "https://huggingface.co/Qwen/Qwen3-VL-2B-Instruct-GGUF/resolve/52d6c8ffea26cc873ac5ad116f8631268d7eb503/{name}"}
MODEL_SHA = {"glm": {"model": "45bc244a6446aff850521dc41f18bc8d7105ad5f0c2c8c28af04e7cc4f4d50b1",
                     "mmproj": "9c4b58e33e316ed142eb5dcb41abec3844d3e6e5dc361ffb782c3fa9d175141f"},
             "qwen": {"model": "1e8db19207c8ce0733ddd78c2eff8a9e22c27c82f4443df94c25792ed8fe04f2",
                      "mmproj": "f9a68fabba69c3b81e153367b2c7521030b0fa8bb0de400c9599c8e6725f9c82"}}
UA = {"User-Agent": "PageTurner-setup"}
NAMES = {"model": "the deep reader's model", "mmproj": "the part that sees the page"}


def quiet(_text, _done, _total):
    """progress(text, MB done, MB in all) of one file; done is 0 when it is something that takes a moment. It may raise OSError to stop."""


def fingerprint(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def download(url, dest, sha, progress=quiet, name=""):
    """Fetch url to dest, carrying on from a download that was cut short. dest only appears once it is whole and is what
    was expected; anything else raises OSError."""
    name = name or dest.name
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
        _save(r, part, have, name, progress)
    progress(f"Checking {name}", 0, 1)
    if fingerprint(part) != sha:
        part.unlink()
        raise OSError(f"{dest.name} is not the file expected, so it was deleted. Try again to download it afresh.")
    part.replace(dest)


def _save(r, part, have, name, progress):
    with r:
        mode = "ab" if have and r.status == 206 else "wb"
        done = have if mode == "ab" else 0
        total = done + int(r.headers.get("Content-Length") or 0)
        with open(part, mode) as f:
            while b := r.read(1 << 20):
                f.write(b)
                done += len(b)
                if total:
                    progress(f"Downloading {name}", done // 1_000_000, max(1, total // 1_000_000))
    if total and done < total:
        raise OSError(f"The download of {name} was cut short. Try again to carry on from there.")


def get_llama(dest, progress=quiet):
    server = dest / SERVER[0] / SERVER[1]
    if server.exists():
        return
    url, sha = LLAMA
    z = dest / "llama-b13579.zip"                 # named by version: never carries on from part of another one
    download(url, z, sha, progress, "the deep reader")
    with zipfile.ZipFile(z) as zf:
        zf.extractall(server.parent)
    z.unlink()


def get_models(dest, model, models_from=None, progress=quiet):
    """model: one of deep_read.MODELS. models_from: a folder that may have the two .gguf files already (it is searched, with the folders in it)."""
    for key in ("model", "mmproj"):
        sub, name = MODELS[model]["files"][key]
        target = dest / sub / name
        if target.exists():
            continue
        found = next(Path(models_from).rglob(name), None) if models_from else None
        if found and fingerprint(found) == MODEL_SHA[model][key]:
            progress(f"Copying {name}", 0, 1)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(found.resolve(), target)
        else:                                     # none there, or another version of it
            download(MODEL_URL[model].format(name=name), target, MODEL_SHA[model][key], progress, NAMES[key])


def install(cfg, progress=quiet, model=None):
    """Everything that is missing for a model (the one chosen in Settings, unless another is named). Raises OSError with a plain reason."""
    model, dest = model or chosen_model(cfg), Path(engine_dir(cfg))
    dest.mkdir(parents=True, exist_ok=True)
    files = [dest / sub / name for sub, name in MODELS[model]["files"].values()]
    have = sum(f.stat().st_size for g in files for f in (g, g.with_suffix(g.suffix + ".part")) if f.exists())
    need = max(0, MODELS[model]["mb"] * 1_000_000 - have) + 300_000_000
    if model_paths(cfg, model) is None and shutil.disk_usage(dest).free < need:
        raise OSError(f"not enough free disk space: {need / 1e9:.1f} GB is needed in {dest}")
    get_llama(dest, progress)
    get_models(dest, model, progress=progress)
