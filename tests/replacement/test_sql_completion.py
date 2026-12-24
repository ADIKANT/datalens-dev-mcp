"""Separate a completed statement from a verified cancellation."""

from test_sql_editor import RAW, execute, phase, prepare, starts


def test_ending_execution_does_not_confirm_cancellation(installation):
    site = installation()
    prepare(site)
    execute(site)
    phases = iter([phase("running", ready=0), phase("success")])
    site.routes["getAsyncSqlQueryStatus"] = lambda _: next(phases)
    site.routes["cancelAsyncSqlQuery"] = phase("cancelled", ready=0)
    response = site.invoke("sql_cancel", start_operation_id="first", operation_id="halt")
    assert not response["ok"] and not response["cancellation_verified"] and response["query_status"] == "success", (
        response
    )
    assert response["code"] == "sql_completed_before_cancel"
    assert len(starts(site)) == 1


def test_retained_execution_cannot_look_like_a_second_success(installation):
    site = installation()
    prepare(site)
    site.routes["runRawSqlQuery"]["query"] = "SELECT 42 AS other"
    answer = execute(site, RAW)
    assert not answer["ok"] and answer["status"] == "inconclusive" and not answer.get("results")
    assert len(starts(site)) == 1
    again = execute(site, RAW)
    assert again["status"] == "inconclusive" and len(starts(site)) == 1


def test_synchronous_result_positions_must_match_statements(installation):
    site = installation()
    prepare(site)
    site.routes["runRawSqlQuery"]["statementPositions"] = [[0, 17], [18, 22]]
    answer = execute(site, RAW)
    assert not answer["ok"] and answer["status"] == "inconclusive" and not answer.get("results")


def test_receipt_clears_unknown_code_after_late_cancellation(installation):
    site = installation()
    prepare(site)
    execute(site)
    site.routes["getAsyncSqlQueryStatus"] = phase("running", ready=0)
    site.routes["cancelAsyncSqlQuery"] = TimeoutError()
    site.invoke("sql_cancel", start_operation_id="first", operation_id="stop")
    site.routes["getAsyncSqlQueryStatus"] = phase("cancelled", ready=0)
    receipt = site.invoke("operation_reconcile", operation_id="stop")
    assert "code" not in receipt and receipt["cancellation_verified"] and receipt["ok"], receipt
