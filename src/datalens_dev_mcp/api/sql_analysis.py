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


def literal_sql_issue(query: str) -> tuple[str, int] | None:
    """Return one location, never SQL values. This does not prove query validity."""
    from sqlglot import Dialect, TokenType
    from sqlglot.errors import SqlglotError

    if len(query) > 1_000_000:
        return None
    try:
        tokens = Dialect.get_or_raise("clickhouse").tokenize(query)
    except (SqlglotError, ValueError, RecursionError, IndexError, OverflowError):
        return None
    pairs = {TokenType.L_PAREN: TokenType.R_PAREN, TokenType.L_BRACKET: TokenType.R_BRACKET,
             TokenType.L_BRACE: TokenType.R_BRACE}
    stack: list[tuple[TokenType, int, int]] = []
    extra = None
    for i, token in enumerate(tokens):
        kind = token.token_type
        if kind in pairs:
            call = (kind == TokenType.L_PAREN and i > 0 and tokens[i - 1].token_type == TokenType.VAR
                    and tokens[i - 1].text.lower() == "if")
            stack.append((pairs[kind], token.line, 1 if call else 0))
        elif kind == TokenType.COMMA and stack and stack[-1][2]:
            closing, line, count = stack.pop()
            stack.append((closing, line, count + 1))
        elif kind in pairs.values():
            if not stack or stack[-1][0] != kind:
                return "sql_delimiter_mismatch", token.line
            _, line, count = stack.pop()
            if count > 3 and not extra:
                extra = ("sql_conditional_arity", line)
    if stack:
        return "sql_delimiter_mismatch", stack[-1][1]
    return extra


def join_using_warnings(query: object, path: str, *, parsed=None) -> list[dict[str, str]]:
    """Review a ClickHouse compatibility risk, never infer an engine or echo SQL."""
    if not isinstance(query, str) or len(query) > 1_000_000 or query.lower().count("using") < 2:
        return []
    from sqlglot import exp

    if parsed is None:
        try:
            parsed = statements(query, "clickhouse")
        except InputContractError:
            # A draft can still contain provider placeholders or another dialect.
            return []
    for statement in parsed:
        for select in statement.find_all(exp.Select):
            seen = False
            for join in select.args.get("joins") or ():
                if join.kind == "ARRAY":
                    break
                keys = join.args.get("using")
                if not keys:
                    continue
                if seen:
                    line = keys[0].meta.get("line")
                    location = f"Строка {line} в тексте SQL. " if line else ""
                    return [{"code": "sql_multiple_join_using", "path": path, "message": (
                        location + "В одном SELECT несколько JOIN с USING. Поддержка в ClickHouse зависит "
                        "от анализатора. Проверьте движок и условия ON с явными именами таблиц. "
                        "Сверьте ключи, число строк и итог после каждого соединения."
                    )}]
                seen = True
    return []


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


DIALECTS = {
    "trino": "trino",
    "clickhouse": "clickhouse",
    "chyt": "clickhouse",
    "postgres": "postgres",
    "greenplum": "postgres",
    "mysql": "mysql",
    "bigquery": "bigquery",
    "mssql": "tsql",
    "oracle": "oracle",
    "snowflake": "snowflake",
    "yq": None,
    "ydb": None,
}


def analyze(query: str, connector: str, *, environment: str, writable: bool, readonly: int | None):
    """Conservatively classify every AST, including writes inside CTEs.

    A classifier cannot prove a routine is pure, that parsing agrees with the server
    or that a scan is inexpensive. Enforce least privilege on the connection itself.
    """
    from sqlglot import exp

    if connector not in DIALECTS:
        raise InputContractError("No reviewed SQL dialect for this connector")
    dialect = DIALECTS[connector]
    parts = statements(query, dialect)
    statements_meta = []
    required = set()
    if len(parts) > 1:
        required.add("allow_multiple")
    for index, node in enumerate(parts):
        effects = set()
        names = {child.key for child in node.walk()}
        if names & {"grant", "revoke", "transaction", "commit", "rollback", "attach", "detach", "set", "pragma", "use"}:
            raise InputContractError("Do not change user grants, transactions or session state through a SQL run")
        if isinstance(node, exp.Command) or not isinstance(
            node,
            (
                exp.Query,
                exp.DDL,
                exp.DML,
                exp.Describe,
                exp.Show,
                exp.Drop,
                exp.Alter,
                exp.TruncateTable,
                exp.LoadData,
                exp.Copy,
                exp.Export,
            ),
        ):
            raise InputContractError("Statement structure is not verified for the selected SQL dialect")
        if names & {
            "insert",
            "update",
            "merge",
            "delete",
            "truncatetable",
            "loaddata",
            "copy",
            "lock",
            "into",
            "replacequery",
        }:
            effects.add("data_change")
        if names & {"create", "drop", "alter", "into", "renametable", "createindex", "truncate", "truncatetable"}:
            effects.add("structure_change")
        if any(
            n.is_star
            or n.args.get("joins")
            or n.args.get("distinct")
            or (n.args.get("from_") and not (n.args.get("limit") or n.args.get("where") or n.find(exp.AggFunc)))
            for n in node.find_all(exp.Select)
        ):
            effects.add("heavy")
        if names & {
            "anonymous",
            "copy",
            "export",
            "loaddata",
            "readcsv",
            "readparquet",
            "readjson",
            "execute",
            "userdefinedfunction",
            "nextvaluefor",
            "currentuser",
            "externaltable",
            "httppost",
            "get",
            "externalfunction",
        } or any(isinstance(t.this, exp.Func) for t in node.find_all(exp.Table)):
            effects.add("external")
            if writable:
                effects.add("data_change")
        if isinstance(node, (exp.DML, exp.DDL)) and not effects & {"data_change", "structure_change"}:
            raise InputContractError("The effect of this SQL statement has not been reviewed")
        if effects & {"data_change", "structure_change"}:
            if not writable:
                raise InputContractError("Changing SQL requires an explicitly write-enabled connection")
            if connector == "clickhouse" and readonly != 0:
                raise InputContractError("ClickHouse changes require Readonly=0 on this connection")
            if environment in {"unknown", "production"}:
                required.add("allow_production_write")
        required.update("allow_" + e for e in effects)
        statements_meta.append(
            {
                "statement_index": index,
                "kind": node.key,
                "effects": sorted(effects) or ["analytical_read"],
                "sources": sorted(
                    {t.sql(dialect=dialect) for t in node.find_all(exp.Table) if isinstance(t.this, exp.Identifier)}
                )[:50],
            }
        )
    warnings = join_using_warnings(query, "query", parsed=parts) if dialect == "clickhouse" else []
    return {
        **({"warnings": warnings} if warnings else {}),
        "statements": statements_meta,
        "statement_count": len(parts),
        "dialect": dialect or "generic",
        "connector": connector,
        "environment": environment,
        "required_authority": sorted(required),
        "cost_estimate": None,
        "cost_review": "Check scan bounds, active compute and source tariff. No query plan was executed.",
        "parameter_binding_verified": False,
    }
