"""Hotkey parsing, GNOME conversion, conflicts and dispatch (no GNOME settings touched)."""

import pytest

import config
from hotkeys import hotkeys as hk


@pytest.mark.parametrize("a,b", [
    ("<Control><Shift>g", "control+shift+g"),
    ("ctrl+shift+g", "control+shift+g"),
    ("<Primary><Shift>G", "control+shift+g"),
    ("<Shift><Control>space", "control+shift+space"),
    ("<Super>l", "super+l"),
])
def test_normalize(a, b):
    assert hk.normalize_accel(a) == b


def test_to_gnome_accel():
    assert hk.to_gnome_accel("ctrl+shift+space") == "<Control><Shift>space"
    assert hk.to_gnome_accel("") is None


def test_command_uses_ctl():
    cmd = hk.command_for("pause_10m", python="/usr/bin/python3")
    assert "ctl.py" in cmd and cmd.endswith("pause 10")


def test_conflicts(monkeypatch):
    monkeypatch.setattr(hk, "_existing_bindings", lambda exclude_ours=True: {"super+l": "screensaver"})
    c = hk.find_conflicts({"toggle_gazeguard": "<Super>l", "pause_10m": "<Control><Shift>p",
                           "toggle_boss_mode": "ctrl+shift+p"})
    assert c["toggle_gazeguard"] == "screensaver"
    assert "toggle_boss_mode" in c and "pause_10m" not in c


@pytest.mark.parametrize("action,expected", [
    ("toggle_gazeguard", "TOGGLE"),
    ("emergency_unblur", f"UNBLUR:{config.EMERGENCY_UNBLUR_SECONDS}"),
    ("pause_10m", "PAUSE:600"),
    ("toggle_reading_mode", "TOGGLE_READING"),
    ("toggle_boss_mode", "TOGGLE_BOSS_MODE"),
])
def test_handle_action_sends_ipc(action, expected):
    sent = []
    hk.handle_action(action, send=lambda c: sent.append(c) or "OK")
    assert sent == [expected]


def test_all_default_hotkeys_have_actions():
    assert set(config.DEFAULT_HOTKEYS) == set(hk.ACTIONS)
