"""Small drift experiments from the user's tested-tune guidance.

The example cars are not presets. Proposals only address an explicit complaint
or a moved feel slider, using controls that the recording actually exposes.
"""
from collections import OrderedDict


PROBLEMS = {
    "sliders": ("Use feel sliders", "No handling problem selected.", "Move one slider or choose the behavior to improve.", "Does it fail to initiate, hold, or recover?"),
    "too_planted": ("Won't break loose", "You reported difficult initiation.", "Test low gearing and rear breakaway first.", "Does the rear now break loose without immediately spinning?"),
    "wont_hold": ("Slide dies out", "You reported good initiation but poor slide hold.", "Test 2nd/3rd and rear acceleration lock; preserve 1st and coast behavior.", "Does 2nd hold the slide without bogging after the shift?"),
    "limiter": ("Redlines too early", "You reported reaching the limiter too quickly.", "Lengthen low gearing; preserve the differential, tires and chassis.", "Can you hold the main drift gear longer without bogging?"),
    "slow_pull": ("Bogs down while drifting", "You reported weak pull or falling revs during a slide.", "Test a shorter final drive. Engine power, individual gear spacing, differential and chassis stay unchanged.", "Can you hold revs through the slide without reaching the limiter too early?"),
    "burnout_speed": ("Burnout builds speed too fast", "You reported wheelspin building speed too quickly.", "Lengthen low gearing and calm rear breakaway.", "Is wheel speed easier to control while still initiating cleanly?"),
    "entry": ("Rear swings out on entry", "You reported too much rotation on corner entry.", "Reduce rear coast lock and soften rear response; preserve throttle lock.", "Is corner entry calmer while throttle initiation stays useful?"),
    "recovery": ("Hard to recover", "You reported good initiation but difficult recovery.", "Reduce rear coast lock and calm rear grip/chassis; preserve acceleration lock.", "Can you catch the rear after countersteering?"),
    "steering": ("Lazy steering while sideways", "You reported poor steering response during a slide.", "Test front bite and reduce AWD front pull; preserve rear breakaway.", "Does the front respond while the rear keeps sliding?"),
}


def public_problems():
    return [{"id": key, "name": value[0]} for key, value in PROBLEMS.items()]


def step(ident, amount, reason, dial, relative=False, direction=1):
    return dict(id=ident, amount=amount, reason=reason, dial=dial,
                relative=relative, direction=direction)


# Pressures are psi deltas; percentages are percentage-point deltas.
# Gearing steps are intentionally small even without knowing the engine type.
MANUAL = {
    "acceleration": [
        step("gearing.final", .04, "Adjust wheel-speed buildup with a small final-drive change.", "acceleration", True),
        step("gearing.gear1", .03, "Adjust low-speed punch without an extreme first gear.", "acceleration", True)],
    "hold": [
        step("gearing.gear2", .035, "Make the main drift gear easier to hold under throttle.", "hold", True),
        step("gearing.gear3", .03, "Keep faster linked slides in a usable gear.", "hold", True),
        step("differential.rear_acceleration", 6, "Adjust rear throttle lock separately from coast lock.", "hold"),
        step("differential.center", 3, "Adjust AWD rear bias to sustain a slide.", "hold")],
    "burnout": [
        step("tires.rear", 2, "Adjust rear breakaway without shortening the gearing.", "burnout"),
        step("differential.rear_acceleration", 6, "Adjust rear wheelspin under throttle; leave front lock alone.", "burnout"),
        step("differential.center", 3, "Adjust rear bias without maxing the AWD differential.", "burnout")],
    "angle": [
        step("alignment.front_camber", -.3, "Adjust front bite while sideways in a small camber step.", "angle"),
        step("alignment.caster", .2, "Adjust available caster; steering-lock hardware is unchanged.", "angle"),
        step("differential.center", 3, "Adjust AWD rear bias for rotation.", "angle")],
    "transition": [
        step("arb.rear", 2, "Adjust rear roll response for quicker or smoother transitions.", "transition"),
        step("damping.rear_rebound", .6, "Adjust rear rebound response without changing front damping.", "transition"),
        step("damping.rear_bump", .3, "Adjust rear bump response for breakaway and recovery.", "transition")],
}

