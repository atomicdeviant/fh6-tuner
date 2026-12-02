"""Offline, source-derived guidance. This module never generates a preset."""
from copy import deepcopy
import json
from pathlib import Path


CATALOG = json.loads((Path(__file__).parent / 'data/tuning_guidance.json').read_text(encoding='utf-8'))


def public_guidance():
    return deepcopy(CATALOG)


def matched_guidance(mode, fields, drivetrain, inventory=None, summary=None):
    template = CATALOG['modes'][mode]
    observations = summary or {}
    matches = []
    for rule in template['rules']:
        if rule.get('drivetrains') and drivetrain not in rule['drivetrains']:
            continue
        controls = [key for key in rule['controls'] if key in fields]
        if not controls:
            continue
        item = {**deepcopy(rule), 'controls': controls, 'evidence': [], 'comparisons': []}
        for key in controls:
            field = fields[key]
            if 'range' in rule:
                factor = .0689475729 if rule['unit'] == 'psi' and field['unit'] == 'bar' else 1
                if field['unit'] != rule['unit'] and factor == 1:
                    continue
                low, high = [value * factor for value in rule['range']]
                item['comparisons'].append({'id': key, 'value': field['value'], 'unit': field['unit'],
                    'range': [round(low, field['decimals']), round(high, field['decimals'])],
                    'inside': low <= field['value'] <= high})
        signal = rule.get('signal')
        drift = observations.get('drift', {})
        if signal == 'limiter' and drift.get('low_gear_samples', 0) >= 30:
            item['evidence'].append(f"{drift['low_gear_near_limit_fraction']:.0%} of sampled powered low-gear driving was near the RPM limit.")
        if signal == 'wheelspin' and observations.get('acceleration_samples', 0) >= 30:
            item['evidence'].append(f"Driven-wheel slip exceeded 1 in {observations['wheelspin_fraction']:.0%} of sampled straight acceleration.")
        if signal == 'bottoming' and observations.get('samples', 0) >= 200:
            item['evidence'].append(f"Suspension travel exceeded 97% in {observations['bottoming_fraction']:.0%} of driving samples.")
        matches.append(item)
    return {'id': mode, 'title': template['title'], 'rules': matches,
            'sources': [{**CATALOG['sources'][key], 'id': key} for key in template['sources']],
            'drivetrain': drivetrain or 'Unconfirmed', 'controls': len(fields),
            'parts': len(inventory['parts']) if inventory else None,
            'note': 'Reference guidance, not a universal preset. Current values come from recordings; driving evidence comes from recent telemetry.'}
