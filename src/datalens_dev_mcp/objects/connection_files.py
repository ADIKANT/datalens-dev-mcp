"""Inspect Cloud file imports without treating a parsing preview as a saved connection."""
from datalens_dev_mcp.api.errors import DataLensSafetyError, InputContractError
from datalens_dev_mcp.api.evidence import contracts_for
from datalens_dev_mcp.api.private import check_portable, check_result_cells
from datalens_dev_mcp.objects.navigation import invalid


def status(runtime, file_id, source_id=None):
    args = {"fileId": file_id}
    if source_id is not None:
        args["sourceId"] = source_id
    method = "getFileSourceStatus" if source_id is not None else "getFileStatus"
    contracts_for(runtime, method)
    result = runtime.api.read(method, args)
    if result["file_id"] != file_id or result.get("source_id") != source_id:
        raise invalid("File or source status belongs to another import")
    # Row details, messages, tokens and unreviewed provider codes must stay private.
    return {"ok": True, "status": result["status"], "file_id": file_id, "source_id": source_id,
            "ready": result["status"] == "ready" and "error" not in result,
            "issues": len(result.get("errors", [])) + int("error" in result), "connection_saved": False}


def sources(runtime, file_id):
    contracts_for(runtime, "getFileSources")
    if not status(runtime, file_id)["ready"]:
        raise DataLensSafetyError("Check the file status. Wait for ready before inspecting sources")
    reply = runtime.api.read("getFileSources", {"fileId": file_id})
    rows = reply["sources"]
    ids = {i["source_id"] for i in rows}
    if reply["file_id"] != file_id or "" in ids or len(ids) != len(rows):
        raise invalid("Wrong file or ambiguous source IDs")
    items = [{"source_id": i["source_id"], "title": i["title"], "is_applicable": i["is_applicable"],
              "has_error": "error" in i} for i in rows]
    check_portable(items)
    return items


def inspect_schema(runtime, file_id, source_id, column_types=None, sample_rows=0):
    contracts_for(runtime, "updateFileSource")
    args = {"fileId": file_id, "sourceId": source_id}
    if column_types:
        if len({k["name"] for k in column_types}) != len(column_types):
            raise InputContractError("Choose one type per column")
        args["column_types"] = column_types
    if not any(s["source_id"] == source_id and s["is_applicable"] and not s["has_error"]
               for s in sources(runtime, file_id)):
        raise DataLensSafetyError("Choose an applicable source without a reported error in this file")
    result = runtime.api.read("updateFileSource", args)
    item = result["source"]
    if result["file_id"] != file_id or item["source_id"] != source_id:
        raise invalid("Schema preview does not match the selected source")
    fields = item["raw_schema"]
    answer = {
        "ok": True, "file_id": file_id, "source_id": source_id, "valid": item["is_valid"] and "error" not in item,
        "file_type": item["file_type"], "title": item["title"], "schema": fields, "options": result["options"],
        "data_settings": result["data_settings"], "connection_saved": False, "untrusted_content": True,
    }
    for key in ("sheet_id", "spreadsheet_id"):
        if key in item:
            answer[key] = item[key]
    if column_types:
        requested = {o["name"]: o["user_type"] for o in column_types}
        actual = {f["name"]: f["user_type"] for f in fields or ()}
        answer["overrides_verified"] = bool(fields and answer["valid"] and len(actual) == len(fields)
                                            and requested.items() <= actual.items())
    if sample_rows:
        if not answer["valid"] or not fields or any(len(row) != len(fields) for row in item["preview"]):
            raise DataLensSafetyError("Inspect the schema before reading rows with unverified column positions")
        check_result_cells(fields, item["preview"])
        answer["rows"] = item["preview"][:sample_rows]
    check_portable(answer)
    return answer


def read(runtime, action, file_id, source_id=None, **kwargs):
    if action == "sources":
        return {"ok": True, "file_id": file_id, "sources": sources(runtime, file_id), "untrusted_content": True}
    if action == "schema":
        return inspect_schema(runtime, file_id, source_id, **kwargs)
    return status(runtime, file_id, source_id)
