"""Paragraph endings for authored explanations, shared with packaged Editor callbacks."""

import re

ABBREVIATIONS = r"тыс|руб|шт|ед|г|т|п|д|др|мин|сек|ч|кв|мес|см|рис|etc|e\.g|i\.e"
_KEEP_PERIOD = re.compile(rf"(?:\.|\b(?:{ABBREVIATIONS}))\.$", re.IGNORECASE)


def hint_text(value):
    """Drop the final full stop of a prose paragraph. Leave data and line endings alone."""
    if not isinstance(value, str) or "." not in value:
        return value
    lines = value.split("\n")
    fenced = False
    for index, line in enumerate(lines):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if fenced or (index + 1 < len(lines) and lines[index + 1].strip()):
            continue
        text = line.rstrip()
        if (text.endswith(".") and not _KEEP_PERIOD.search(text)
                and "://" not in text and not text.startswith(("    ", "\t"))):
            lines[index] = text[:-1] + line[len(text):]
    return "\n".join(lines)
