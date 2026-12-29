"""The optional files behind Entities, Network, Translation and cropping to one sheet: what they are, whether they are here, and fetching them.

They live beside the deep reader's files (%LOCALAPPDATA%/PageTurner/engines/language), outside the app folder. Every
download is a plain file: a fixed version from Hugging Face, checked against its published fingerprint, or the current list of places from
GeoNames; nothing about you or your pages is sent.
"""
import hashlib
import io
import os
import shutil
import subprocess
import urllib.request
import zipfile
from pathlib import Path

from pageturner import places
from pageturner.deep_read import NO_WINDOW, SERVER, engine_dir

_HF = "https://huggingface.co/Xenova/{repo}/resolve/{rev}/{file}"
_GEO = "https://download.geonames.org/export/dump/"
_MT = ("config.json", "tokenizer.json", "onnx/encoder_model_quantized.onnx", "onnx/decoder_model_merged_quantized.onnx")
MODELS = {
    "names": ("bert-base-NER", "8e892123e8b7c2c0c2bd1dcb598b7d244c4e53aa",
              ("config.json", "tokenizer.json", "onnx/model_quantized.onnx")),
    "fr": ("opus-mt-fr-en", "6b166a182780e118c997879d0ad5be4b53671644", _MT),
    "de": ("opus-mt-de-en", "399dfd68706739fffd503f876093e455ae268a06", _MT),
    "sheets": ("slimsam-77-uniform", "5850ab45f587c112167512ffef949107115e26a0",
               ("onnx/vision_encoder.onnx", "onnx/prompt_encoder_mask_decoder.onnx")),
}
PARTS = {"names": ("Name finder", 110), "places": ("List of places", 17), "fr": ("French to English", 113),
         "de": ("German to English", 112), "sheets": ("Sheet finder", 40)}               # name, download size in MB
SHA = {                                                   # SHA-256 of each file of those versions, as published
    "names/config.json": "a73a2eccc921bbdea95a94b49a157d3694b5c2abbae7a6f3000e14404a9c31a8",
    "names/tokenizer.json": "343989712a36cd8b253efeaf8baf6a08b9d2583f78e395e83832e8ee9f8d8ee1",
    "names/model_quantized.onnx": "caaee70a5518ec7f9e46e5308fcc9263a8c227703a9ce46cf61c69a552349648",
    "fr/config.json": "6c2851f154d7b88c7767e4fdcf8a5694a36a456bfa6cbcde1b13fdbade3b56f6",
    "fr/tokenizer.json": "8391785c1a2139e7af4678571ccd8dc654ecbb72e4be186940f65d7c604f0246",
    "fr/encoder_model_quantized.onnx": "e727cb26ac6bf816394c49671af69c9ae5798868fed1e40849872415dffc1772",
    "fr/decoder_model_merged_quantized.onnx": "73bc7ac8e29c42e6f212ebcc29a2991d3646a04aabb642c0036aa54b40e4e1a9",
    "de/config.json": "6754743ec4754957d8552dad869d1314f3af6626b67446ec4cebe5e2fbaa0fc4",
    "de/tokenizer.json": "8e0fcf45621ea87fa680c7f9969c37a7f819c1f4c7658a2e6e0879b866a14b17",
    "de/encoder_model_quantized.onnx": "4cedda8f8c89b72a42b3c6cd1e7a27f2de24457093e3bf80cb3e46829641fcd8",
    "de/decoder_model_merged_quantized.onnx": "4712800584b2d77c2f9e620bf29523e2b20b62f65ade5011ee01780e2b0ea5d3",
    "sheets/vision_encoder.onnx": "9f8433273a6750b587779baa0cf5508111001bf7e7acfcf585d370139fd366d0",
    "sheets/prompt_encoder_mask_decoder.onnx": "f4514391764fbd56e08e119060d874ecd7d52994bfb1968af159e12d4943b5bb"}
UA = {"User-Agent": "PageTurner-setup"}


def folder(cfg):
    return engine_dir(cfg) / "language"


def path(cfg, part):
    """Where a part is, or None if it is not (completely) installed."""
    p = folder(cfg) / ("places.db" if part == "places" else part)
    if part == "places":
        return p if p.exists() else None
    return p if all((p / Path(f).name).exists() for f in MODELS[part][2]) else None


def missing(cfg, parts):
    return [p for p in parts if path(cfg, p) is None]


def size_text(parts):
    return f"{sum(PARTS[p][1] for p in parts)} MB"


