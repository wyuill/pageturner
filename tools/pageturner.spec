# PyInstaller: PageTurner as a folder with PageTurner.exe in it. Run by tools/build_exe.py.
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent
data = [(str(ROOT / "assets"), "assets"), *((str(ROOT / f), ".") for f in ("config.json", "word_list_template.csv", "file_list_template.xlsx", "LICENSE"))]
# the reader finds its parts by name while it runs. Bigger models than the ones used may have been downloaded beside them
data += collect_data_files("rapidocr", excludes=["**/*_medium.onnx", "**/*_large.onnx"]) + copy_metadata("rapidocr")
a = Analysis([str(ROOT / "app.py")], pathex=[str(ROOT)], datas=data,
             hiddenimports=collect_submodules("rapidocr", filter=lambda n: not any(p in n for p in ("paddle", "torch", "openvino", "mnn", "tensorrt")))
             + collect_submodules("pageturner"),
             excludes=["tkinter", "pytest", "matplotlib", "IPython"])
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="PageTurner", console=False, upx=False, icon=str(ROOT / "assets" / "logo.ico"))
COLLECT(exe, a.binaries, a.datas, name="PageTurner", upx=False)
