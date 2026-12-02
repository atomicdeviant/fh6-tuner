"""Small, deterministic feel adjustments from a recorded tune.

These are bounded tuning experiments, not a physics solver. No weight, tire
compound, upgrade grade or slider endpoint is inferred from telemetry.
"""
from copy import deepcopy
import math

from .engine import clamp, number
from .drift import drift_plan, MANUAL, POLICIES, usable_step
from .guidance import matched_guidance
from .mode_improvements import improvement_plan, validate_problem


def dial(key, label, low, high, detail):
    return {"id": key, "label": label, "low": low, "high": high, "detail": detail, "default": 50}


GRIP = dial("grip", "Stickiness", "Freer", "More planted", "Bias tire pressure and available aero toward grip.")
SPIN = dial("burnout", "Burnout", "Hooks up", "More wheelspin", "Bias driven-tire pressure, first gear and diff lock toward wheelspin.")
ROTATE = dial("rotation", "Corner rotation", "Gentle", "Turns in", "Shift available roll stiffness and differential balance toward rotation.")
STABLE = dial("stability", "Stability", "Lively", "Settled", "Calm the rear with available roll balance and differential settings.")
PUNCH = dial("acceleration", "Acceleration", "Longer pull", "More punch", "Shorten available final-drive gearing. More punch can increase wheelspin.")
COMFORT = dial("comfort", "Bump absorption", "Firm", "More compliant", "Soften available springs and damping for rough surfaces.")
SUPPORT = dial("support", "Suspension support", "Softer", "More support", "Add available spring and bump-damping support.")
RESPONSE = dial("response", "Response", "Relaxed", "Sharper", "Increase available damping and roll stiffness for a sharper response.")
ANGLE = dial("angle", "Drift angle", "Shallow", "Wider slide", "Bias available camber, caster and rear drive. Cannot add steering lock.")
HOLD = dial("hold", "Slide hold", "Loose", "More locked", "Increase available differential lock to help sustain a slide.")
TRANSITION = dial("transition", "Transitions", "Smooth", "Quicker", "Bias roll balance and damping toward faster direction changes.")
REACH = dial("reach", "Top-speed gearing", "Shorter", "Longer", "Lengthen available final drive. Engine power still limits actual speed.")

MODES = {
    "road": {"name": "Road", "detail": "Find grip and a clean line.", "dials": [GRIP, ROTATE, STABLE, PUNCH, COMFORT]},
    "drift": {"name": "Drift", "detail": "Improve one behavior, then test the car.", "dials": [
        {**SPIN, "detail": "Adjust rear pressure and throttle lock separately from gearing."},
        {**ANGLE, "detail": "Adjust front bite and available AWD rear bias in small steps."},
        {**HOLD, "detail": "Adjust 2nd/3rd and rear acceleration lock. Preserve 1st and coast lock."},
        {**TRANSITION, "detail": "Adjust rear response. Recovery and entry passes reduce coast lock without reducing throttle lock."},
        {**PUNCH, "detail": "Adjust low gearing in small steps. A limiter complaint always lengthens gearing."}]},
    "drag": {"name": "Drag", "detail": "Dial in the launch and the pull.", "dials": [GRIP, SPIN, PUNCH, STABLE, SUPPORT]},
    "rally": {"name": "Rally", "detail": "Stay composed when the surface changes.", "dials": [GRIP, ROTATE, COMFORT, STABLE, PUNCH]},
    "offroad": {"name": "Off-road", "detail": "Keep traction over rough ground.", "dials": [GRIP, COMFORT, SUPPORT, ROTATE, PUNCH]},
    "speed": {"name": "Top speed", "detail": "Stretch the gears and settle the car.", "dials": [REACH, STABLE, GRIP, RESPONSE, SUPPORT]},
}


def public_modes():
    return deepcopy(MODES)


def validate_dials(mode, raw):
    if mode not in MODES:
        raise ValueError("Choose a supported driving mode.")
    if not isinstance(raw, dict):
        raise ValueError("Slider values must be an object.")
    allowed = {d["id"] for d in MODES[mode]["dials"]}
    if set(raw) - allowed:
        raise ValueError("This mode has different sliders. Reload the controls.")
    result = {}
    for key in allowed:
        value = number(raw.get(key, 50), key, 0, 100)
        if value != int(value):
            raise ValueError("Slider values must be whole numbers.")
        result[key] = int(value)
    return result


