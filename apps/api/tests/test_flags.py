"""Kill switches: a flag file read through OpenFeature, and a safe answer when anything is wrong.

The rule under test: a missing flag, a missing file, a broken file or a broken provider all mean
"enabled". A flag system that fails must never stop alarms by accident. Only an explicit "off"
in a readable file turns something off.
"""

import json
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from labapi.flags import FLAG_FILE_ENV, Flags, configure_flags
from openfeature import api


def flag_file(tmp_path: Path, **values: bool) -> Path:
    flags = {
        key: {
            "state": "ENABLED",
            "variants": {"on": True, "off": False},
            "defaultVariant": "on" if value else "off",
        }
        for key, value in values.items()
    }
    path = tmp_path / "flags.json"
    path.write_text(json.dumps({"flags": flags}))
    return path


@pytest.fixture(autouse=True)
def clean_provider(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv(FLAG_FILE_ENV, raising=False)
    api.clear_providers()
    yield
    api.clear_providers()


def test_without_a_flag_file_everything_is_enabled() -> None:
    assert configure_flags().enabled("channel.sms.enabled") is True


def test_a_flag_set_to_off_disables_only_that_flag(tmp_path: Path) -> None:
    flags = configure_flags(str(flag_file(tmp_path, **{"channel.sms.enabled": False})))
    assert flags.enabled("channel.sms.enabled") is False
    assert flags.enabled("channel.email.enabled") is True  # not in the file: the default


def test_a_flag_set_to_on_stays_on(tmp_path: Path) -> None:
    flags = configure_flags(str(flag_file(tmp_path, **{"monitor.enabled": True})))
    assert flags.enabled("monitor.enabled") is True


def test_a_missing_file_means_enabled(tmp_path: Path) -> None:
    flags = configure_flags(str(tmp_path / "nope.json"))
    assert flags.enabled("channel.sms.enabled") is True


def test_a_broken_file_means_enabled(tmp_path: Path) -> None:
    path = tmp_path / "flags.json"
    path.write_text("{ this is not json")
    assert configure_flags(str(path)).enabled("channel.sms.enabled") is True


def test_a_failing_client_means_enabled() -> None:
    class Broken:
        def get_boolean_value(self, key: str, default: bool) -> bool:
            raise RuntimeError("provider exploded")

    assert Flags(Broken()).enabled("channel.sms.enabled") is True


def test_the_file_path_can_come_from_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = flag_file(tmp_path, **{"channel.sms.enabled": False})
    monkeypatch.setenv(FLAG_FILE_ENV, str(path))
    assert configure_flags().enabled("channel.sms.enabled") is False


def test_editing_the_file_changes_the_answer_without_a_restart(tmp_path: Path) -> None:
    """In the cluster this is a ConfigMap edit. The provider re-reads the file every 5 s."""
    path = flag_file(tmp_path, **{"channel.sms.enabled": False})
    flags = configure_flags(str(path))
    assert flags.enabled("channel.sms.enabled") is False

    flag_file(tmp_path, **{"channel.sms.enabled": True})
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline and not flags.enabled("channel.sms.enabled"):
        time.sleep(0.5)
    assert flags.enabled("channel.sms.enabled") is True
