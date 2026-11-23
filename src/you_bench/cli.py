"""Command line surface for you-bench.

The top-level app owns nothing but the shared commands. Lane owners attach
their own sub-apps through `register_lane` so that lane code never reaches
into the top-level application object directly.
"""

import typer

from you_bench import __version__
from you_bench.computer_use import app as computer_use_app
from you_bench.cyber import app as cyber_app
from you_bench.toolbelt import app as toolbelt_app
from you_bench.workload import app as workload_app

LANGUAGES: list[str] = []

app = typer.Typer(
    name="you-bench",
    no_args_is_help=True,
    help="Measure models against the operator's live tooling.",
)


def register_lane(app: typer.Typer, name: str, command: typer.Typer) -> None:
    """Register a lane sub-application.

    This is the single registration point for lane sub-apps. Each lane owner
    calls it with the lane's own Typer instance and the lane name, so the
    top-level app stays a stable, dependency-free shell.

    Args:
        app: The Typer application the lane is registered on.
        name: The sub-command name the lane is exposed under.
        command: The lane's Typer sub-application.
    """
    app.add_typer(command, name=name)


@app.callback()
def root() -> None:
    """Hold the shared command group open for lane sub-apps."""


@app.command()
def version() -> None:
    """Print the installed you-bench version."""
    typer.echo(__version__)


register_lane(app, "cyber", cyber_app)
register_lane(app, "computer-use", computer_use_app)
register_lane(app, "toolbelt", toolbelt_app)
register_lane(app, "workload", workload_app)


def main() -> None:
    """Run the you-bench command line application."""
    app()