def recorded_fields(recording):
    return {f["id"]: f for p in recording["pages"] for f in p["fields"]
            if not f.get('locked') and f["value"] is not None and isinstance(f["value"], (int, float))
            and math.isfinite(f["value"]) and f.get("appearance") in ("selected", "available")}


def coefficients(ident, driven):
    """Relative effects multiply a recorded setting; absolute effects add units."""
    relative, absolute = {}, {}
    if ident.startswith("tires."):
        absolute["grip"] = -1.5  # psi, converted below for metric screens
        if ident.split(".")[1] in driven: absolute["burnout"] = 4
    if ident == "gearing.final": relative.update(acceleration=.08, reach=-.12)
    if ident == "gearing.gear1": relative["burnout"] = .10
    if ident.startswith("arb."):
        sign = -1 if ident.endswith("front") else 1
        relative.update(rotation=sign * .15, stability=-sign * .10, transition=sign * .12, response=.08)
    if ident.endswith("_spring"):
        relative.update(comfort=-.12, support=.12)
    if ident.startswith("damping."):
        relative.update(comfort=-.14, response=.12, transition=.08)
        if ident.endswith("_bump"): relative["support"] = .15
    if ident == "alignment.front_camber": absolute.update(grip=-.2, angle=-.5)
    if ident == "alignment.rear_camber": absolute.update(grip=-.15, stability=-.2)
    if ident == "alignment.caster": absolute["angle"] = .4
    if ident.startswith("aero."): relative["grip"] = .12
    if ident.startswith("differential."):
        if ident.endswith("_acceleration"):
            absolute.update(burnout=12, hold=15)
            absolute["rotation"] = -5 if ".front_" in ident else 5
        if ident.endswith("_deceleration"): absolute.update(stability=8, hold=15)
        if ident.endswith(".center"): absolute.update(rotation=8, stability=-8, angle=10)
    return relative, absolute


def driven_axles(fields, drivetrain):
    if drivetrain in ("AWD", "RWD", "FWD"):
        return {"AWD": {"front", "rear"}, "RWD": {"rear"}, "FWD": {"front"}}[drivetrain]
    # Differential rows are evidence of adjustable driven axles, not an upgrade name.
    return {axle for axle in ("front", "rear") if f"differential.{axle}_acceleration" in fields}


def capabilities(recording):
    fields = recorded_fields(recording)
    groups = []
    for page in recording["pages"]:
        count = sum(f["id"] in fields for f in page["fields"])
        groups.append({"id": page["page"], "name": page["title"], "available": count, "total": len(page["fields"])})
    return groups


def limit_target(field, value):
    ident, unit, original = field["id"], field["unit"], field["value"]
    # Common display ranges are guardrails, not claims about this car's endpoints.
    limits = None
    if ident.startswith("tires."):
        factor = .0689475729 if unit == "bar" else 1
        limits = (15 * factor, 55 * factor)
    elif ident.startswith("arb."): limits = (1, 65)
    elif ident.startswith("damping."): limits = (1, 20)
    elif ident.startswith("differential."): limits = (0, 100)
    elif "camber" in ident: limits = (-5, 5)
    elif ident == "alignment.caster": limits = (1, 7)
    elif ident.startswith("gearing."): limits = (.1, 10)
    elif ident.endswith("_spring") or ident.startswith("aero."): limits = (0, max(original * 1.5, original + 1))
    if limits:
        value = clamp(value, min(original, limits[0]), max(original, limits[1]))
    # Whole-pound changes preserve the observed fractional offset of springs.
    # The macro still checks actual slider movement and rejects unreachable targets.
    if ident.endswith("_spring") and unit == "lb/in":
        value = original + round(value - original)
    return round(value, field["decimals"])


