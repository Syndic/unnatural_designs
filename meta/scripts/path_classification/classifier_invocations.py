"""Reads back how a workflow step runs classify_changed_paths.py, for the tests holding its callers.

Test support: a step's wiring is checked against what it asks the classifier for. The module's name
and its command line both come from the classifier itself, so neither is restated here.
"""

from meta.scripts.common.shell_commands import commands
from meta.scripts.path_classification import classify_changed_paths

# What a caller passes to `python3 -m`.
MODULE = classify_changed_paths.__name__


def invocations(script: str) -> list[list[str]]:
    """The argument list of every command in a shell script that names the classifier.

    The name is matched as a whole word, so a module that merely contains it
    (`...test_classify_changed_paths`) is not one.
    """
    return [
        words[start + 1 :]
        for words in commands(script, lambda line: MODULE in line)
        for start, word in enumerate(words)
        if word == MODULE
    ]


def emitted_sets(argv: list[str]) -> list[str]:
    """The set names one invocation asks for, read by the parser the step runs.

    An argument list that parser refuses raises SystemExit here too, as the step itself would.
    """
    return classify_changed_paths.argument_parser().parse_args(argv).emit
