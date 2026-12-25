"""Exercise the packaged selector example with deterministic events, without a DataLens session."""

import json
from pathlib import Path

from datalens_dev_mcp.api.schemas import OperationRegistry
from datalens_dev_mcp.api.sdk_adapter import prepare_dashboard_wire
from datalens_dev_mcp.authoring.validation import validate_drafts

GUIDE = Path(__file__).resolve().parents[1] / "skills/datalens-dashboard/references/composition.md"
URL = "https://example.invalid/overview?compare=South"


def groups(edition):
    example = GUIDE.read_text(encoding="utf-8").split("## Apply and reset in a selector group")[1]
    area = json.loads(example.split("```json")[1].split("```")[0])
    member = dict(area["members"][0], item_id="compare", param_name="compare", title="Comparison")
    other = dict(area, item_id="other", at=[0, 2, 36, 2], apply_button=False, members=[member])
    draft = {"object_type": "dashboard", "name": "Areas", "client_ref": "example",
             "dashboard": {"tabs": [{"title": "Overview", "items": [area, other]}]}}
    result = validate_drafts([draft], installation=edition)
    assert result["ok"] and result["provider_writes"] == 0, result
    assert [w["path"] for w in result["warnings"] if w["code"] == "selector_apply_unverified"] == [
        "drafts/0/dashboard/tabs/0/items/0/apply_button"]
    wire = json.loads(prepare_dashboard_wire(draft, {"workbook_id": "synthetic"}, installation=edition))
    OperationRegistry.load(edition).validate("createDashboard", wire)
    return [item["data"] for item in wire["entry"]["data"]["tabs"][0]["items"]]


# This is a test double. Release each simulated event explicitly to test both orders
# without relying on a machine's speed or claiming that the provider uses this sequence.
PAGE = """<!doctype html><meta charset="utf-8"><title>Selector checks</title>
<form id="areas"></form><form id="other"></form>
<p>Sum <output id="total"></output> Rows <span id="heading"></span> <output id="count"></output></p>
<script>
const rows = {North: [11, 19], South: [7]};
const query = new URLSearchParams(location.search);
function mount(id, settings) {
    const form = document.getElementById(id), field = document.createElement("select");
    const {source, title} = settings.group[0], initial = source.defaultValue[0];
    form.append(title, field);
    for (const {value, title} of source.acceptableValues) field.add(new Option(title, value));
    field.value = query.get(source.fieldName) || initial;
    let applied = field.value, pending = applied, held = false;
    const events = {apply: 0, reset: 0, changes: 0};
    function button(name, handler) {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = name;
        b.disabled = true;
        b.onclick = handler;
        form.append(b);
        return b;
    }
    function paintSum() {
        document.querySelector("#total").value = rows[applied].reduce((a, b) => a + b);
        document.querySelector("#heading").textContent = applied;
    }
    function paintCount() { document.querySelector("#count").value = rows[applied].length; }
    function link() {
        const url = new URL(location.href);
        url.searchParams.set(source.fieldName, applied);
        history.replaceState(null, "", url);
    }
    function commit() {
        if (pending === applied) return;
        applied = pending;
        events.changes++;
        if (id === "areas") paintSum();
        if (reset) reset.disabled = true;
    }
    function accept() {
        pending = field.value;
        if (!apply) commit();
    }
    const apply = settings.buttonApply && button("Apply", () => { events.apply++; commit(); });
    const reset = settings.buttonReset && button("Reset", () => { events.reset++; field.value = initial; accept(); });
    function ready() {
        field.disabled = false;
        if (apply) apply.disabled = false;
        if (reset) reset.disabled = applied === initial;
    }
    field.disabled = true;
    field.onchange = () => { if (!held) accept(); };
    if (id === "areas") { paintSum(); paintCount(); }
    return {events, ready, paintCount, link, holdInput() { held = true; }, releaseInput() { held = false; accept(); }};
}
const [area, other] = GROUPS.map((settings, i) => mount(i ? "other" : "areas", settings));
</script>"""


def view(page):
    return (page.locator("#areas select").input_value(), page.locator("#total").inner_text(),
            page.locator("#count").inner_text(), page.locator("#other select").input_value())


def verify_selector_apply(browser, edition):
    body = PAGE.replace("GROUPS", json.dumps(groups(edition)))

    def open_view(url):
        page = browser.new_page(offline=True, service_workers="block")
        page.route("**/*", lambda r: r.fulfill(content_type="text/html", body=body)
                   if r.request.url.startswith("https://example.invalid/overview?") else r.abort())
        page.goto(url)
        return page

    def replay(url):
        separate = open_view(url)
        try:
            separate.evaluate("area.ready(); other.ready()")
            return view(separate)
        finally:
            separate.close()

    north, south = ("North", "30", "2", "South"), ("South", "7", "1", "South")
    for scenario in ("ordinary", "quick", "pending"):
        page = open_view(URL)
        try:
            apply = page.locator("#areas").get_by_role("button", name="Apply")
            reset = page.locator("#areas").get_by_role("button", name="Reset")
            other = page.locator("#other").get_by_role("button", name="Reset")
            assert view(page) == north and apply.is_disabled() and other.is_disabled()
            page.evaluate("area.ready()")
            assert apply.is_enabled() and reset.is_disabled() and other.is_disabled()
            page.evaluate("other.ready()")
            assert other.is_enabled() and not page.locator("#other").get_by_role("button", name="Apply").count()
            before = page.url
            if scenario == "pending":
                page.evaluate("area.holdInput()")
            page.locator("#areas select").select_option("South")
            if scenario == "ordinary":
                assert view(page) == ("South", "30", "2", "South") and apply.is_enabled()
            apply.click()
            if scenario == "pending":
                page.evaluate("area.releaseInput()")
                assert view(page) == ("South", "30", "2", "South")
                assert replay(page.url) == north
                assert page.evaluate("area.events") == {"apply": 1, "reset": 0, "changes": 0}
                # A separate user action in this fixture, only after proven non-application.
                apply.click()
            clicks = 2 if scenario == "pending" else 1
            # The next tile already has the new title while its previous body is still visible.
            assert page.locator("#heading").inner_text() == "South"
            assert view(page) == ("South", "7", "2", "South") != south
            page.evaluate("area.paintCount()")
            assert view(page) == south and reset.is_disabled() and other.is_enabled()
            assert replay(page.url) == north
            page.evaluate("area.link(); area.ready()")
            assert reset.is_enabled() and replay(page.url) == south and replay(before) == north
            assert page.evaluate("area.events") == {"apply": clicks, "reset": 0, "changes": 1}

            reset.click()
            assert view(page) == ("North", "7", "1", "South")
            apply.click()  # This fixture stages the reset.
            page.evaluate("area.paintCount(); area.link(); area.ready()")
            assert reset.is_disabled() and view(page) == replay(page.url) == north
            assert page.evaluate("area.events") == {"apply": clicks + 1, "reset": 1, "changes": 2}
            assert page.evaluate("other.events.changes") == 0
            other.click()
            assert view(page) == ("North", "30", "2", "North")
            assert page.evaluate("other.events") == {"apply": 0, "reset": 1, "changes": 1}
        finally:
            page.close()
    print(json.dumps({"selector_apply": edition, "ordinary": True, "quick": True, "explicit_recovery": True,
                      "reset": True, "title_precedes_body": True, "link_replay": True}))
