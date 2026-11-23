"""Module entry point so `python -m you_bench` runs the command line app."""

from you_bench.cli import app


def main() -> None:
    """Run the Typer application."""
    app()


if __name__ == "__main__":
    main()
