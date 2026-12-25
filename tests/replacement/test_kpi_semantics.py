import json
import subprocess

import pytest

from datalens_dev_mcp.assets.recipes import renderer_source
from datalens_dev_mcp.authoring.recipes import compile_recipe, list_recipes


def render(value, previous, *, comparison_enabled=True, tooltip_target='kpi-delta', **semantics):
    config = list_recipes()['kpi_sparkline']['visual_contract']
    config['locale'] = 'en'
    config['kpi'].update(semantics)
    config['comparison']['enabled'] = comparison_enabled
    config['tooltip']['raw_values'] = True  # Explicit precision diagnostics.
    config['labels'].update(unit='%' if semantics.get('value_scale') else 'ms', precision=1)
    data = {'value': value, 'previous': previous, 'points': [{'date': 'day', 'value': value}]}
    source = renderer_source('kpi_sparkline_renderer.js')
    script = "const vm=require('node:vm'); const Editor={wrapFn:x=>x,generateHtml:x=>x};" + source
    script += '\nconst r=module.exports('+json.dumps(data)+','+json.dumps(config)+');'
    script += "const invoke=(w,e)=>vm.runInNewContext('('+w.fn.toString()+')',{Editor})(e,...w.args);"
    script += "console.log(JSON.stringify({body:invoke(r.render,{width:300,height:180}),tooltip:invoke(r.tooltip.renderer,{target:{getAttribute:()=> " + json.dumps(tooltip_target) + "}})}));"
    return json.loads(subprocess.check_output(['node','-e',script],text=True))


@pytest.mark.parametrize('current,previous,direction,ink,background', [
    (240, 200, 'lower_is_better', 'danger', 'danger-light'),
    (200, 240, 'lower_is_better', 'positive', 'positive-light'),
    (120, 100, 'higher_is_better', 'positive', 'positive-light'),
    (120, 100, 'neutral', 'primary', 'generic'),
])
def test_direction(current, previous, direction, ink, background):
    body = render(current, previous, direction=direction)['body']
    badge = body.split('data-id="kpi-delta"', 1)[1].split('>', 1)[0]
    assert f'var(--g-color-base-{background},' in badge
    assert f'color:color-mix(in srgb,var(--g-color-text-{ink},' in badge
    if direction == 'neutral':
        assert '--g-color-text-positive' not in badge and '--g-color-text-danger' not in badge


@pytest.mark.parametrize('current,previous,scale',[(84,80,'percent'),(.84,.8,'fraction')])
@pytest.mark.parametrize('kind,text',[('percentage_points','+4 pp'),('relative','+5%')])
def test_percentage(current,previous,scale,kind,text):
    result=render(current,previous,value_scale=scale,delta_kind=kind)
    assert text in result['body'] and text in result['tooltip']
    assert '84%' in result['body'] and '80%' in result['tooltip'] and ' %' not in result['tooltip']


def test_units_raw_precision_and_baselines():
    result=render(240.12345,200,delta_kind='absolute')
    assert '+40.1 ms' in result['body'] and '240.12345 ms' in result['tooltip']
    for previous in (0,None):
        result=render(10,previous)
        assert 'n/a' in result['body']
        assert 'Infinity' not in str(result)
    assert '+50%' in render(-10,-20)['body']
    assert '+10.0 ms' in render(10,0,delta_kind='absolute')['body']
    for previous in (0, None, 5):
        hidden = render(10, previous, comparison_enabled=False, tooltip_target='kpi-value')
        assert 'kpi-value' in hidden['body'] and '<svg' in hidden['body']
        assert 'kpi-previous' not in hidden['body'] and 'kpi-delta' not in hidden['body']
        assert 'Previous' not in hidden['tooltip'] and 'Change' not in hidden['tooltip']
        assert '10.0 ms' in hidden['tooltip']
        assert render(10, previous, comparison_enabled=False)['tooltip'] == ''


def test_binding_semantics_and_reference_priority(tmp_path):
    bindings={'metric':{'label':'orders','direction':'lower_is_better'},'date':{},'comparison':{},'prepared_data':{'value':120,'previous':100,'points':[]}}
    draft=compile_recipe('kpi_sparkline',bindings,reference={'kpi':{'direction':'higher_is_better'}},user_config_path=tmp_path/'none')['draft']
    assert draft['config']['kpi']['direction']=='higher_is_better'
    assert compile_recipe('kpi_sparkline',bindings,user_config_path=tmp_path/'none')['draft']['config']['kpi']['direction']=='lower_is_better'
    bindings['metric']={'label':'orders'}
    assert compile_recipe('kpi_sparkline',bindings,user_config_path=tmp_path/'none')['draft']['config']['kpi']['direction']=='neutral'
    with pytest.raises(ValueError,match='direction'):
        compile_recipe('kpi_sparkline',bindings,presentation={'kpi':{'direction':'guess'}},user_config_path=tmp_path/'none')


def test_fraction_raw_value_keeps_its_scale():
    result = render(.84, .8, value_scale='fraction')
    assert '0.84 (fraction)' in result['tooltip']
    assert '0.84 %' not in result['tooltip']


def test_profile_reference_and_explicit_priority(tmp_path):
    user = tmp_path / 'authoring.json'
    user.write_text(json.dumps({'families': {'kpi_sparkline': {'kpi': {'direction': 'higher_is_better'}}}}))
    bindings = {'metric': {'direction': 'neutral'}, 'date': {}, 'comparison': {}, 'prepared_data': {'value': 120, 'previous': 100, 'points': []}}
    def contract(**kwargs):
        return compile_recipe('kpi_sparkline', bindings, user_config_path=user, **kwargs)['draft']['config']['kpi']
    assert contract()['direction'] == 'higher_is_better'
    assert contract(reference={'kpi': {'direction': 'lower_is_better'}})['direction'] == 'higher_is_better'
    assert contract(reference={'kpi': {'direction': 'lower_is_better'}}, presentation={'kpi': {'direction': 'neutral'}})['direction'] == 'neutral'


@pytest.mark.parametrize(
    "current,previous,kind,scale,now,prior,change",
    [
        (8.137, 8.132, "absolute", None, "8.137", "8.132", "+0.0050 ms"),
        (37.499, 37.501, "percentage_points", "percent", "37.499%", "37.501%", "-0.002 pp"),
        (0.998, 1.0, "relative", "fraction", "99.8%", "100.0%", "-0.2%"),
        (0.002, 0.001, "percentage_points", "fraction", "0.2%", "0.1%", "+0.1 pp"),
        (100.1, 100, "relative", None, "100.1", "100.0", "+0.1%"),
        (100.8, 100, "relative", None, "100.8", "100.0", "+0.8%"),
        (99.2, 100, "relative", None, "99.2", "100.0", "-0.8%"),
    ],
)
def test_close_values_and_signed_changes_survive_rounding(current, previous, kind, scale, now, prior, change):
    options = {"value_scale": scale} if scale else {}
    out = render(current, previous, delta_kind=kind, **options)
    for section in ("body", "tooltip"):
        visible = out[section].split("Raw value")[0]
        assert now in visible
        assert prior in visible
        assert change in visible
        assert "+&lt;" not in visible


def test_precision_changes_only_for_a_visible_comparison():
    for enabled, previous in ((False, .009), (True, .005), (True, None)):
        out = render(.005, previous, value_scale="fraction", comparison_enabled=enabled)
        assert "&lt;1%" in out["body"]
    out = render(20.02, 20.02, delta_kind="absolute")
    assert "20.0" in out["body"] and "20.02" not in out["body"]
    assert "0.0 ms" in out["tooltip"]
