"""The help of the commands that run a legislation tree's code says so: they load chapters in this process."""

import pytest
from typer.testing import CliRunner

from realms.cli.main import app


@pytest.mark.parametrize("command", ["check", "resolve", "diff"])
def test_the_help_warns_that_the_command_runs_the_trees_code(command):
    result = CliRunner().invoke(app, ["legislation", command, "--help"], env={"COLUMNS": "200", "TERM": "dumb"})
    assert result.exit_code == 0, result.output
    text = " ".join(result.output.split())
    assert "Runs the tree's code" in text and "without the realm's sandbox" in text
    assert "Run it only on chapters you trust" in text