POLICIES = {
    "too_planted": [
        step("gearing.final", .03, "Slightly shorten final drive to build wheel speed.", "acceleration", True),
        step("tires.rear", 1.5, "Make rear breakaway easier with a modest pressure increase.", "burnout"),
        step("differential.rear_acceleration", 5, "Add rear throttle lock without increasing front pull.", "hold"),
        step("differential.center", 3, "Shift AWD drive slightly rearward.", "angle"),
        step("gearing.gear1", .03, "Use a small first-gear change when other controls are unavailable.", "acceleration", True),
        step("arb.rear", 2, "Add a little rear rotation after gearing and diff options.", "transition")],
    "wont_hold": [
        *MANUAL["hold"],
        step("tires.rear", 1, "Add a little rear breakaway if gearing/diff options are limited.", "burnout")],
    "limiter": [
        step("gearing.final", -.04, "Lengthen final drive to reduce time spent at the limiter.", "acceleration", True, -1),
        step("gearing.gear1", -.04, "Lengthen first gear rather than adding more wheelspin.", "acceleration", True, -1),
        step("gearing.gear2", -.03, "Lengthen the main drift gear while preserving gear order.", "acceleration", True, -1)],
    "slow_pull": [
        step("gearing.final", .03, "Test a shorter final drive to help hold revs through a slide. Engine power is unchanged.", "acceleration", True)],
    "burnout_speed": [
        step("gearing.final", -.04, "Lengthen final drive to calm wheel-speed buildup.", "acceleration", True, -1),
        step("gearing.gear1", -.03, "Lengthen first gear in a small step.", "acceleration", True, -1),
        step("tires.rear", -1.5, "Restore some rear grip without changing front pressure.", "burnout", direction=-1),
        step("differential.rear_deceleration", -5, "Make lift-off and recovery less locked.", "transition", direction=-1),
        step("differential.center", -3, "Reduce extreme AWD rear bias if earlier controls are unavailable.", "angle", direction=-1)],
    "entry": [
        step("differential.rear_deceleration", -6, "Reduce coast/entry lock while keeping throttle lock.", "transition", direction=-1),
        step("arb.rear", -2, "Soften rear roll response on entry.", "transition", direction=-1),
        step("damping.rear_rebound", -.5, "Calm rear rebound response.", "transition", direction=-1),
        step("damping.rear_bump", -.3, "Soften rear bump response without changing initiation gearing.", "transition", direction=-1)],
    "recovery": [
        step("differential.rear_deceleration", -6, "Reduce coast lock so the rear is easier to catch.", "transition", direction=-1),
        step("tires.rear", -1.5, "Add a little rear grip for recovery.", "burnout", direction=-1),
        step("arb.rear", -2, "Soften the rear to reduce snap.", "transition", direction=-1),
        step("damping.rear_rebound", -.5, "Slow the rear's rebound response.", "transition", direction=-1),
        step("damping.rear_bump", -.3, "Soften rear bump if earlier controls are unavailable.", "transition", direction=-1)],
    "steering": [
        step("differential.front_acceleration", -4, "Reduce AWD front pull while leaving rear lock unchanged.", "angle"),
        step("alignment.front_camber", -.2, "Add a small amount of front camber for sideways bite.", "angle"),
        step("arb.front", -1.5, "Soften front roll stiffness slightly for front bite.", "angle"),
        step("aero.front", .03, "Add front aero gradually using its recorded value, not assumed endpoints.", "angle", True)],
}


def usable_step(item, fields, driven):
    ident = item["id"]
    if "rear" not in driven or ident not in fields:
        return False
    if ident == "differential.center" or ident.startswith("differential.front_"):
        if "front" not in driven:
            return False
    unit = fields[ident]["unit"]
    return (not ident.startswith("tires.") or unit in ("psi", "bar"))


def drift_plan(fields, dials, driven, problem="sliders", summary=None):
    if not isinstance(problem, str) or problem not in PROBLEMS:
        raise ValueError("Choose a supported drift problem.")
    title, observation, cause, next_test = PROBLEMS[problem]
    available = {key: {item["id"] for item in items if usable_step(item, fields, driven)}
                 for key, items in MANUAL.items()}
    if problem != "sliders":
        available = {key: {item["id"] for item in POLICIES[problem]
                          if item["dial"] == key and usable_step(item, fields, driven)} for key in dials}
    proposals = OrderedDict()
    if problem == "sliders":
        items = [item for key in sorted(MANUAL, key=lambda k: -abs(dials[k] - 50)) for item in MANUAL[key]]
    else:
        items = POLICIES[problem]
    for item in items:
        if not usable_step(item, fields, driven):
            continue
        strength = ((dials[item["dial"]] - 50) / 50 if problem == "sliders" else
                    1 + (dials[item["dial"]] - 50) / 100 * item["direction"])
        if not strength:
            continue
        ident = item["id"]
        proposal = proposals.setdefault(ident, dict(delta=0, relative=item["relative"], reasons=[], bound=0))
        proposal["delta"] += item["amount"] * strength
        proposal["bound"] = max(proposal["bound"], abs(item["amount"] * strength))
        proposal["reasons"].append(item["reason"])
    for ident, proposal in proposals.items():
        proposal["delta"] = max(-proposal["bound"], min(proposal["bound"], proposal["delta"]))
        if fields[ident]["unit"] == "bar":
            proposal["delta"] *= .0689475729
    gears = sorted(int(ident.removeprefix("gearing.gear")) for ident in fields if ident.startswith("gearing.gear"))
    control_shape = ("Final drive + 1st only" if gears == [1] and "gearing.final" in fields else
                     "Final drive only" if not gears and "gearing.final" in fields else
                     f"{len(gears)} readable gear ratios" if gears else "No readable gearing")
    evidence = []
    observed = (summary or {}).get("drift", {})
    if observed.get("low_gear_samples", 0) >= 10:
        evidence.append(f"{observed['low_gear_near_limit_fraction']:.0%} of recent powered 1st/2nd samples were above 97% of reported max RPM.")
    if observed.get("powered_samples", 0) >= 10:
        evidence.append(f"Rear slip exceeded 1 in {observed['rear_slip_fraction']:.0%} of recent powered samples.")
    if evidence:
        evidence.append("Samples cover up to 120 seconds, above 8 m/s, without handbrake. They do not prove a handling fault.")
    if "rear" not in driven:
        cause = "These tested policies require evidence of rear drive. Record an AWD/RWD build before using them."
    return proposals, {key: {"available": bool(ids), "settings": len(ids)} for key, ids in available.items()}, {
        "problem": problem, "title": title, "source": "forzatune-gearing" if problem == "slow_pull" else "feel sliders" if problem == "sliders" else "your selected symptom",
        "observation": observation, "approach": cause, "next_test": next_test, "evidence": evidence,
        "controls": control_shape, "changed": [], "deferred": [], "unchanged": [],
        "note": "Up to four values per pass. After Launch, choose the symptom again for another test on the verified tune. The recorded base map stays saved.",
        "limits": "Tire compound, engine type and aero endpoints are unconfirmed. Toe and brake balance stay unchanged until their display directions are verified.",
    }
