"""DataLens transfer modes, UTC schedule and reviewed column names."""

from __future__ import annotations

import re
from copy import deepcopy

from datalens_dev_mcp.api.errors import InputContractError

MODES = {"regular": "regular", "cdc": "increment", "one_time": "oneTime"}
CONNECTORS = ("postgres", "mysql", "greenplum", "clickhouse")
_CRON_BOUNDS = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))


def _check_cron(value):
    """The API consumes a five-field UTC expression. Reject silent local-time reinterpretation."""
    parts = value.split()
    if len(parts) != 5 or len(value) > 256:
        raise InputContractError("Use a five-field UTC cron schedule")
    for index, (part, (low, high)) in enumerate(zip(parts, _CRON_BOUNDS, strict=True)):
        names = ()
        if index == 3:
            names = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
        if index == 4:
            names = ("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT")
        for piece in part.split(","):
            rule, slash, step = piece.partition("/")
            if slash and (not re.fullmatch(r"[0-9]{1,3}", step) or not 1 <= int(step) <= high - low + 1):
                raise InputContractError("Invalid cron step")
            if rule == "*":
                continue
            bounds = rule.split("-")
            values = []
            for token in bounds:
                if token.upper() in names:
                    number = names.index(token.upper()) + low
                elif re.fullmatch(r"[0-9]{1,3}", token):
                    number = int(token)
                else:
                    raise InputContractError("Invalid cron field")
                if not low <= number <= high:
                    raise InputContractError("Cron field outside its range")
                values.append(number)
            if len(values) > 2 or values[0] > values[-1]:
                raise InputContractError("Invalid cron range")


def select_tables(change, old):
    if "tables" in change and change.get("all_tables"):
        raise InputContractError("Choose either explicit tables or all_tables")
    if "tables" in change:
        return list(change["tables"])
    if change.get("all_tables"):
        return []
    if "all_tables" in change or old is None:
        raise InputContractError("Specify the table list or deliberately select all tables")
    return list(old["tables"])


def mode_config(change, old, tables, kind):
    previous = old.get("type", {}) if old else {}
    native = MODES[change["mode"]] if change.get("mode") else previous["type"]
    if native != "regular" and set(change) & {"schedule_utc", "time_zone", "incremental_tables"}:
        raise InputContractError("Schedules and cursors belong to regular copies")
    if native != "increment" and set(change) & {"slot_byte_lag_limit", "collapse_inherit_table"}:
        raise InputContractError("WAL and inheritance settings require a PostgreSQL CDC transfer")
    if any(not t.strip() or t != t.strip() or any(ord(c) < 32 for c in t) for t in tables):
        raise InputContractError("Check each table identifier")
    if native == "increment":
        if kind != "postgres" or len(tables) != 1 or re.search(r"[*?%\[\]]", tables[0]):
            raise InputContractError("CDC needs one explicit PostgreSQL table without wildcards")
        return {"increment": {}}
    if native == "oneTime":
        return {"oneTime": {}}
    cfg = deepcopy(previous.get("regular", {}))
    if "schedule_utc" in change:
        cfg["cronExpression"] = change["schedule_utc"]
    _check_cron(cfg.get("cronExpression", ""))
    if "incremental_tables" in change:
        cfg["tables"] = [
            {
                "tableNamespace": row["table_namespace"],
                "tableName": row["table_name"],
                "cursorColumn": row["cursor_column"],
                "initialState": row.get("initial_state", ""),
            }
            for row in change["incremental_tables"]
        ]
    seen = set()
    for row in cfg.get("tables", []):
        table = row["tableNamespace"] + "." + row["tableName"]
        if (
            not row.get("cursorColumn", "").strip()
            or table in seen
            or tables
            and table not in tables
            and row["tableName"] not in tables
        ):
            raise InputContractError("Check cursor name, schema, selected table and duplicate cursor assignments")
        seen.add(table)
    return {"regular": cfg}


def wire_config(config):
    """Response discriminators are read-only. Keep the provider's nested mode settings."""
    result = deepcopy(config)
    for field in ("source", "destination", "type"):
        result[field].pop("endpoint" if field != "type" else "type", None)
    return result


def normalized(config):
    config = wire_config(config)
    config.setdefault("tables", [])
    regular = config["type"].get("regular")
    if regular is not None:
        regular.setdefault("tables", [])
        for item in regular["tables"]:
            item.setdefault("initialState", "")
    return config
