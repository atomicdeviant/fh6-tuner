"""Transparent starting-tune heuristics, not a solved FH6 vehicle model.

Spring estimates use a ride-frequency model with assumed motion ratio 1 and
90% sprung mass. Gearing uses effective tire diameter and a requested speed;
it does not promise the engine has enough power to reach that speed.
"""
from __future__ import annotations

import math

STYLES = {
    "road": {"name": "Road grip", "detail": "Responsive asphalt grip with progressive breakaway.", "frequency": 2.35, "pressure": 28.0, "camber": -1.8, "caster": 6.0, "ride": 20, "aero": 70, "speed": 180, "diff": 45},
    "drift": {"name": "Drift", "detail": "Sustained slides and predictable throttle control.", "frequency": 2.15, "pressure": 30.0, "camber": -3.5, "caster": 7.0, "ride": 35, "aero": 15, "speed": 150, "diff": 95},
    "drag": {"name": "Drag", "detail": "Straight-line launches with a low-drag setup.", "frequency": 1.65, "pressure": 24.0, "camber": -0.2, "caster": 5.0, "ride": 25, "aero": 0, "speed": 200, "diff": 90},
    "rally": {"name": "Rally", "detail": "Compliance and traction across mixed loose surfaces.", "frequency": 1.75, "pressure": 25.0, "camber": -1.0, "caster": 5.5, "ride": 65, "aero": 50, "speed": 145, "diff": 60},
    "offroad": {"name": "Off-road", "detail": "Extra travel and forgiving behavior over rough terrain.", "frequency": 1.5, "pressure": 23.0, "camber": -0.7, "caster": 5.0, "ride": 85, "aero": 40, "speed": 130, "diff": 65},
    "speed": {"name": "Top speed", "detail": "Long gearing and low drag for high-speed runs.", "frequency": 2.2, "pressure": 30.0, "camber": -0.8, "caster": 6.5, "ride": 15, "aero": 0, "speed": 240, "diff": 65},
}

DEFAULT_PROFILE = {
    "name": "", "build_name": "My build", "weight_kg": 1400, "front_percent": 53,
    "drivetrain": "RWD", "compound": "sport", "front_width": 245, "rear_width": 265,
    "tire_diameter": .67, "redline": 7500, "gears": 6, "transmission": "stock", "top_gear_ratio": None,
    "suspension": "stock", "front_arb": False, "rear_arb": False, "differential": False,
    "brakes": False, "front_aero": False, "rear_aero": False,
    "front_spring_min": None, "front_spring_max": None,
    "rear_spring_min": None, "rear_spring_max": None,
    "front_aero_min": None, "front_aero_max": None,
    "rear_aero_min": None, "rear_aero_max": None,
}


def number(value, label, low, high):
    if isinstance(value, bool):
        raise ValueError(f"{label} must be a number.")
    try:
        n = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a number.") from None
    if not math.isfinite(n) or not low <= n <= high:
        raise ValueError(f"{label} must be between {low} and {high}.")
    return n


