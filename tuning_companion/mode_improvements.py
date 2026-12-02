"""Explicit, source-linked experiments on the current tune, with no inference API.

Directions follow the authored references. Relative step sizes are conservative
implementation limits, not published optimal settings or car-specific presets.
"""
from copy import deepcopy
from .drift import public_problems

GUIDE = 'forzatune-fh6'
GEARING = 'forzatune-gearing'


def policy(name, source, controls, amount, dial, reason, direction=1, relative=True):
    return dict(name=name, source=source, controls=controls, amount=amount,
                dial=dial, reason=reason, direction=direction, relative=relative)


POLICIES = {
    'push': policy('Pushes wide mid-corner', GUIDE, ['arb.front'], -.05, 'rotation', 'Soften the front roll bar.'),
    'loose_rear': policy('Rear slides mid-corner', GUIDE, ['arb.rear'], -.05, 'stability', 'Soften the rear roll bar.'),
    'exit_push': policy('Pushes wide on throttle', GUIDE, ['differential.front_acceleration'], -2, 'rotation', 'Reduce front throttle lock.', relative=False),
    'exit_slide': policy('Rear slides on throttle', GUIDE, ['differential.rear_acceleration'], -2, 'stability', 'Reduce rear throttle lock.', relative=False),
    'rough': policy('Skips over bumps', GUIDE, ['damping.front_bump', 'damping.rear_bump'], -.05, 'comfort', 'Soften bump damping.'),
    'slow_pull': policy('Feels underpowered', GEARING, ['gearing.final'], .03, 'acceleration', 'Test a shorter final drive for stronger pull. Engine power is unchanged.'),
    'limiter': policy('Redlines too early', GEARING, ['gearing.final'], -.03, 'acceleration', 'Test a longer final drive.', direction=-1),
    'wanders': policy('Wanders on straights', GUIDE, ['alignment.caster'], .1, 'stability', 'Increase caster slightly.', relative=False),
    'fast_rear': policy('Rear unstable in fast corners', GUIDE, ['aero.rear'], .03, 'stability', 'Add rear downforce.'),
    'aero_drag': policy('Trade grip for more speed', GUIDE, ['aero.front', 'aero.rear'], -.03, 'grip', 'Reduce downforce together.', direction=-1),
}
MODE_PROBLEMS = {
    'road': ['limiter', 'slow_pull', 'push', 'loose_rear', 'exit_push', 'exit_slide', 'rough'],
    'drag': ['limiter', 'slow_pull', 'wanders'],
    'rally': ['limiter', 'slow_pull', 'push', 'loose_rear', 'rough', 'exit_push', 'exit_slide'],
    'offroad': ['limiter', 'slow_pull', 'rough', 'push', 'loose_rear'],
    'speed': ['limiter', 'slow_pull', 'fast_rear', 'aero_drag', 'wanders'],
}

GEARING_HINTS = {
    'limiter': 'Longer gearing for more room before the limiter.',
    'slow_pull': 'Shorter gearing for stronger pull. Engine power stays the same.',
}


def public_improvements():
    menus = {'drift': public_problems(), **{mode: [{'id': 'sliders', 'name': 'Choose an improvement'}] +
            [{'id': key, 'name': POLICIES[key]['name'], 'source': POLICIES[key]['source']} for key in keys]
            for mode, keys in MODE_PROBLEMS.items()}}
    for mode, options in menus.items():
        for option in options:
            if option['id'] in GEARING_HINTS:
                option['detail'] = GEARING_HINTS[option['id']]
                if mode == 'drift' and option['id'] == 'slow_pull':
                    option.update(source=GEARING, detail='Shorter final drive to help hold revs in a slide. Engine power stays the same.')
    return menus


def validate_problem(mode, problem):
    if not isinstance(problem, str) or problem not in {p['id'] for p in public_improvements().get(mode, [])}:
        raise ValueError('Choose an improvement for this driving mode.')


def improvement_plan(mode, fields, dials, driven, problem):
    validate_problem(mode, problem)
    item = deepcopy(POLICIES[problem])
    if mode == 'speed' and problem in ('slow_pull', 'limiter'):
        item.update(dial='reach', direction=-1 if problem == 'slow_pull' else 1)
    if mode == 'offroad' and problem == 'loose_rear':
        item.update(dial='rotation', direction=-1)
    controls = [ident for ident in item['controls'] if ident in fields]
    if problem in ('exit_push', 'exit_slide'):
        axle = 'front' if problem == 'exit_push' else 'rear'
        if axle not in driven:
            controls = []
    # Preserve aero balance when only one end can be adjusted. Neither range
    # endpoint nor missing hardware can be inferred from a percentage request.
    if problem == 'aero_drag' and len(controls) != 2:
        controls = []
    strength = 1 + (dials[item['dial']] - 50) / 100 * item['direction']
    proposals = {ident: {'delta': item['amount'] * strength, 'relative': item['relative'],
                        'reasons': [item['reason']], **({'maximum': 6.5} if problem == 'wanders' else {})}
                 for ident in controls}
    status = {key: {'available': key == item['dial'] and bool(controls),
                    'settings': len(controls) if key == item['dial'] else 0,
                    'controls': controls if key == item['dial'] else []} for key in dials}
    return proposals, status, {'problem': problem, 'title': item['name'], 'source': item['source'],
        'approach': item['reason'], 'changed': [], 'deferred': [], 'unchanged': [],
        'note': 'Small test from the current verified tune.' if controls else 'This build has no supported adjustment for that improvement.'}
