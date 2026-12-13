import json
from pathlib import Path
a,b=[json.loads(Path(__file__).with_name(name+'.json').read_text()) for name in ('before','after')]
for key in ('package_sha256','layout_read_sha256','paid_fitted_source_sha256','export_sha256','export_pixels','visible_active_steps_by_track'):
    assert a[key]==b[key], key
for r,n in [(a,167),(b,3)]:
    assert r['editable_layers']==183
    assert r['asset_render_and_export_identical_after_cold_browser_reattach'] and r['label_edit_undo_exact']
    assert r['changed_rgb_pixels_outside_grid_and_keyboard']==r['provider_submits']==r['provider_quotes']==0
    assert r['agent_tool_calls']==dict(skill=3,add_shape=n,add_text=16,export_artboard=1)
    print(sum(r['agent_tool_calls'].values()), r['export_sha256'])
