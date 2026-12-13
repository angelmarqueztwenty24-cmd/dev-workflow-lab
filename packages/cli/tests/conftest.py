"""Keep the CLI tests independent of whatever the developer exported in their shell."""

import pytest

LAB_ENV = ("LAB_TOKEN", "LAB_USER_ID", "LAB_API_URL", "LAB_AUTH_MODE")


@pytest.fixture(autouse=True)
def _clean_lab_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stray `export LAB_USER_ID=...` must not change what a test proves."""
    for name in LAB_ENV:
        monkeypatch.delenv(name, raising=False)
