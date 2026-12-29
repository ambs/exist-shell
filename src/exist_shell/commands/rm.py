"""rm command — delete documents or collections from an eXist collection path."""

import sys

import typer

from exist_shell.cache import invalidate
from exist_shell.client import ExistClient
from exist_shell.completions import collection_target_completer
from exist_shell.utils import handle_exist_errors, parse_target, resolve_collection


def _stdin_is_tty() -> bool:
    """Return True when standard input is connected to a real terminal.

    Returns:
        True if ``sys.stdin`` is a TTY, False otherwise.
    """
    return sys.stdin.isatty()


def _read_stdin_targets() -> list[str]:
    """Read newline-separated ``<nick>:<path>`` targets from standard input.

    Blank and whitespace-only lines are ignored, and leading/trailing
    whitespace (including CRLF line endings) is stripped.

    Returns:
        Ordered list of non-empty target strings read from ``sys.stdin``.
    """
    return [stripped for line in sys.stdin.read().splitlines() if (stripped := line.strip())]


def _resolve_targets(targets: list[str] | None) -> list[str]:
    """Resolve CLI target arguments, reading from stdin when piped or ``-`` is given.

    When no positional targets are provided:
    - If stdin is not a TTY (e.g. ``exsh find ... | exsh rm``), newline-separated
      targets are read from ``sys.stdin``. An empty stream returns ``[]``.
    - If stdin is a TTY, exits with status 1 reporting the missing argument.

    When ``-`` appears among positional targets, ``sys.stdin`` is read once and
    its targets replace the first ``-`` in order (any duplicate ``-`` sentinels
    are ignored).

    Args:
        targets: Positional target strings passed on the command line, or
            ``None`` / empty when omitted.

    Returns:
        Ordered list of ``<nick>:<path>`` target strings to delete.

    Raises:
        typer.Exit: If no targets are given and stdin is connected to a TTY.
    """
    if not targets:
        if _stdin_is_tty():
            typer.echo("Error: missing argument 'TARGETS...'.", err=True)
            raise typer.Exit(1)
        return _read_stdin_targets()

    if "-" not in targets:
        return list(targets)

    stdin_targets = _read_stdin_targets()
    resolved: list[str] = []
    expanded = False
    for target in targets:
        if target == "-":
            if not expanded:
                resolved.extend(stdin_targets)
                expanded = True
        else:
            resolved.append(target)
    return resolved


def rm(
    targets: list[str] | None = typer.Argument(
        default=None,
        help="One or more collection and document paths: <nick>:<path>, or '-' to read from stdin.",
        autocompletion=collection_target_completer("resource"),
    ),
    recursive: bool = typer.Option(
        False, "--recursive", "-r", help="Allow deleting a collection and everything under it."
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation prompt when deleting a collection."),
) -> None:
    """Delete one or more documents or collections from an eXist collection path.

    Targets may be passed as positional arguments, piped on standard input when
    no positional targets are given, or read from standard input via the ``-``
    sentinel. A target that is itself a collection is refused unless
    ``--recursive`` is given, since deleting it removes the entire subtree with
    no undo.

    Args:
        targets: Positional ``<nick>:<path>`` targets (or ``-`` for stdin).
            When omitted on a non-TTY stdin, targets are read from stdin.
        recursive: Allow deleting collection targets and their entire subtrees.
        yes: Skip the confirmation prompt when deleting collections.

    Raises:
        typer.Exit: If no targets are supplied on an interactive TTY, or if a
            collection target is encountered without ``--recursive``.
    """
    resolved_targets = _resolve_targets(targets)
    for target in resolved_targets:
        nick, path = parse_target(target)
        collection, server, full_path = resolve_collection(nick, path)

        with handle_exist_errors(path, nick, collection.server_nick):
            with ExistClient(server) as client:
                if client.is_collection(full_path):
                    if not recursive:
                        typer.echo(
                            f"Error: '{nick}:{path}' is a collection; "
                            "use -r/--recursive to delete it and everything under it.",
                            err=True,
                        )
                        raise typer.Exit(1)
                    if not yes:
                        typer.confirm(
                            f"Delete collection '{nick}:{path}' and everything under it?", abort=True
                        )
                    client.delete_collection(full_path)
                else:
                    client.delete_document(full_path)
                invalidate(nick)
