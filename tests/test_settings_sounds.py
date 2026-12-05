"""Settings compatibility and sound preference persistence."""

from __future__ import annotations

from pathlib import Path

from nightguard.settings import AppSettings, load_settings, save_settings, with_sound_preferences


def test_m3_settings_remain_compatible(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(
        '{"database_name":"nightscout","poll_interval_seconds":30,'
        '"low_glucose_threshold_mg_dl":75}\n',
        encoding="utf-8",
    )
    loaded = load_settings(path)
    assert loaded.low_glucose_threshold_mg_dl == 75
    assert loaded.alarm_sound_id == "emergency"
    assert loaded.custom_sound_enabled is False
    assert loaded.random_alarm_sound is False


def test_sound_preferences_persist(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    settings = with_sound_preferences(
        AppSettings(low_glucose_threshold_mg_dl=70),
        alarm_sound_id="industrial",
        custom_sound_enabled=False,
        random_alarm_sound=True,
    )
    save_settings(settings, path=path)
    loaded = load_settings(path)
    assert loaded.alarm_sound_id == "industrial"
    assert loaded.random_alarm_sound is True
    assert loaded.low_glucose_threshold_mg_dl == 70


def test_invalid_sound_id_normalized_on_load(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(
        '{"alarm_sound_id":"not-a-sound","low_glucose_threshold_mg_dl":70}\n',
        encoding="utf-8",
    )
    loaded = load_settings(path)
    assert loaded.alarm_sound_id == "emergency"


def test_simulation_settings_isolated(tmp_path: Path) -> None:
    live = tmp_path / "live.json"
    sim = tmp_path / "sim.json"
    save_settings(
        AppSettings(alarm_sound_id="fire", low_glucose_threshold_mg_dl=70),
        path=live,
    )
    save_settings(
        AppSettings(alarm_sound_id="pulsating", low_glucose_threshold_mg_dl=90),
        path=sim,
    )
    assert load_settings(live).alarm_sound_id == "fire"
    assert load_settings(sim).alarm_sound_id == "pulsating"
