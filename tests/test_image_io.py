import numpy as np

from pageturner.image_checks import imread, imwrite


def test_images_save_and_load_in_folders_with_accents(tmp_path):
    d = tmp_path / "Pièces d'archive Ø"
    d.mkdir()
    img = np.zeros((40, 60, 3), np.uint8)
    img[:, :30] = (0, 0, 255)
    imwrite(d / "WO_0001.part.jpg", img)
    back = imread(d / "WO_0001.part.jpg")
    assert back is not None and back.shape == img.shape and back[20, 10, 2] > 200


def test_missing_or_bad_files_give_none(tmp_path):
    assert imread(tmp_path / "nope.jpg") is None
    (tmp_path / "empty.jpg").write_bytes(b"")
    assert imread(tmp_path / "empty.jpg") is None
    (tmp_path / "junk.jpg").write_bytes(b"not an image")
    assert imread(tmp_path / "junk.jpg") is None


def test_adb_is_found_in_an_unzipped_download(tmp_path, monkeypatch):
    from pageturner import phone
    exe = tmp_path / "Downloads" / "platform-tools-latest-windows" / "platform-tools" / "adb.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    monkeypatch.setattr(phone.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "nowhere"))
    monkeypatch.setattr(phone.shutil, "which", lambda name: None)
    assert phone.find_adb("adb") == str(exe)
    assert phone.find_adb(f'"{exe}"') == str(exe)          # a pasted path with quotes
