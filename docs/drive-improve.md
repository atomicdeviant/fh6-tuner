# Driving feel, Improve, and telemetry

APEX uses fixed rules and recorded controls. No model, model API, generated template, or external tuning calculator is called.

## What each control means

- **Sliders** request offsets from the recorded baseline. Fifty is neutral. Their current markers only show a previous verified slider mapping when the history can establish it.
- **Improve** has a mode-specific menu for all six drive modes. A pass starts with the current verified tune, preserves unrelated settings, and changes up to four supported values. Relevant sliders adjust its strength. After a successful launch, the menu resets to Choose an improvement, the prepared action is cleared, and no new preview is built until another choice or slider movement. Explicitly selecting the same symptom again requests another small pass from the newly verified values. Rebuilding a preview against the same current values is idempotent. Drift symptom rules remain version 3, new mode passes are version 4, and manual slider rules remain version 2.
- **Recorded settings** remains internal for baseline/current/next comparison and is hidden from the dashboard. My cars is now a separate view selected from the top-left navigation. Its saved tune views and restore actions remain available. APEX's history preserves the first base map when subsequent scans establish a new working baseline.
- **Setup sync** runs automatically on car/session changes and completed captures or launches. It loads saved context by exact car signature and PI without game input. Saved snapshots never establish fresh verification: the controls stay dimmed until an actual capture verifies the current car/session. A manual sync icon is available beside the small status line. The same verified car keeps its working baseline and staged changes. New-car lookup does not change saved history or write another recording file.
- **Drive check** runs automatically after verification and at most once every 15 seconds while eligible. It neither clears nor stages a tune. Findings are tucked into a disclosure in Setup; insufficient data adds no extra panel. A supported suggestion has a separate Stage gearing test button; this selects the existing drift limiter pass at standard strength. Launch remains a separate action. Late results from another car, tune or mode are discarded, and busy/paused operations are left alone.
- **Launch tune** appears in the sticky bottom bar when there are differences to apply. Setup handles recording. The launch gate still checks the car/session, complete fresh scan, prepared tune ID, and pending preview version. The game macro rechecks all nine tabs before any adjustment, then verifies the result.

## Evidence scope

The assessment uses only samples newer than the latest completed scan or verified launch, and no older than 120 seconds. It uses the existing receiver's maximum 10 Hz sampling, not browser demo data. Sample times are monotonic; the stored scan's wall timestamp is converted to a cutoff at read time. A system clock correction may make that cutoff conservative or inaccurate; a new scan restores alignment.

The API requires the same recording ID, car signature, session generation, PI, and exact current verification timestamp. It rejects a busy operation, incomplete/stale capture, missing live connection, or another car. A response is discarded by the UI if its car, recording, mode, or current tune has changed. Out-of-band in-game tuning edits are not reported by Data Out: record Tune again before assessing them.

## Fixed observation rules, version 1

These are conservative screening heuristics, not experimentally established optimal FH6 thresholds or confidence scores. They identify possible tests, not faulty settings.

