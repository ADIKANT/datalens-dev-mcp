import json
import subprocess

from datalens_dev_mcp.authoring.recipes import compile_recipe
from datalens_dev_mcp.editor.validation import validate_editor_draft


def test_static_selector_exports_documented_controls_and_string_defaults(tmp_path):
    draft = compile_recipe(
        "selector",
        {
            "parameter": {"name": "region", "default": 7},
            "options": [{"title": "Synthetic region", "value": 7}],
            "consumers": ["synthetic-chart"],
        },
        user_config_path=tmp_path / "absent.json",
    )["draft"]
    assert validate_editor_draft(draft)["ok"]
    assert "config.json" not in draft["tabs"]
    js = draft["tabs"]["controls.js"] + "\nconsole.log(JSON.stringify(module.exports));"
    output = subprocess.check_output(["node", "-e", js], text=True)
    controls = json.loads(output)["controls"]
    assert controls[0]["type"] == "select"
    assert controls[0]["width"] == "99%"
    assert controls[0]["param"] == "region"
    assert controls[0]["content"] == [{"title": "Synthetic region", "value": "7"}]
    assert "updateParams" not in js
    params = subprocess.check_output(
        ["node", "-e", draft["tabs"]["params.js"] + "console.log(JSON.stringify(module.exports));"], text=True
    )
    assert json.loads(params) == {"region": ["7"]}

    from datalens_dev_mcp.assets.recipes import renderer_source
    source = renderer_source("selector_renderer.js")
    config = {"selector": {"param_name": "region", "apply": True, "reset": True}, "visible_title": {}}
    js = source + "\nconsole.log(JSON.stringify(module.exports([], " + json.dumps(config) + ")));"
    actions = json.loads(subprocess.check_output(["node", "-e", js], text=True))["controls"]
    assert "width" not in actions[0] and not actions[0]["updateOnChange"]
    assert [button["onClick"]["action"] for button in actions[1:]] == ["setParams", "setInitialParams"]


def test_excess_options_should_not_abort_the_entire_selector():
    source = """const options = Editor.getLoadedData().options;
const crowded = options.length > 25;
if (crowded && !search) throw new Error('choose parent');
module.exports = {controls: [{type: 'select', content: options}]};"""
    draft = {"variant": "control_node", "validation_scope": "supplied_tabs", "tabs": {"controls.js": source}}
    checked = validate_editor_draft(draft)
    assert checked["ok"]
    assert [(w["code"], w["path"]) for w in checked["warnings"]] == [
        ("selector_overflow_throw", "tabs/controls.js/3")
    ]
    assert draft["tabs"]["controls.js"] == source
    draft["tabs"]["controls.js"] = "if (items.length >= 50) { /* full */ throw new Error('limit'); }"
    assert "selector_overflow_throw" in {w["code"] for w in validate_editor_draft(draft)["warnings"]}
    for code in [
        "// if (items.length > 100) throw new Error('not code');",
        "if (errors.length > 0) throw new Error('source failed');",
        "if (items.length > 25) { controls.push(search); }",
        "if (schema.length !== 1 || failed) throw new Error('invalid schema');",
        "const large = a.length > 2; if (!large) throw new Error('missing');",
        "{ const large = a.length > 7; } { const large = failed; if (large) throw new Error('invalid'); }",
        "if (!valid || entries.length >= 101) throw new Error('bad source');",
    ]:
        draft["tabs"]["controls.js"] = code
        assert not validate_editor_draft(draft)["warnings"]
