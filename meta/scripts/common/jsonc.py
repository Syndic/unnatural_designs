"""Reads JSON with comments, the dialect `devcontainer.json` and `.vscode/` are written in."""


def _outside_comments(text: str):
    """Yield `(char, in_string)` for every character of `text` that is not in a comment.

    `in_string` covers the quotes themselves, so a `//` inside a JSON string value is data
    and a `,` inside one is never mistaken for a trailing comma. A comment's newlines are yielded.
    """
    i, n, in_string = 0, len(text), False
    while i < n:
        ch = text[i]
        if in_string:
            yield ch, True
            if ch == "\\" and i + 1 < n:
                yield text[i + 1], True
                i += 2
                continue
            if ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            yield ch, True
            i += 1
            continue
        if text.startswith("//", i):
            nl = text.find("\n", i)
            i = n if nl == -1 else nl
            continue
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            end = n if end == -1 else end + 2
            yield from ((ch, False) for ch in text[i:end] if ch == "\n")
            i = end
            continue
        yield ch, False
        i += 1


def strip_jsonc(text: str) -> str:
    """Turn JSONC (comments + trailing commas, which devcontainer.json uses) into JSON.

    Every line keeps its number, so a position found in the result is one in `text`.
    """
    chars = list(_outside_comments(text))

    # Next significant character strictly after each index, precomputed in one reverse pass:
    # a trailing comma is one whose next significant character closes a container. Whitespace
    # *inside* a string stays significant, so a `,` in a string value is never a candidate.
    next_significant: list[str | None] = [None] * len(chars)
    nxt: str | None = None
    for idx in range(len(chars) - 1, -1, -1):
        next_significant[idx] = nxt
        ch, in_string = chars[idx]
        if in_string or not ch.isspace():
            nxt = ch

    return "".join(
        ch
        for idx, (ch, in_string) in enumerate(chars)
        if not (ch == "," and not in_string and next_significant[idx] in ("}", "]"))
    )