def validate_profile(raw):
    if not isinstance(raw, dict):
        raise ValueError("A build profile is required.")
    p = dict(DEFAULT_PROFILE)
    p.update({key: value for key, value in raw.items() if key in p})
    for key in ("name", "build_name"):
        if not isinstance(p[key], str) or not 1 <= len(p[key].strip()) <= 100:
            raise ValueError(f"{'Car name' if key == 'name' else 'Build name'} needs 1 to 100 characters.")
        p[key] = p[key].strip()
    for key, low, high in (("weight_kg", 350, 7000), ("front_percent", 20, 80),
                          ("front_width", 100, 500), ("rear_width", 100, 600),
                          ("tire_diameter", .4, 1.5), ("redline", 2000, 25000), ("gears", 1, 10)):
        p[key] = number(p[key], key.replace("_", " "), low, high)
    if p["gears"] != int(p["gears"]):
        raise ValueError("Gear count must be a whole number.")
    p["gears"] = int(p["gears"])
    p["top_gear_ratio"] = None if p["top_gear_ratio"] in (None, "") else number(p["top_gear_ratio"], "Current top gear ratio", .25, 6)
    for key, options in (("drivetrain", ("FWD", "RWD", "AWD")),
                         ("compound", ("stock", "street", "sport", "semi-slick", "slick", "rally", "offroad", "drag", "snow")),
                         ("transmission", ("stock", "sport", "race")),
                         ("suspension", ("stock", "sport", "race", "rally", "drift"))):
        if p[key] not in options:
            raise ValueError(f"Choose a supported {key}.")
    for key in ("front_arb", "rear_arb", "differential", "brakes", "front_aero", "rear_aero"):
        if type(p[key]) is not bool:
            raise ValueError(f"{key} must be checked or unchecked.")
    for axle in ("front", "rear"):
        for category, ceiling in (("spring", 5000), ("aero", 5000)):
            lo, hi = f"{axle}_{category}_min", f"{axle}_{category}_max"
            for key in (lo, hi):
                p[key] = None if p[key] in (None, "") else number(p[key], key.replace("_", " "), 0, ceiling)
            if (p[lo] is None) != (p[hi] is None):
                raise ValueError(f"Enter both {axle} {category} limits, or leave both blank.")
            if p[lo] is not None and p[lo] >= p[hi]:
                raise ValueError(f"{axle.title()} {category} minimum must be below maximum.")
    return p


def clamp(value, low, high):
    return max(low, min(high, value))


def driving_feedback(summary, style):
    notes = []
    if summary.get("samples", 0) < 200:
        return [{"title": "Collect a clean test run", "body": "Drive above 18 mph for at least 20 sampled seconds, including steady corners and full-throttle sections. Evidence is limited to the last two minutes."}]
    if summary.get("acceleration_samples", 0) >= 50 and summary.get("wheelspin_fraction", 0) > .2:
        body = "Driven tires showed substantial slip in straight acceleration. Try a longer first gear and gentler throttle, then compare the same launch."
        if style == "drift":
            body = "Driven tires showed substantial slip in straight acceleration. This can be intentional for drift; compare control and consistency before changing the tune."
        notes.append({"title": "Wheelspin observed", "body": body})
    if summary.get("bottoming_fraction", 0) > .03:
        notes.append({"title": "Suspension near full compression", "body": "Travel exceeded 97% in several samples. Check bumps or jumps; test raising ride height by 5% of the slider range before stiffening springs."})
    temps = summary.get("average_temperatures", [])
    if temps and max(temps) > 230:
        notes.append({"title": "High tire temperatures observed", "body": "At least one tire averaged over 230 °F. Check sustained sliding and compound choice. Bulk tire temperature alone cannot determine pressure or camber corrections."})
    if not notes:
        notes.append({"title": "No strong issue in this sample", "body": "This does not establish an optimum. Compare repeated runs on the same route, with the same assists and conditions, and change one setting at a time."})
    return notes