def build_recorded_tune(recording, mode="road", raw_dials=None, drivetrain=None, drift_problem="sliders", summary=None, current_values=None):
    if not recording or not recording.get("complete"):
        raise ValueError("Record the car's tuning settings first.")
    inventory = recording.get("installed_build")
    if inventory and inventory.get("complete") and inventory.get("car_name") == recording.get("car_name") and inventory.get("pi") == recording.get("pi"):
        drivetrain = drivetrain or inventory.get("stats", {}).get("drivetrain")
    else:
        inventory = None
    dials = validate_dials(mode, {} if raw_dials is None else raw_dials)
    validate_problem(mode, drift_problem)
    fields = recorded_fields(recording)
    if not fields: raise ValueError("This recording has no readable adjustable settings.")
    driven = driven_axles(fields, drivetrain)
    # Center means the recorded baseline in every mode. Source guidance is
    # shown separately; choosing a mode must not silently apply a preset.
    strengths = {key: (value - 50) / 50 for key, value in dials.items()}
    targets, slider_status, changes = {}, {}, []
    diagnosis, reasons = None, {}
    if mode == "drift":
        proposals, slider_status, diagnosis = drift_plan(fields, dials, driven, drift_problem, summary)
        current_values = current_values or {ident: f["value"] for ident, f in fields.items()}
        targets = {ident: {"value": current_values.get(ident, f["value"]) if drift_problem != "sliders" or "rear" not in driven else f["value"],
                           "unit": f["unit"]} for ident, f in fields.items()}
        for ident, proposal in proposals.items():
            field = fields[ident]
            current_value = current_values.get(ident, field["value"])
            # An explicit new symptom choice is a new bounded experiment on
            # the last verified tune. Rebuilding the same preview is idempotent.
            reference = {**field, 'value': current_value} if drift_problem != 'sliders' else field
            delta = proposal['delta'] * (reference['value'] if proposal['relative'] else 1)
            value = limit_target(reference, reference['value'] + delta)
            if ident.startswith("gearing.gear"):
                gears = sorted((key for key in fields if key.startswith("gearing.gear")), key=lambda k: int(k.split("gear")[-1]))
                index = gears.index(ident)
                spacing = 10 ** -field["decimals"]
                lower = targets[gears[index + 1]]["value"] + spacing if index + 1 < len(gears) else .1
                upper = targets[gears[index - 1]]["value"] - spacing if index else 10
                # Do not fix a questionable recorded gear curve by changing extra rows.
                if lower > upper or not lower <= targets[ident]["value"] <= upper:
                    continue
                value = round(clamp(value, lower, upper), field["decimals"])
            if value == targets[ident]["value"]:
                continue
            if len(reasons) >= 4:
                diagnosis["deferred"].append(field["label"] + " / " + ident.split('.')[0])
                continue
            targets[ident]["value"] = value
            reasons[ident] = " ".join(dict.fromkeys(proposal["reasons"]))
    elif drift_problem != 'sliders':
        proposals, slider_status, diagnosis = improvement_plan(mode, fields, dials, driven, drift_problem)
        for ident, field in fields.items():
            reference = {**field, 'value': (current_values or {}).get(ident, field['value'])}
            targets[ident] = {'value': reference['value'], 'unit': field['unit']}
            proposal = proposals.get(ident)
            if not proposal or len(reasons) >= 4:
                continue
            value = limit_target(reference, reference['value'] + proposal['delta'] * (reference['value'] if proposal['relative'] else 1))
            if 'maximum' in proposal:
                value = min(value, max(reference['value'], proposal['maximum']))
            if value != reference['value']:
                targets[ident]['value'] = value
                reasons[ident] = ' '.join(proposal['reasons'])
    else:
        for key in dials:
            affected = [ident for ident in fields if any(key in c for c in coefficients(ident, driven))]
            slider_status[key] = {"available": bool(affected), "settings": len(affected)}
        for ident, field in fields.items():
            relative, absolute = coefficients(ident, driven)
            scale = 1 + sum(strengths.get(key, 0) * amount for key, amount in relative.items())
            offset = sum(strengths.get(key, 0) * amount for key, amount in absolute.items())
            if ident.startswith("tires.") and field["unit"] == "bar": offset *= .0689475729
            value = limit_target(field, field["value"] * scale + offset) if scale != 1 or offset != 0 else field["value"]
            targets[ident] = {"value": value, "unit": field["unit"]}
    # Limit changed gears against their neighbors; never repair an uncertain
    # recorded curve by silently moving otherwise untouched rows.
    gear_ids = sorted((ident for ident in targets if ident.startswith("gearing.gear")), key=lambda k: int(k.split("gear")[-1]))
    if mode != "drift" and drift_problem == 'sliders':
        for index, ident in enumerate(gear_ids):
            original = fields[ident]['value']
            if targets[ident]['value'] == original:
                continue
            lower = fields[gear_ids[index + 1]]['value'] if index + 1 < len(gear_ids) else .1
            upper = fields[gear_ids[index - 1]]['value'] if index else 10
            targets[ident]['value'] = round(clamp(targets[ident]['value'], lower, upper), fields[ident]['decimals']) if lower <= original <= upper else original
    sections = []
    for page in recording["pages"]:
        rows = []
        for field in page["fields"]:
            if field["id"] not in targets: continue
            target = targets[field["id"]]
            before = (current_values or {}).get(field["id"], field["value"])
            if target["value"] != before:
                changes.append({"id": field["id"], "label": field["label"], "page": page["title"],
                                "before": before, "value": target["value"], "unit": target["unit"], "decimals": field["decimals"],
                                "reason": reasons.get(field["id"], "Return this value to the recorded baseline." if mode == "drift" else "")})
            rows.append({"label": field["label"], "value": f"{target['value']:.{field['decimals']}f} {target['unit']}"})
        if rows: sections.append({"title": page["title"], "rows": rows, "reason": "Based on the original recorded settings and this mode's feel sliders."})
    settings = [{"id": f["id"], "label": f["label"], "page": p["title"], "recorded": f["value"],
                 "value": targets[f["id"]]["value"], "unit": f["unit"], "decimals": f["decimals"], "reason": reasons.get(f["id"], "")}
                for p in recording["pages"] for f in p["fields"] if f["id"] in targets]
    if diagnosis is not None:
        diagnosis["changed"] = deepcopy(changes)
        changed_ids = {f["id"] for f in changes}
        diagnosis["unchanged"] = [p["title"] for p in recording["pages"] if not any(f["id"] in changed_ids for f in p["fields"])]
    for key, status in slider_status.items():
        if mode == 'drift':
            steps = MANUAL.get(key, []) if drift_problem == 'sliders' else [s for s in POLICIES[drift_problem] if s['dial'] == key]
            status['controls'] = sorted({s['id'] for s in steps if usable_step(s, fields, driven)})
        elif drift_problem == 'sliders':
            status['controls'] = [ident for ident in fields if any(key in c for c in coefficients(ident, driven))]
    observed_fields = {key: {**field, 'value': (current_values or {}).get(key, field['value'])} for key, field in fields.items()}
    return {"source": "recording", "recording_id": recording["id"], "installed_build": inventory, "settings": settings, "profile": {"name": recording["car_name"], "build_name": "Recorded build", "drivetrain": drivetrain or "Unconfirmed"},
            "style": mode, "style_name": MODES[mode]["name"], "label": MODES[mode]["name"] + " test pass" if diagnosis else "Recorded setup adjustment", "dials": dials,
            "diagnosis": diagnosis,
            "rules_version": (3 if mode == 'drift' else 4) if drift_problem != 'sliders' else 2, "guidance": matched_guidance(mode, observed_fields, drivetrain, inventory, summary),
            "sections": sections, "numeric_targets": targets, "changes": changes, "slider_status": slider_status,
            "capabilities": capabilities(recording), "locked": ["Locked or unreadable fields keep their current settings."],
            "warnings": [], "assumptions": ["Relative tuning suggestions from your recording. Compare the handling on a repeatable route.",
            "Verified upgrade names and stats are attached to this recording; unread categories remain unknown." if inventory else "Tune-only recording: recommendations use the adjustable controls read from this car. A parts inventory is optional.",
            "Actual slider limits and increments are checked while applying. Unsupported targets stop with a message."]}
