"""Command-line interface for edgecheck."""

import typer

from edgecheck import __version__

app = typer.Typer(
    name="edgecheck",
    help="Audit the public edge of domains you own.",
    no_args_is_help=True,
    add_completion=False,
)


@app.callback()
def main() -> None:
    """Audit the public edge of domains you own."""


@app.command()
def version() -> None:
    """Print the edgecheck version."""
    typer.echo(f"edgecheck {__version__}")