At least 100 qualifying samples are required (at least ten seconds at the receiver's maximum sampling rate). Exclude menus, reverse/neutral, speed below 8 m/s, handbrake or clutch at/above 10%, and all-wheel suspension extension below 1%. Suspension compression does not prove road contact. Gearing and straight-line slip additionally require a gear held for at least one second, throttle above 75%, brake below 10%, and no packet gap over 250 ms.

- **Drift gearing:** at least 50 powered first/second gear samples; at least 25% near 97% of reported maximum RPM; at least one continuous second near that threshold. This is reported as high RPM, not proof of rev-limiter activation. The user must decide if it occurs earlier than desired. APEX offers the existing limiter pass only if current recorded controls and drivetrain yield a supported numeric change. Unsupported gearing produces no suggested action. After a launch, fresh driving data is required before Check drive can suggest another test.
- **Wheelspin:** at least 50 straight powered samples (absolute steering below 15%); driven-wheel normalized slip exceeds 1 in at least 20%. This is an observation only, especially in Drift where slip is intentional. Compare throttle input and the same route before blaming a tune.
- **Suspension travel:** any wheel at/above 97% travel in at least 10% of qualifying samples. This is an observation only. Bumps, landing, surface and ride height can explain it; APEX does not automatically stiffen springs.

No automatic understeer, camber, tire-pressure, ideal temperature, spin-out, lap-time improvement, or optimum tune is inferred from these signals. Tire surface temperature channels lack the inner/middle/outer readings needed for camber diagnostics. Baseline/current values identify which controls exist and establish safe deltas, not why a handling issue happened. Non-drift modes receive telemetry observations; their new symptom passes require an explicit Improve selection.

## Mode menus, updated in v31

| Mode | Improve choices |
| --- | --- |
| Road | Redlines too early, feels underpowered, mid-corner push/rear slide, throttle push/rear slide, skips over bumps |
| Drift | Redlines too early, bogs down while drifting, initiation, slide hold, burnout speed, entry, recovery and steering |
| Drag | Redlines too early, feels underpowered, wanders on straights |
| Rally | Redlines too early, feels underpowered, mid-corner push/rear slide, skips over bumps, throttle push/rear slide |
| Off-road | Redlines too early, feels underpowered, skips over bumps, mid-corner push/rear slide |
| Top speed | Redlines too early, feels underpowered, rear unstable in fast corners, aero tradeoff, wanders on straights |

Every mode exposes `limiter` and `slow_pull` without duplicate menu choices.
Redlines too early reuses the existing longer-gearing test. Feels underpowered
tests a shorter final drive, using the existing 3% default and slider-strength
bounds. The new drift bogging pass applies that same final-drive step to a
recorded RWD/AWD build; it preserves individual gears, tires, differential and
chassis. The established drift limiter pass is unchanged. Top speed uses its
Top-speed gearing slider for strength; other modes use Acceleration.

These choices describe a user-reported symptom, not a telemetry diagnosis.
Underpowered can mean bogging, wheelspin, unsuitable gearing or an actual
hardware limit. A gearing test cannot add horsepower or install parts. One
short hint appears only while a gearing improvement is selected to explain
the intended change. It clears after a verified launch with the selection.
Tune-only captures work; unavailable gearing produces no changes rather than
substituting unrelated controls. Repeating an explicit selection uses the
newest verified settings. The base map is preserved.

The gearing direction was rechecked against ForzaTune's written gearing
explanation on 2026-09-11. The mode additions reuse its authored handling
directions and APEX's existing bounded steps. No calculator, AI model,
generated preset or runtime web call is involved. Validation for this update:
62 backend checks plus dashboard and isolated browser checks covering all six
menus, locked gearing, different current ratios/drivetrains, tune-only input,
unchanged unrelated values, repeat selection, and launch reset.

New policies in `tuning_companion/mode_improvements.py` link each direction to
the authored ForzaTune references below. They reuse the current tune rather than
importing numerical presets. Relative steps of 3–5% are implementation bounds,
not source-validated optima. Differential changes use the author's two-point
direction; caster increases are one tenth and stop at 6.5 without lowering a
pre-existing higher setting. Locked controls are excluded; front/rear throttle
passes require the corresponding driven axle; the aero tradeoff requires both
ends to be adjustable. Gear ordering, units, actual step checks and the existing
verification gate remain enforced. Sources provide directions, not proof that
a particular pass improves a lap time.

The redundant recorded counts, Current mod label, inline Done and Installed parts
panel were removed from Drive. Saved mods sits beside the version. Installed
parts remain in saved capture data. Desktop (1400px), breakpoint (900px) and
320px reflow checks pass, as do disabled, stale-result, repeated-selection,
launch-reset, saved-mod, capture-dialog and PWA checks. All browser writes use
isolated fixtures; no game inputs are sent during validation. The backend suite
passes 258 tests.

## Sources and validation

- [User's tested drift guidance](forza_drift_autotuner_guidance.md) supplies the already implemented limiter pass: small changes to final/low-gear ratios with preserved gear ordering, current values, and pass limits.
- [ForzaTune's authored FH6 guide](https://forzatune.com/guide/the-fully-updated-forza-tuning-guide/) recommends checking ride height before stiffening springs for bottoming and testing on a repeatable route. Only the authored guidance is used, not its calculator or machine-learning services.
- [ForzaTune's FH5 gearing explanation](https://forzatune.com/support/forza-horizon-5-gear-tuning/) provides qualitative ratio/powerband context. No FH5 numeric preset is transplanted into FH6.

Tests cover minimum data, sampling cutoff after a new scan/launch, brief RPM spikes, shifts and gaps, excluded controls, observation-only wheelspin/travel, immutable baseline/current/staged state during a check, stale request rejection, explicit repeated symptom passes, and unsupported gearing. Browser checks use synthetic API fixtures and never operate the game. These checks validate behavior, not improved handling in FH6.