def build_tune(raw_profile, style="road", balance=0, target_speed=None, summary=None):
    p = validate_profile(raw_profile)
    if style not in STYLES:
        raise ValueError("Choose a supported driving style.")
    s = STYLES[style]
    balance = number(balance, "Handling balance", -25, 25) / 100
    target = number(s["speed"] if target_speed in (None, "") else target_speed, "Target top speed (mph)", 60, 350)
    front = p["front_percent"] / 100
    sections, locked, warnings = [], [], []
    assumptions = [
        "Heuristic starting tune. Verify each value against the car's in-game adjustment range and test it.",
        "Installed parts, weight, weight distribution and tire dimensions come from your confirmed build profile.",
        "Telemetry cannot read your current tune or apply these settings. Enter them in FH6's tuning menu.",
    ]

    def section(title, rows, reason):
        sections.append({"title": title, "rows": [{"label": a, "value": b} for a, b in rows], "reason": reason})

    compound_adjust = {"stock": 1.5, "street": 1, "sport": .5, "semi-slick": 0, "slick": -.5, "rally": -.5, "offroad": -1, "drag": -2, "snow": -.5}[p["compound"]]
    pf = s["pressure"] + compound_adjust + (front - .5) * 8 + (245 - p["front_width"]) / 100
    pr = s["pressure"] + compound_adjust - (front - .5) * 8 + (245 - p["rear_width"]) / 100
    if style == "drift":
        pr += 3
    if style == "drag":
        if p["drivetrain"] in ("RWD", "AWD"):
            pr -= 4
        if p["drivetrain"] in ("FWD", "AWD"):
            pf -= 4
    section("Tire pressure", [("Front", f"{clamp(pf, 15, 40):.1f} psi"), ("Rear", f"{clamp(pr, 15, 40):.1f} psi")],
            "Cold starting pressures based on style, compound, axle load and tire width. Validate after the tires warm up.")

    if p["transmission"] != "stock":
        # Total reduction required at the requested speed, using rpm at redline.
        reduction = p["redline"] * math.pi * p["tire_diameter"] / (target * .44704 * 60)
        final = clamp(reduction / .85, 2.2, 6.0)
        if p["transmission"] == "sport":
            if p["top_gear_ratio"] is not None:
                final = clamp(reduction / p["top_gear_ratio"], 2.2, 6)
                if not 2.2 <= reduction / p["top_gear_ratio"] <= 6:
                    warnings.append("Calculated final drive falls outside the assumed 2.20 to 6.00 range. Check the game's limits and revise target speed.")
                section("Gearing", [("Final drive", f"{final:.2f}")],
                        f"Aimed at {target:.0f} mph at redline using your existing top gear ratio of {p['top_gear_ratio']:.2f}. Verify against the in-game speed graph.")
            else:
                section("Gearing", [("Final drive", "Adjust using the in-game speed graph")],
                        f"Individual ratios remain fixed. Enter your current top gear ratio in Gearing inputs for a numeric final drive, or move the slider until the last gear approaches {target:.0f} mph at redline.")
        else:
            top = reduction / final
            if not .48 <= top <= 6:
                warnings.append("Requested top speed and tire diameter produce impractical gearing. Recheck the inputs or change target speed.")
            top = clamp(top, .48, 6)
            count = p["gears"]
            first = clamp(3.1 if style in ("road", "rally", "offroad") else 2.6 if style in ("drag", "speed") else 3.3, top, 6)
            if first <= top and count > 1:
                warnings.append("Top gear is as short as first gear. Increase the requested speed or verify tire diameter and redline.")
            ratios = [top] if count == 1 else [first * (top / first) ** (i / (count - 1)) for i in range(count)]
            rows = [("Final drive", f"{final:.2f}")] + [(f"Gear {i + 1}", f"{ratio:.2f}") for i, ratio in enumerate(ratios)]
            section("Gearing", rows, f"Geometric spacing aimed at {target:.0f} mph at {p['redline']:.0f} rpm, using {p['tire_diameter']:.3f} m tire diameter. Actual top speed depends on power, drag and slip.")
        assumptions.append("Effective tire diameter is estimated unless measured; use the in-game gearing graph to refine it. Shift spacing is not fitted to an engine power curve.")
    else:
        locked.append("Gearing: enable adjustable final drive or a fully adjustable transmission in the build editor.")

    if p["suspension"] in ("race", "rally", "drift"):
        rear_camber = -.5 if style == "drift" else s["camber"] * .65
        section("Alignment", [("Front camber", f"{s['camber']:.1f}°"), ("Rear camber", f"{rear_camber:.1f}°"), ("Front toe", "0.0°"), ("Rear toe", "0.0°"), ("Caster", f"{s['caster']:.1f}°")], "Neutral toe limits drag and instability. Camber is a starting estimate; the UDP feed has no inner/middle/outer tire temperatures.")
        rows = []
        for axle, fraction, adjustment in (("front", front, 1 - balance * .5), ("rear", 1 - front, 1 + balance * .5)):
            corner_mass = p["weight_kg"] * .9 * fraction / 2
            spring = corner_mass * (2 * math.pi * s["frequency"]) ** 2 / 175.1268 * adjustment
            low, high = p[f"{axle}_spring_min"], p[f"{axle}_spring_max"]
            if low is not None:
                if spring < low or spring > high:
                    warnings.append(f"{axle.title()} spring estimate was clamped to your entered in-game limits.")
                spring = clamp(spring, low, high)
            rows.append((f"{axle.title()} spring", f"{spring:.1f} lb/in"))
        rows.extend([("Front ride height", f"{s['ride']}% of slider"), ("Rear ride height", f"{s['ride']}% of slider")])
        section("Springs & ride height", rows, "Spring rate estimates use car mass and axle load, assuming 90% sprung mass and a 1:1 motion ratio. Ride height percentages run from the slider minimum to maximum.")
        assumptions.append("Spring estimates depend on unreported suspension geometry. Enter the actual min/max limits to clamp them. 1 lb/in = 0.17513 N/mm = 0.017858 kgf/mm.")
        base = {"road": 9.5, "drift": 8.5, "drag": 6.5, "rally": 7, "offroad": 6, "speed": 9}[style]
        front_rebound = clamp(base * (front / .5) * (1 - balance * .4), 3, 15)
        rear_rebound = clamp(base * ((1 - front) / .5) * (1 + balance * .4), 3, 15)
        section("Damping", [("Front rebound", f"{front_rebound:.1f}"), ("Rear rebound", f"{rear_rebound:.1f}"), ("Front bump", f"{front_rebound * .58:.1f}"), ("Rear bump", f"{rear_rebound * .58:.1f}")], "Relative damper settings follow axle load; bump starts at 58% of rebound. Test on representative bumps and curbs.")
    else:
        locked.append("Alignment, springs and damping: enable adjustable race, rally or drift suspension if the car supports it.")

    arbs = []
    base_arb = {"road": 27, "drift": 24, "drag": 12, "rally": 17, "offroad": 12, "speed": 24}[style]
    if p["front_arb"]:
        arbs.append(("Front", f"{clamp(base_arb * front / .5 * (1 - balance), 1, 65):.1f}"))
    if p["rear_arb"]:
        arbs.append(("Rear", f"{clamp(base_arb * (1 - front) / .5 * (1 + balance), 1, 65):.1f}"))
    if arbs:
        section("Anti-roll bars", arbs, "More rotation softens the front relative to the rear; more stability reverses that adjustment. These are initial relative stiffness values.")
    if not p["front_arb"] or not p["rear_arb"]:
        locked.append("Anti-roll bars: only the axles marked adjustable are included.")

    if p["differential"]:
        rows = []
        if p["drivetrain"] in ("FWD", "AWD"):
            rows += [("Front acceleration", f"{clamp(s['diff'] * .65, 15, 80):.0f}%"), ("Front deceleration", "10%")]
        if p["drivetrain"] in ("RWD", "AWD"):
            rows += [("Rear acceleration", f"{s['diff']:.0f}%"), ("Rear deceleration", "65%" if style == "drift" else "15%")]
        if p["drivetrain"] == "AWD":
            rows.append(("Center balance to rear", "80%" if style == "drift" else "65%" if style in ("road", "speed") else "60%"))
        section("Differential", rows, "Only driven axles are shown. Acceleration lock trades independent wheel motion against traction and predictable slides.")
    else:
        locked.append("Differential: mark an adjustable differential in your installed build.")
    if p["brakes"]:
        section("Brakes", [("Balance slider", "50%"), ("Pressure", "100%")], "Start at neutral balance and stock pressure. Increase pressure only if you can modulate without lockup; ABS and input device affect the result.")
    else:
        locked.append("Brakes: only shown when adjustable brakes are fitted.")
    aero = []
    for axle in ("front", "rear"):
        if p[f"{axle}_aero"]:
            pct = s["aero"]
            low, high = p[f"{axle}_aero_min"], p[f"{axle}_aero_max"]
            value = f"{low + (high - low) * pct / 100:.0f} lb" if low is not None else f"{pct}% of slider"
            aero.append((axle.title(), value))
    if aero:
        section("Aero", aero, "Percentage of the available downforce slider range, from minimum to maximum. Numeric force is shown only when you supply the car's limits.")
    else:
        locked.append("Aero: only shown for fitted adjustable front or rear aero.")
    if style == "drift" and p["drivetrain"] == "FWD":
        warnings.append("FWD cannot sustain conventional power-oversteer drift like RWD. This tune cannot change that drivetrain limitation.")
    if style in ("rally", "offroad") and p["compound"] not in ("rally", "offroad", "snow"):
        warnings.append("Your tire compound may limit loose-surface traction; suspension tuning cannot replace suitable tires.")
    return {"profile": p, "style": style, "style_name": s["name"], "description": s["detail"],
            "target_speed": target, "balance": round(balance * 100), "sections": sections,
            "locked": locked, "warnings": warnings, "assumptions": assumptions,
            "feedback": driving_feedback(summary or {}, style), "label": "Starting tune"}


