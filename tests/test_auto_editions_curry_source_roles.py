from copy import deepcopy
import pytest
from auto_editions_onboarding import detect, NeedsRepair

SOURCE = dict(product_gid='gid://shopify/Product/8891406713139', file_id='id:u1tYiAa2O-AAAAAAAAAbPg',
              revision='0165da2987fa5f7000000036d367e13',
              content_hash='63d2db601564e97a8d5e7ba548f84d0b10ddeab2dc0f86a7ab42fcae41da494b')


def inspected():
    layers = []
    # Independent values from the original read-only Photoshop inspection.
    inspected_roles = {
        'number': dict(name='No. 62/100', layer_id=343, kind='text', bounds_px=[5716, 4625, 6508, 4726]),
        'plaque': dict(name='Generative Fill 7', layer_id=348, kind='smart_object', bounds_px=[0, 4428, 7016, 4961]),
    }
    for role in ('number', 'plaque'):
        row = deepcopy(inspected_roles[role])
        row.update(path=[dict(name=row.pop('name'))], visible=True, editable=True,
                   fonts=[dict(installed=True)], layout=dict(font='ProximaNova-Regular'))
        if role == 'number': row['text'] = 'No. 62/100'
        layers.append(row)
    return dict(document=dict(width_px=7016, height_px=4961, profile='sRGB IEC61966-2.1'), layers=layers)


def test_original_curry_footer_and_number_are_admitted_without_altering_source_style():
    report = inspected(); original = deepcopy(report)
    result = detect(report, 100, source=SOURCE)
    assert result['reference_number'] == 62
    assert result['number_layer'] == 'No. 62/100' and result['plaque_layer'] == 'Generative Fill 7'
    assert result['source_dimensions'] == [7016, 4961] and report == original


@pytest.mark.parametrize('change', ['source', 'revision', 'number_id', 'plaque_id', 'bounds', 'canvas', 'hidden', 'font'])
def test_curry_role_evidence_cannot_follow_changed_source_or_native_layers(change):
    report = inspected(); source = deepcopy(SOURCE)
    if change == 'source': source['content_hash'] = 'a' * 64
    if change == 'revision': source['revision'] = 'changed'
    if change == 'number_id': report['layers'][0]['layer_id'] += 1
    if change == 'plaque_id': report['layers'][1]['layer_id'] += 1
    if change == 'bounds': report['layers'][0]['bounds_px'][0] += 1
    if change == 'canvas': report['document']['width_px'] += 1
    if change == 'hidden': report['layers'][1]['visible'] = False
    if change == 'font': report['layers'][0]['fonts'][0]['installed'] = False
    with pytest.raises((ValueError, NeedsRepair)): detect(report, 100, source=source)
