from labcli.main import app
from typer.testing import CliRunner


def test_missing_identity_is_a_usage_error() -> None:
    result = CliRunner().invoke(app, ["docs", "list"], env={"LAB_USER_ID": ""})
    assert result.exit_code == 2
    assert "--user" in result.output


def test_help_lists_commands() -> None:
    result = CliRunner().invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "whoami" in result.output
    assert "docs" in result.output
