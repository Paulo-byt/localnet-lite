"""Text laid out for the terminal: `lnl why`, `lnl status` and `lnl fork` print through `fit`,
so a long line wraps at a space, never inside a word or a glued phrase, with its continuation
indented under it. Standard library only (it is on the CLI's startup path)."""

from __future__ import annotations

NB = "\ue000"  # a space `fit` never breaks at ("-> 5.5%" stays together); printed as a space


def fit(text: str, width: int | None) -> str:
    """Lay `text` out for a terminal `width` columns wide: each line longer than will fit
    is wrapped at spaces only (never inside a word, nor at an NB space), its continuation
    indented under its own text. One column is kept free: some Windows consoles add a blank
    line after a line that fills the width exactly. None leaves the lines as they are
    (--json, and code that renders for files)."""
    if not width:
        return text.replace(NB, " ")
    import textwrap

    width = max(40, width - 1)
    out = []
    for line in text.split("\n"):
        if len(line) <= width:
            out.append(line)
            continue
        body = line.lstrip(" ")
        lead = " " * (len(line) - len(body))
        out += textwrap.wrap(
            body, width=width, initial_indent=lead, subsequent_indent=lead + "    ",
            break_long_words=False, break_on_hyphens=False,
        )  # fmt: skip
    return "\n".join(out).replace(NB, " ")
