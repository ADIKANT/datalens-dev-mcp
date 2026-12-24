"""Data-transfer reads with decimal page sizes and bounded provider log selectors."""

from datetime import UTC, datetime

from datalens_dev_mcp.api.errors import InputContractError
from datalens_dev_mcp.api.private import check_portable
from datalens_dev_mcp.objects.navigation import invalid
from datalens_dev_mcp.objects.platform_access import page, page_options, require
from datalens_dev_mcp.objects.platform_logs import safe_log


def get(runtime, transfer_id):
    require(runtime, "getDataTransfer")
    item = runtime.api.read("getDataTransfer", {"id": transfer_id})
    if item["id"] != transfer_id:
        raise invalid("Unexpected data transfer ID")
    check_portable(item)
    return item


def _times(data, params, pairs):
    stamps = []
    for field, wire in pairs:
        if field not in data:
            continue
        try:
            value = datetime.fromisoformat(data[field])
            if not value.tzinfo:
                raise ValueError
            value = value.astimezone(UTC)
        except (ValueError, OverflowError) as exc:
            raise InputContractError("Use an ISO timestamp with time zone") from exc
        stamps.append(value)
        params[wire] = {"seconds": str(int(value.replace(microsecond=0).timestamp()))}
        if value.microsecond:
            params[wire]["nanos"] = value.microsecond * 1000
    if len(stamps) == 2 and stamps[1] < stamps[0]:
        raise InputContractError("Expected an ordered log interval")


def read(runtime, action, **data):
    if action == "get":
        return {"ok": True, "transfer": get(runtime, data["transfer_id"])}
    args = page_options(data, strings=True)
    if action == "list":
        require(runtime, "listDataTransfers")
        result = page(runtime.api.read("listDataTransfers", args), "transfers", args)
        if "collectionId" in args and any(row["collectionId"] != args["collectionId"] for row in result["items"]):
            raise invalid("Transfer outside requested collection")
        check_portable(result["items"])
        return result
    require(runtime, "getDataTransferLogs")
    log = {"title": data["title"], "transferId": data["transfer_id"]}
    if ("log_operation_id" in data) != (data["log_type"] == "operation"):
        raise InputContractError("Pass an operation ID for operation logs only")
    if data["log_type"] == "operation":
        log["operationLog"] = {"operationId": data["log_operation_id"]}
    else:
        log["replicationLog"] = {}
    criteria = {b: data[a] for a, b in (("levels", "levels"), ("order", "logsOrder")) if a in data}
    _times(data, criteria, (("since", "since"), ("until", "until")))
    _times(data, log, (("from_time", "fromTime"), ("to_time", "toTime")))
    if criteria:
        args["criteria"] = criteria
    args["logEntity"] = log
    get(runtime, data["transfer_id"])
    raw = runtime.api.read("getDataTransferLogs", args)
    result = page(raw, "logEvents", args)
    result["previous_page_token"] = raw["previousPageToken"] or None
    result["items"] = [
        {"created_at": row["createdAt"], "level": row["level"], "message": safe_log(row["message"])}
        for row in result["items"]
    ]
    return result
