"""Settings: built-in defaults, then the shared config.json, then your own settings; exporting the shareable part."""
import json

import settings


def test_your_settings_go_over_the_shared_ones_over_the_defaults():
    settings.SHARED_PATH.write_text(json.dumps({"theme": "dark", "min_sharpness": 80.0}), encoding="utf-8")
    settings.CFG_PATH.write_text(json.dumps({"theme": "govuk"}), encoding="utf-8")
    cfg = settings.load_cfg()
    assert cfg["theme"] == "govuk"                     # yours wins
    assert cfg["min_sharpness"] == 80.0                # shared beats the built-in default
    assert cfg["cooldown"] == settings.DEFAULTS["cooldown"]


def test_a_new_install_starts_from_config_json():
    settings.SHARED_PATH.write_text(json.dumps({"spread_axis": "tb"}), encoding="utf-8")
    assert not settings.CFG_PATH.exists()
    assert settings.load_cfg()["spread_axis"] == "tb"
    assert json.loads(settings.CFG_PATH.read_text(encoding="utf-8"))["spread_axis"] == "tb"


def test_export_leaves_out_personal_and_machine_settings():
    cfg = dict(settings.DEFAULTS, base_dir="C:/me/archive", word_list="C:/me/words.csv", serial="ABC123",
               window_geometry="xyz", _shot_delay=3, spread_axis="tb")
    path = settings.export_cfg(cfg)
    assert path == settings.SHARED_PATH
    out = json.loads(path.read_text(encoding="utf-8"))
    assert out["spread_axis"] == "tb"
    assert not set(settings.PRIVATE_KEYS) & set(out) and "_shot_delay" not in out
    assert list(out)[:3] == [k for k in settings.DEFAULTS if k not in settings.PRIVATE_KEYS][:3]


def test_hand_edited_windows_paths_are_read_as_meant():
    settings.CFG_PATH.write_text('{"base_dir": "C:\\Users\\me\\new_folder", "theme": "dark"}', encoding="utf-8")
    cfg = settings.load_cfg()
    assert cfg["base_dir"] == "C:\\Users\\me\\new_folder" and cfg["theme"] == "dark"
    assert json.loads(settings.CFG_PATH.read_text(encoding="utf-8"))["base_dir"] == "C:\\Users\\me\\new_folder"


def test_an_unreadable_settings_file_is_kept_not_overwritten():
    settings.CFG_PATH.write_text('{"theme": "dark",, oops', encoding="utf-8")
    cfg = settings.load_cfg()
    assert cfg["theme"] == settings.DEFAULTS["theme"]
    kept = settings.CFG_PATH.with_name(settings.CFG_PATH.name + ".unreadable")
    assert kept.read_text(encoding="utf-8") == '{"theme": "dark",, oops'
