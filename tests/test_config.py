import json

import pytest

from corrector_ia.config import DEFAULT_CONFIG, ConfigError, load_config, system_prompt


def test_creates_default_file(tmp_path):
    path = tmp_path / "config.json"
    cfg = load_config(path)
    assert path.exists()
    assert cfg == DEFAULT_CONFIG
    assert json.loads(path.read_text(encoding="utf-8"))["model"] == DEFAULT_CONFIG["model"]


def test_user_values_override_defaults(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"model": "qwen2.5:7b", "mouse_modifier": "shift"}), encoding="utf-8")
    cfg = load_config(path)
    assert cfg["model"] == "qwen2.5:7b"
    assert cfg["mouse_modifier"] == "shift"
    assert cfg["actions"] == DEFAULT_CONFIG["actions"]


def test_accepts_utf8_bom_from_notepad(tmp_path):
    path = tmp_path / "config.json"
    path.write_bytes("﻿".encode("utf-8") + json.dumps({"model": "llama3.1:8b"}).encode("utf-8"))
    assert load_config(path)["model"] == "llama3.1:8b"


def test_bad_json_reports_line(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{\n  "model": "x",\n}', encoding="utf-8")
    with pytest.raises(ConfigError, match=r"línea \d+, columna"):
        load_config(path)


@pytest.mark.parametrize("override", [
    {"provider": "nube"},
    {"model": ""},
    {"mouse_modifier": "alt"},
    {"actions": []},
    {"actions": [{"id": "a", "label": "A"}]},
    {"actions": [{"id": "a", "label": "A", "prompt": "p", "mode": "otro"}]},
    {"actions": [{"id": "a", "label": "A", "prompt": "p"}, {"id": "a", "label": "B", "prompt": "q"}]},
])
def test_invalid_values(tmp_path, override):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(override), encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)


def test_action_mode_defaults_to_replace(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"actions": [{"id": "a", "label": "A", "prompt": "Haz algo."}]}), encoding="utf-8")
    cfg = load_config(path)
    assert cfg["actions"][0]["mode"] == "replace"
    assert system_prompt(cfg["actions"][0]).startswith("Haz algo.")
    assert "<texto>" in system_prompt(cfg["actions"][0])
