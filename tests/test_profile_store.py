"""Calibration fallbacks: save / list / restore."""

import json

import config
from core import profile_store


def test_save_list_restore_roundtrip():
    config.DEFAULT_PROFILE_FILE.write_text(json.dumps({"version": 6, "created": "A",
                                                      "quality": {"label": "Good", "mean_error": 90}}))
    config.SETTINGS_FILE.write_text(json.dumps({"focus": {"size": 300}}))
    name = profile_store.save("best one")
    assert name == "best-one"
    config.DEFAULT_PROFILE_FILE.write_text(json.dumps({"version": 6, "created": "B"}))
    config.SETTINGS_FILE.write_text(json.dumps({"focus": {"size": 111}}))
    listed = {b["name"]: b for b in profile_store.list_backups()}
    assert listed["best-one"]["quality"] == "Good" and listed["best-one"]["has_profile"]
    profile_store.restore("best-one")
    assert json.loads(config.DEFAULT_PROFILE_FILE.read_text())["created"] == "A"
    assert json.loads(config.SETTINGS_FILE.read_text())["focus"]["size"] == 300
    # the state that was replaced is kept too
    assert "before-restore" in {b["name"] for b in profile_store.list_backups()}
