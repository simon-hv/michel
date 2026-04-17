from __future__ import annotations

from typer.testing import CliRunner

from michel.cli import app

runner = CliRunner()


def test_rm_with_unknown_id_returns_nonzero():
    result = runner.invoke(app, ["rm", "deadbeef1234", "--yes"])
    assert result.exit_code == 1
    assert "No project with id" in result.output


def test_list_empty_registry():
    result = runner.invoke(app, ["list"])
    assert result.exit_code == 0
    assert "No projects registered" in result.output
