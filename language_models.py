"""The optional files behind Names, Network and Translation: what they are, whether they are here, and fetching them.

They live beside the deep reader's files (%LOCALAPPDATA%/PageTurner/engines/language), outside the app folder. Every
download is a plain file from a fixed version on Hugging Face or from GeoNames; nothing about you or your pages is sent.
"""
import io
import shutil
import urllib.request
import zipfile
from pathlib import Path

import places
from deep_read import engine_dir

_HF = "https://huggingface.co/Xenova/{repo}/resolve/{rev}/{file}"
_GEO = "https://download.geonames.org/export/dump/"
_MT = ("config.json", "tokenizer.json", "onnx/encoder_model_quantized.onnx", "onnx/decoder_model_merged_quantized.onnx")
MODELS = {
    "names": ("bert-base-NER", "8e892123e8b7c2c0c2bd1dcb598b7d244c4e53aa",
              ("config.json", "tokenizer.json", "onnx/model_quantized.onnx")),
    "fr": ("opus-mt-fr-en", "6b166a182780e118c997879d0ad5be4b53671644", _MT),
    "de": ("opus-mt-de-en", "399dfd68706739fffd503f876093e455ae268a06", _MT),
}
PARTS = {"names": ("Name finder", 110), "places": ("List of places", 17), "fr": ("French to English", 113),
         "de": ("German to English", 112)}               # name, download size in MB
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


def _fetch(url, target, progress):
    """target: a file path (written whole, or not at all). progress(bytes) may raise to stop."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r, open(part, "wb") as f:
            want, got = int(r.headers.get("Content-Length") or 0), 0
            while block := r.read(1 << 18):
                f.write(block)
                got += len(block)
                progress(len(block))
        if want and got != want:
            raise OSError(f"the download of {target.name} was cut short")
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
                    _fetch(_HF.format(repo=repo, rev=rev, file=file), target, step)
        done += PARTS[p][1]
    progress("", total, total)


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
