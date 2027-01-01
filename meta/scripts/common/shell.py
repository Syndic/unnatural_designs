"""Reads commands out of shell text: a workflow's `run:`, and the other places one is written.

Stdlib-only, so a module run on a bare `python3` can import it.
"""

import re
import shlex
from collections.abc import Callable, Iterable, Iterator, Sequence
from pathlib import PurePosixPath

# The characters `shlex` splits into operator tokens under `punctuation_chars=True`: the shell's
# metacharacters, which end a word as whitespace does.
OPERATOR_CHARS = frozenset(shlex.shlex(punctuation_chars=True).punctuation_chars)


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
    """`line` up to its comment, if any."""
    return line[: len(_masked(line)[0])]


def _masked(text: str) -> tuple[str, str]:
    """`text` up to its first comment with every quoted or escaped character replaced by `x`, so
    what is left unmasked is what the shell acts on; and the quote still open at the end, if any.

    Same length as what it covers. A substitution inside double quotes runs, so it is left as a
    backtick. A `#` opens a comment by the shell's rule, not `shlex`'s: only where it starts a
    word, so the `#` in `a#b` or `${v#p}` is text, and one inside quotes or after a backslash is
    too.
    """
    masked: list[str] = []
    quote = ""
    escaped = False
    for i, char in enumerate(text):
        keep = False
        if escaped:
            escaped = False
        elif char == "\\" and quote != "'":
            escaped = True
        elif quote:
            if quote == '"' and (char == "`" or text.startswith("$(", i)):
                masked.append("`")
                continue
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "#" and (i == 0 or text[i - 1].isspace() or text[i - 1] in OPERATOR_CHARS):
            break
        else:
            keep = True
        masked.append(char if keep else "x")
    return "".join(masked), quote


def is_operator(word: str) -> bool:
    """Whether a word from `tokenised_lines` is a shell operator, a redirect included."""
    return bool(word) and set(word) <= OPERATOR_CHARS


def _is_redirect(word: str) -> bool:
    """Whether an operator redirects, as `>` and `2>&1`'s `>&` do. `<(` opens a command instead."""
    return bool(set(word) & set("<>")) and set(word) <= set("<>&|")


def commands(script: str, keep: Callable[[str], object]) -> Iterator[list[str]]:
    """The words of each command on the lines of `script` that `keep` accepts.

    An operator ends a command as a newline does, so one command's flags are never read as
    another's. A redirect does not: it and its target are dropped, and the words after them kept.
    """
    for _, words in tokenised_lines(script, keep):
        command: list[str] = []
        rest = iter(words)
        for word in rest:
            if not is_operator(word):
                command.append(word)
            elif _is_redirect(word):
                # `2>&1` splits as `2`, `>&`, `1`: the digit is the redirect's, not an argument.
                if command and command[-1].isdigit():
                    command.pop()
                next(rest, None)
            else:
                yield command
                command = []
        yield command


# Shells that run the argument of `-c` as a script.
SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh"})

# A `${{ }}` expression, which GitHub fills in before a shell reads the script.
EXPRESSION_RE = re.compile(r"\$\{\{.*?\}\}", re.S)
# An odd run of backslashes: in an even one the last is itself escaped, and the line really ends.
_CONTINUATION_RE = re.compile(r"(?<!\\)((?:\\\\)*)\\\n")
# Redirections, which leave a command one command. `<(` and `>(` keep their parenthesis, since a
# process substitution runs another.
_REDIRECTION_RE = re.compile(r"&>>?|[<>]&|>\||<<<|<<-?|<>|>>|[<>]")
_COMBINES = frozenset("&|;()`")

_SCRIPT_FLAG_RE = re.compile(r"-[a-zA-Z]*c[a-zA-Z]*")
_STDIN_FLAG_RE = re.compile(r"-[a-zA-Z]*s[a-zA-Z]*")
_FLAG_WITH_VALUE_RE = re.compile(r"[-+][a-zA-Z]*[oO]|--rcfile|--init-file")

_ENTRYPOINT = "--entrypoint"
_ASSIGNMENT_RE = re.compile(r"\w+\+?=.*", re.S)
# What can come before a builtin and still run it.
_BUILTIN_PREFIXES = frozenset({"builtin", "command"})


def _without_expressions(script: str) -> str:
    """`script` with each `${{ }}` expression as one word."""
    return EXPRESSION_RE.sub("x", script)


def is_compound(script: str) -> bool:
    """Whether `script` is more than one command.

    A chaining operator, a command or process substitution, or a second line, comments included,
    makes it so. A redirection or a `\\` continuation does not. A quote that never closes counts,
    because what follows it cannot be read.
    """
    text = _CONTINUATION_RE.sub(r"\1 ", _without_expressions(script)).strip()
    if "\n" in text:
        return True
    masked, open_quote = _masked(text)
    return bool(open_quote) or not _COMBINES.isdisjoint(_REDIRECTION_RE.sub("", masked))


def hands_script_to_shell(command: str) -> bool:
    """Whether a `command` that is not compound runs `<shell> -c`, gives a shell a here-string to
    read as its script, or is an `eval`."""
    words = [w for _, line in tokenised_lines(_without_expressions(command), bool) for w in line]
    argv = _without_redirections(words)
    program = next(
        (w for w in argv if not _ASSIGNMENT_RE.fullmatch(w) and w not in _BUILTIN_PREFIXES), None
    )
    return program == "eval" or _runs_script(argv, here_string="<<<" in words)


def runs_inline_script(words: Iterable[str | None]) -> bool:
    """Whether an argv runs `<shell> -c`, itself or through another command.

    The shell is looked for at every position, because what can come before it is open-ended:
    `env`, `sudo`, `docker run <image>`. None marks a word whose value is not known.
    """
    return _runs_script(list(words), here_string=False)


def _runs_script(argv: Sequence[str | None], *, here_string: bool) -> bool:
    """`runs_inline_script`, where standard input may be a here-string."""
    for i, word in enumerate(argv):
        if word is None:
            continue
        flag, _, value = word.rpartition("=")
        if PurePosixPath(value).name not in SHELLS:
            continue
        rest = argv[i + 1 :]
        if flag == _ENTRYPOINT or (i and argv[i - 1] == _ENTRYPOINT):
            # The shell's arguments follow the image, and which word that is depends on which of
            # docker's own flags take a value. So any `-c` counts, a script's own included.
            if here_string or any(w and _SCRIPT_FLAG_RE.fullmatch(w) for w in rest):
                return True
        elif not flag and _takes_script(iter(rest), here_string=here_string):
            return True
    return False


def _takes_script(args: Iterator[str | None], *, here_string: bool) -> bool:
    """Whether a shell given `args` runs a script from them, or from the here-string on its
    standard input. A flag after a script's path is that script's own."""
    for arg in args:
        if arg is None or not arg.startswith(("-", "+")):
            return False
        if _SCRIPT_FLAG_RE.fullmatch(arg):
            return True
        if here_string and _STDIN_FLAG_RE.fullmatch(arg):
            return True
        if _FLAG_WITH_VALUE_RE.fullmatch(arg):
            next(args, None)
    return here_string


def _without_redirections(words: Sequence[str]) -> list[str]:
    """`words` without each redirection: its operator, its target and its file descriptor."""
    kept: list[str] = []
    remaining = iter(words)
    for word in remaining:
        if word and is_operator(word):
            next(remaining, None)
            if kept and kept[-1].isdecimal():
                kept.pop()
        else:
            kept.append(word)
    return kept
