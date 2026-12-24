"""Log fields are untrusted data. Keep opaque payloads and lines with credentials out of tool output."""

import re

_PROTECTED = re.compile(
    r"(?i)(?:authorization|secret|token|cookie|signature|api[_-]?key|private[_ -]?key|password|passwd|"
    r"bearer\s|oauth\s|access[_-]?key|[a-z]+://[^/\s]+@|https?://[^\s?]+\?|"
    r"(?:^|\s)(?:gh[pousr]_|y0_|t1\.|eyJ)[\w.-]{12,})"
)


def safe_log(text):
    if "PRIVATE KEY-----" in text:
        return "[protected key material withheld]"
    lines = []
    continuation = False
    for line in text.splitlines():
        sensitive = _PROTECTED.search(line) is not None
        protected = sensitive or continuation
        lines.append("[protected log line withheld]" if protected else line)
        continuation = (sensitive and line.rstrip().endswith((":", "="))) or (
            continuation and (not line.strip() or line[:1].isspace())
        )
    return "\n".join(lines)