def _fetch(url, target, progress, sha=None):
    """target: a file path (written whole, or not at all). progress(bytes) may raise to stop. sha: its published fingerprint; a
    file with another one is not kept."""
    seen = hashlib.sha256()
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r, open(part, "wb") as f:
            want, got = int(r.headers.get("Content-Length") or 0), 0
            while block := r.read(1 << 18):
                f.write(block)
                seen.update(block)
                got += len(block)
                progress(len(block))
        if want and got != want:
            raise OSError(f"the download of {target.name} was cut short")
        if sha and seen.hexdigest() != sha:
            raise OSError(f"the downloaded file {target.name} is not the one expected, so it was not used")
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)


def install(cfg, parts, progress=lambda text, done, total: None):
    """Download the parts that are missing. progress(text, MB done, MB in all). Raises OSError with a plain reason."""
    parts = missing(cfg, parts)
    total, done = sum(PARTS[p][1] for p in parts), 0
    root = folder(cfg)
    root.mkdir(parents=True, exist_ok=True)
    need = total * 1_000_000 + 60_000_000                    # and room to build the list of places
    if shutil.disk_usage(root).free < need:
        raise OSError(f"not enough free disk space: {need // 1_000_000} MB is needed in {root}")
    for p in parts:
        name, got = PARTS[p][0], 0

        def step(n):
            nonlocal got
            got += n
            progress(f"Downloading: {name}", done + min(got // 1_000_000, PARTS[p][1]), total)
        if p == "places":
            _install_places(root, step, lambda: progress("Building the list of places", done + PARTS[p][1] - 1, total))
        else:
            repo, rev, files = MODELS[p]
            for file in files:
                target = root / p / Path(file).name
                if not target.exists():
                    _fetch(_HF.format(repo=repo, rev=rev, file=file), target, step, SHA[f"{p}/{target.name}"])
        done += PARTS[p][1]
    progress("", total, total)


# llama.cpp for the graphics chip: a fixed version, checked against its published fingerprint
GRAPHICS_URL = "https://github.com/ggml-org/llama.cpp/releases/download/b13579/llama-b13579-bin-win-vulkan-x64.zip"
GRAPHICS_SHA = "70f13a8bc7fe9cc9372e919aa3dbbe65597384378066acbbb4ccd37a044ade74"
GRAPHICS_MB = 31


def install_graphics(cfg, progress=lambda text, done, total: None):
    """Download the deep reader's program for the graphics chip. The model is the one already here. Raises OSError with a
    plain reason, also when there is no graphics chip it can use."""
    root, got = engine_dir(cfg), 0
    target, new, z = root / "llama-graphics", root / "llama-graphics.new", root / "llama-graphics.zip"
    root.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(root).free < 300_000_000:
        raise OSError(f"not enough free disk space: 300 MB is needed in {root}")

    def step(n):
        nonlocal got
        got += n
        progress("Downloading: deep read on the graphics chip", min(got // 1_000_000, GRAPHICS_MB), GRAPHICS_MB)
    try:
        _fetch(GRAPHICS_URL, z, step, GRAPHICS_SHA)
        shutil.rmtree(new, ignore_errors=True)
        with zipfile.ZipFile(z) as f:
            f.extractall(new)
        if not _has_graphics(new / SERVER[1]):
            raise OSError("no graphics chip that it can use was found")
        shutil.rmtree(target, ignore_errors=True)
        new.replace(target)
    finally:
        z.unlink(missing_ok=True)
        shutil.rmtree(new, ignore_errors=True)


def _has_graphics(server):
    try:
        r = subprocess.run([str(server), "--list-devices"], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
                           creationflags=NO_WINDOW if os.name == "nt" else 0)
    except (OSError, subprocess.SubprocessError):
        return False
    return "Vulkan0" in r.stdout + r.stderr


def _install_places(root, step, building):
    tmp = root / "places-download"
    try:
        for f in ("cities500.zip", "admin1CodesASCII.txt", "admin2Codes.txt", "countryInfo.txt"):
            _fetch(_GEO + f, tmp / f, step)
        building()
        new = tmp / "places.db"
        new.unlink(missing_ok=True)

        def lines(name):
            with open(tmp / name, encoding="utf-8") as f:
                yield from f
        with zipfile.ZipFile(tmp / "cities500.zip") as z, z.open("cities500.txt") as raw:
            places.build(new, io.TextIOWrapper(raw, "utf-8"), lines("admin1CodesASCII.txt"), lines("admin2Codes.txt"),
                         lines("countryInfo.txt"))
        new.replace(root / "places.db")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
