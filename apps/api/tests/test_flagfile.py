"""The flag file is code you can flip: `just flag-set channel.sms.enabled off`.

Rules: only known flags can be set (a typo like `channel.sms.enable` would silently do nothing,
which is the worst failure for a kill switch), the file is replaced atomically (the provider
re-reads it every few seconds and must never see half a file), and the state lives in `.lab/`,
which git ignores, so flipping a switch never dirties the repository.
"""

import json
import shutil
from pathlib import Path

import pytest
from labapi.alarms import CHANNELS
from labapi.flagfile import DEFAULT_FILE, KNOWN_FLAGS, main, read, set_flag
from labapi.flags import configure_flags
from labapi.testing import ROOT
from openfeature import api
from test_k8s_wiring import recipe_lines

needs_just = pytest.mark.skipif(shutil.which("just") is None, reason="just is not installed")


@pytest.fixture(autouse=True)
def clean_provider() -> None:
    api.clear_providers()


def test_the_known_flags_are_exactly_the_ones_the_workers_ask_for() -> None:
    asked = {f"channel.{channel}.enabled" for channel in CHANNELS} | {"monitor.enabled"}
    assert set(KNOWN_FLAGS) == asked


def test_a_missing_file_reads_as_everything_on(tmp_path: Path) -> None:
    assert read(tmp_path / "none.json") == dict.fromkeys(KNOWN_FLAGS, True)


def test_setting_a_flag_keeps_the_others_and_the_provider_reads_it(tmp_path: Path) -> None:
    path = tmp_path / "flags.json"
    set_flag(path, "channel.sms.enabled", False)
    state = read(path)
    assert state["channel.sms.enabled"] is False
    assert all(value for key, value in state.items() if key != "channel.sms.enabled")
    flags = configure_flags(str(path))
    assert flags.enabled("channel.sms.enabled") is False
    assert flags.enabled("channel.email.enabled") is True


def test_an_unknown_flag_is_refused_and_the_file_is_untouched(tmp_path: Path) -> None:
    path = tmp_path / "flags.json"
    set_flag(path, "monitor.enabled", True)
    before = path.read_text()
    with pytest.raises(ValueError, match="channel.sms.enabled"):
        set_flag(path, "channel.sms.enable", False)  # the typo that would do nothing
    assert path.read_text() == before


def test_writing_leaves_one_valid_file_and_no_temporary_ones(tmp_path: Path) -> None:
    path = tmp_path / "flags.json"
    set_flag(path, "channel.push.enabled", False)
    set_flag(path, "channel.push.enabled", True)
    assert [p.name for p in tmp_path.iterdir()] == ["flags.json"]
    assert "flags" in json.loads(path.read_text())


def test_the_command_lists_and_sets(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = str(tmp_path / "flags.json")
    assert main(["--file", path, "set", "channel.sms.enabled", "off"]) == 0
    assert main(["--file", path, "list"]) == 0
    out = capsys.readouterr().out
    assert "channel.sms.enabled" in out and "off" in out
    assert "channel.email.enabled" in out and "on" in out


def test_the_command_refuses_a_typo_with_a_message_not_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--file", str(tmp_path / "f.json"), "set", "channel.sms.enable", "off"]) == 2
    assert "channel.sms.enabled" in capsys.readouterr().err


def test_the_state_file_is_inside_the_git_ignored_folder() -> None:
    assert DEFAULT_FILE.startswith(".lab/")
    assert ".lab/" in (ROOT / ".gitignore").read_text().splitlines()


@needs_just
def test_the_workers_start_with_the_flag_file_and_there_are_recipes_for_it() -> None:
    for recipe in ("notifier", "monitor"):
        body = "\n".join(recipe_lines(recipe))
        assert f"LAB_FLAGS_FILE={DEFAULT_FILE}" in body
    assert any("labapi.flagfile list" in line for line in recipe_lines("flag-list"))
    assert any("labapi.flagfile set" in line for line in recipe_lines("flag-set"))


def test_init_creates_the_file_once_and_never_overwrites_a_switch(tmp_path: Path) -> None:
    from labapi.flagfile import init

    path = tmp_path / "sub" / "flags.json"
    assert init(path) is True and all(read(path).values())
    set_flag(path, "channel.sms.enabled", False)
    assert init(path) is False
    assert read(path)["channel.sms.enabled"] is False
