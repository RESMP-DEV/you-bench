"""Tests for the command line surface."""

import typer
from typer.testing import CliRunner

from you_bench import __version__
from you_bench.cli import LANGUAGES, app, register_lane

runner = CliRunner()


def test_version_command_prints_the_version() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == __version__


def test_no_arguments_shows_help() -> None:
    result = runner.invoke(app, [])
    assert result.exit_code == 2
    assert "Usage" in result.stdout
    assert "you-bench" in result.stdout


def test_languages_list_is_empty() -> None:
    assert LANGUAGES == []


def test_register_lane_attaches_a_lane_sub_application() -> None:
    lane = typer.Typer()

    @lane.command()
    def smoke() -> None:
        """Report that the lane ran."""
        typer.echo("lane ran")

    register_lane(app, "demo", lane)
    result = runner.invoke(app, ["demo", "smoke"])
    assert result.exit_code == 0
    assert "lane ran" in result.stdout
