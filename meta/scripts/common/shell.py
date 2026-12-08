"""Reads commands out of shell text, for the modules that look for callers in a workflow's `run:`.

Stdlib-only, so a module run on a bare `python3` can import it.
"""

import shlex
from collections.abc import Callable, Iterator

# The characters `shlex` splits into operator tokens under `punctuation_chars=True`.
OPERATOR_CHARS = frozenset(shlex.shlex(punctuation_chars=True).punctuation_chars)
# Characters after which the shell starts a new word, besides whitespace.
_WORD_ENDS = frozenset(";&|()<>")


def tokenised_lines(script: str, keep: Callable[[str], object]) -> Iterator[tuple[str, list[str]]]:
    """Each line of `script` that `keep` accepts, with its words.

    Tokenised as the shell would, by `shlex`: quotes are removed and `#` comments dropped.
    Continuations are joined first, and an operator is a word of its own. Only kept lines are
    tokenised, which keeps an unbalanced quote elsewhere in the script from mattering.
    """
    for line in script.replace("\\\n", " ").splitlines():
        if not keep(line):
            continue
        lexer = shlex.shlex(_uncommented(line), posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        yield line, list(lexer)


def _uncommented(line: str) -> str:
    """`line` up to its comment, if any.

    The shell's rule, not `shlex`'s: a `#` opens a comment only where it starts a word, so the `#`
    in `a#b` or `${v#p}` is text, and one inside quotes or after a backslash is too.
    """
    quote = ""
    escaped = False
    for i, char in enumerate(line):
        if escaped:
            escaped = False
        elif char == "\\" and quote != "'":
            escaped = True
        elif quote:
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "#" and (i == 0 or line[i - 1].isspace() or line[i - 1] in _WORD_ENDS):
            return line[:i]
    return line


def is_operator(word: str) -> bool:
    """Whether a word from `tokenised_lines` is a shell operator, which ends a command."""
    return set(word) <= OPERATOR_CHARS