def manual_sheet(profile, style="road", balance=0, target_speed=None):
    tune = build_tune(profile, style, balance, target_speed)
    page_names = {"Tire pressure": "Tires", "Springs & ride height": "Springs",
                  "Anti-roll bars": "Anti-roll Bars"}
    order = ("Tires", "Gearing", "Alignment", "Anti-roll Bars", "Springs",
             "Damping", "Aero", "Brakes", "Differential")
    for section in tune["sections"]:
        section["title"] = page_names.get(section["title"], section["title"])
    tune["sections"].sort(key=lambda section: order.index(section["title"]))
    tune["label"] = "Manual starting tune"
    tune["can_apply"] = False
    tune["recommended_units"] = ("FH6 English units: psi, lb/in, in, and lb. "
                                  "Match the displayed degrees, ratios and percentages.")
    tune["assumptions"].insert(0, "Based on your confirmed build entries. Compare each suggested value with FH6 and use the nearest available step.")
    tune["locked"] = [
        entry.split(":")[0] + ": locked or unconfirmed in this build."
        for entry in tune["locked"]
    ]
    for front, rear, label in (("front_arb", "rear_arb", "Anti-roll Bars"),
                               ("front_aero", "rear_aero", "Aero")):
        if tune["profile"][front] != tune["profile"][rear]:
            axle = "Rear" if tune["profile"][front] else "Front"
            tune["locked"].append(f"{label} / {axle}: locked or unconfirmed in this build.")
    return tune


