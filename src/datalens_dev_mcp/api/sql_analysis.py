"""Parse statements without evaluating, rewriting or logging user SQL."""

from __future__ import annotations

import logging
import threading

from datalens_dev_mcp.api.errors import InputContractError


class _PrivateParse(logging.Filter):
    def __init__(self):
        super().__init__()
        self.caller = threading.get_ident()

    def filter(self, record):
        # Unsupported-statement warnings may include entire SQL literals.
        return record.thread != self.caller


def statements(query: str, dialect=None):
    from sqlglot import exp, parse
    from sqlglot.errors import SqlglotError

    if not query.strip() or len(query) > 1_000_000 or "\x00" in query:
        raise InputContractError("Expected nonempty bounded SQL without null bytes")
    silent = _PrivateParse()
    logger = logging.getLogger("sqlglot")
    logger.addFilter(silent)
    try:
        parsed = parse(query, read=dialect)
    except (ValueError, SqlglotError, RecursionError, TypeError, IndexError, KeyError, OverflowError):
        raise InputContractError("Cannot parse every SQL statement in the selected dialect") from None
    finally:
        logger.removeFilter(silent)
    result = [node for node in parsed if node is not None and not isinstance(node, exp.Semicolon)]
    if not result or len(result) > 1000:
        raise InputContractError("Expected between one and 1000 SQL statements")
    return result


def validate_alert(query: str):
    from sqlglot import exp

    nodes = statements(query)
    if len(nodes) != 1 or not isinstance(nodes[0], exp.Select):
        raise InputContractError("An SQL alert requires one analytical SELECT")
    node = nodes[0]
    if (
        len(node.expressions) != 1
        or node.expressions[0].is_star
        or node.find(exp.DML, exp.DDL, exp.Command, exp.Lock, exp.Into, exp.Execute, exp.Copy, exp.Anonymous)
    ):
        raise InputContractError("Use a single read-only expression without dynamic functions in an alert")
    limit = node.args.get("limit")
    if limit and (not isinstance(limit.expression, exp.Literal) or limit.expression.this != "1"):
        raise InputContractError("SQL alerts accept at most one result row")
