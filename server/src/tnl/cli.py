"""Command-line entry point: ``tnl <subcommand>``.

Subcommands register themselves with :func:`register` when their module is
imported; :func:`main` imports the known command modules first. ``tnl`` with no
subcommand runs ``tnl serve``.
"""

from __future__ import annotations

import argparse
import importlib
from collections.abc import Callable
from dataclasses import dataclass

Handler = Callable[[argparse.Namespace], int]
Configure = Callable[[argparse.ArgumentParser], None]

# Modules that call register() at import time. One that does not exist yet is skipped.
COMMAND_MODULES = (
    "tnl.smoke",
    "tnl.e0",
    "tnl.probe",
    "tnl.bench_screen",
    "tnl.labelling",
    "tnl.db.migrate",
    "tnl.worker",
    "tnl.fetch.client",
    "tnl.intake",
    "tnl.serve",
)


@dataclass(frozen=True)
class _Command:
    help: str
    handler: Handler
    configure: Configure | None


_commands: dict[str, _Command] = {}


def register(name: str, help: str, handler: Handler, configure: Configure | None = None) -> None:
    """Add a subcommand. ``configure`` may add arguments to its parser."""
    _commands[name] = _Command(help=help, handler=handler, configure=configure)


def _load_command_modules() -> None:
    for module in COMMAND_MODULES:
        try:
            importlib.import_module(module)
        except ModuleNotFoundError as exc:
            if exc.name != module:
                raise


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tnl", description="TheNewLayer v2")
    subparsers = parser.add_subparsers(dest="command")
    for name, command in sorted(_commands.items()):
        sub = subparsers.add_parser(name, help=command.help)
        if command.configure is not None:
            command.configure(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    _load_command_modules()
    parser = _build_parser()
    try:
        namespace = parser.parse_args(argv)
    except SystemExit as exc:  # argparse exits on bad input or --help
        return exc.code if isinstance(exc.code, int) else 2
    if namespace.command is None:
        if "serve" not in _commands:
            import sys

            parser.print_usage(sys.stderr)
            return 2
        namespace = parser.parse_args(["serve"])  # no subcommand means: run the server
    return _commands[namespace.command].handler(namespace)
