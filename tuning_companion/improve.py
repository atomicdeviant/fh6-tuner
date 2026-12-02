"""Deterministic observations, not a handling diagnosis or generated template.

Thresholds below are conservative product heuristics, not FH6 optimal values.
Only the user's tested drift limiter policy can become a staged experiment.
See docs/drive-improve.md for evidence scope, sources, and limitations.
"""


def assess_drive(samples, mode):
    valid = []
    for at, f in samples:
        # Avoid idle/reverse, deliberate handbrake, clutch kicks and all-wheels
        # fully extended. Compression is a filter, not proof of tire contact.
        if (f.active and f.speed >= 8 and 1 <= f.gear <= 10 and f.handbrake < .1
                and f.clutch < .1 and any(s > .01 for s in f.suspension)):
            valid.append((at, f))
    result = {"status": "need_data", "samples": len(valid), "problem": None,
              "title": "Drive this tune, then check again.",
              "detail": "Need at least 10 seconds of driving above 18 mph since the last verified scan or launch.",
              "observations": []}
    if len(valid) < 100:
        return result
    result.update(status="observed", title="No clear next test in this sample.",
                  detail="Choose what feels wrong, or adjust a slider and compare the same route.")
    stable = []
    previous, since = None, None
    for at, f in valid:
        if previous is None or at - previous[0] > .25 or f.gear != previous[1].gear:
            since = at
        if at - since >= 1 and f.throttle > .75 and f.brake < .1:
            stable.append((at, f))
        previous = (at, f)
    low = [(at, f) for at, f in stable if f.gear in (1, 2) and f.redline > 0]
    near = [(at, f) for at, f in low if f.rpm >= .97 * f.redline]
    longest, run, previous = 0, 0, None
    near_times = {at for at, _ in near}
    for at, f in samples:
        if at not in near_times:
            run, previous = 0, None
            continue
        run = run + at - previous[0] if previous and at - previous[0] <= .25 and f.gear == previous[1].gear else 0
        longest = max(longest, run)
        previous = (at, f)
    if mode == "drift" and len(low) >= 50 and len(near) / len(low) >= .25 and longest >= 1:
        result.update(title="Reaching the limiter earlier than you want?", problem="limiter",
                      detail="If this matches what you feel, try a small gearing test on your current tune.")
        result["observations"].append({"kind": "high_rpm", "text":
            f"{len(near) / len(low):.0%} of {len(low)} powered 1st/2nd samples were near reported max RPM."})
    straight = [(at, f) for at, f in stable if abs(f.steer) < .15]
    driven = {"FWD": (0, 1), "RWD": (2, 3), "AWD": (0, 1, 2, 3)}
    spin = sum(any(abs(f.slip[i]) > 1 for i in driven[f.drivetrain]) for _, f in straight)
    if len(straight) >= 50 and spin / len(straight) >= .2:
        result["observations"].append({"kind": "wheelspin", "text":
            f"Driven-wheel slip exceeded 1 in {spin / len(straight):.0%} of straight, powered samples. "
            + ("Wheelspin can be intentional in drift." if mode == "drift" else "Compare a gentler throttle run before changing the tune.")})
    compressed = sum(any(s >= .97 for s in f.suspension) for _, f in valid)
    if compressed / len(valid) >= .1:
        result["observations"].append({"kind": "travel", "text":
            f"Suspension reached 97% travel in {compressed / len(valid):.0%} of samples. Check the bumps and ride height before stiffening springs."})
    if not result["problem"] and result["observations"]:
        result.update(title="A couple of things to compare." if len(result["observations"]) > 1 else "Something to compare.",
                      detail="These observations do not identify a faulty setting. No automatic change is suggested.")
    return result
