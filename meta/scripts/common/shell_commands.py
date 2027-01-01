"""Splits a `run:` script into its commands, for the tests that look for one in a workflow."""

from collections.abc import Callable, Iterator

from meta.scripts.common import shell


def _is_redirect(word: str) -> bool:
    """Whether an operator redirects, as `>` and `2>&1`'s `>&` do. `<(` opens a command instead."""
    return bool(set(word) & set("<>")) and set(word) <= set("<>&|")


def commands(script: str, keep: Callable[[str], object]) -> Iterator[list[str]]:
    """The words of each command on the lines of `script` that `keep` accepts.

    An operator ends a command as a newline does, so one command's flags are never read as
    another's. A redirect does not: it and its target are dropped, and the words after them kept.
    """
    for _, words in shell.tokenised_lines(script, keep):
        command: list[str] = []
        for word in words:
            if shell.is_operator(word) and not _is_redirect(word):
                yield shell.without_redirections(command)
                command = []
            else:
                command.append(word)
        yield shell.without_redirections(command)