def tune_text(tune):
    lines = [f"FH6 / {tune['profile']['name']} / {tune['profile']['build_name']}",
             f"{tune['style_name']} | {tune['label']}", "Enter these settings in the game's tuning menu.", ""]
    if tune.get("recommended_units"):
        lines.extend([tune["recommended_units"], ""])
    if tune.get("diagnosis"):
        diagnosis = tune["diagnosis"]
        lines.append("DRIFT DIAGNOSIS" if tune["style"] == "drift" else f"{tune['style_name'].upper()} IMPROVEMENT")
        lines.extend(value for value in (diagnosis.get("observation") or diagnosis.get("title"),
                     diagnosis.get("approach"), diagnosis.get("note")) if value)
        lines.extend(f"{f['page']} / {f['label']}: {f['before']} -> {f['value']} {f['unit']}. {f['reason']}" for f in diagnosis["changed"])
        lines.append("Keep unchanged: " + ", ".join(diagnosis["unchanged"]))
        if diagnosis.get("next_test"):
            lines.append(diagnosis["next_test"])
        lines.append("")
    for section in tune["sections"]:
        lines.append(section["title"].upper())
        lines += [f"  {row['label']}: {row['value']}" for row in section["rows"]]
        lines.extend([section["reason"], ""])
    lock_heading = "LOCKED OR UNCONFIRMED" if tune.get("recommended_units") else "LOCKED SETTINGS"
    lines.extend(["WARNINGS & ASSUMPTIONS", *tune["warnings"], *tune["assumptions"], "", lock_heading, *tune["locked"]])
    return "\n".join(lines)
