# Forza Drift Auto-Tuner Guidance Draft

Use this as a handoff note for a Forza tuner tool that scans car parts, reads telemetry, records the current tune, suggests changes, and imports updates back to the car.

This guidance is based on the drift tuning patterns that worked well across the Porsche EV drift builds, Audi RS4 Avant, Audi RS6 Avant, Honda e, and similar high-power AWD/RWD experiments.

---

## Core goal

The tuner should not chase a generic drift preset. It should first identify what the car is doing, then make small targeted changes.

Primary drift targets:

1. **Easy initiation** — car can start a slide without relying only on e-brake.
2. **Controlled breakaway** — rear comes loose, but does not instantly loop.
3. **Slide hold** — car can stay sideways through 1st/2nd/3rd without dying out.
4. **Recovery** — car can be brought back without the rear whipping around.
5. **Steering while sideways** — front end still points and responds while drifting.
6. **Gear usability** — 1st/2nd/3rd each have a role instead of all feeling useless or limiter-bound.

---

## Before moving sliders

Before changing any dials, the tool should generate a text diagnosis like this:

```md
Detected behavior:
- Car is [too planted / too snappy / limiter-bound / not holding slide / hard to recover].
- Main cause is likely [gearing / diff / rear grip / alignment / aero / braking].
- Keep unchanged: [settings that are currently working].
- Change first: [smallest settings likely to fix the issue].
- Avoid changing: [things that would undo the working feel].
```

The tool should preserve what is working. Do not apply broad slider moves just because the user selected Drift. Most good results came from isolating one problem at a time.

---

## Slider interpretation

If the tool uses high-level sliders like the UI shown in the screenshot, use this logic.

| Dial | Low direction | High direction | Practical meaning |
|---|---|---|---|
| Burnout | Hooks up | More wheelspin | Raises/lower breakaway and tire smoke |
| Drift angle | Shallow | Wider slide | Changes willingness to rotate and hold angle |
| Slide hold | Loose | More locked | Controls how strongly the car keeps the slide once initiated |
| Transitions | Smooth | Quicker | Controls side-to-side snap and steering response |
| Acceleration | Longer pull | More punch | Changes gearing aggression and wheel speed buildup |

Important: **Burnout and Acceleration are not the same.**

- If the car does not break loose, increase wheelspin through gearing, rear pressure, rear bias, and diff lock.
- If the car hits limiter too fast, lengthen gearing even if burnout is low.
- If the car initiates but will not hold, adjust 2nd/3rd gear and diff accel before making the rear chaotic.
- If the car is hard to recover, reduce decel lock, add rear toe-in, soften rear ARB/damping, or reduce rear tire pressure.

---

## Main tuning loop

### 1. Diagnose the symptom

Do not start with a full preset. Start with the user’s complaint.

| Symptom | Likely cause | First changes |
|---|---|---|
| Won’t break loose | Too much rear grip, too much front pull, gearing too long/soft | Shorten final/low gear, increase rear pressure, more rear diff accel, more rear bias, reduce rear aero |
| Breaks loose but will not hold | 2nd/3rd too long, rear diff not locked enough, center not rear-biased enough | Tighten 2nd/3rd, raise rear accel, more rear bias, slightly more rear pressure |
| Hits limiter too fast | Gearing too short | Lower final drive and/or lower 1st/2nd gear ratios |
| Burnout to high speed too quickly | Gearing too short and/or rear too loose | Lengthen final/1st, reduce rear pressure, reduce center rear bias, lower rear decel |
| Rear swings out too much on corner entry | Too much decel lock, rear toe too loose, rear ARB too stiff, brake bias too rearward | Lower diff decel, add rear toe-in, soften rear ARB, move brakes forward |
| Initial breakaway good but recovery bad | Rear too unstable after slip starts | Rear toe +0.1/+0.2, lower rear pressure, lower rear decel, add rear aero slightly |
| Steering lazy while drifting | Front lacks bite or front diff is pulling wide | More front toe-out, more front camber, lower front diff accel, more front aero |
| Car too sticky at low speed | Chassis too stable, rear grip too high, gearing too calm | Rear toe 0.0/-0.1, rear pressure up, stiffer rear ARB/springs, shorter low gear |

### 2. Change only 2–4 settings at a time

Best results came from staged tests:

1. Gearing first if limiter, slow wheel speed, or EV gear behavior is the issue.
2. Diff second if the car is not rotating or not holding slide.
3. Tire pressure third if grip level is wrong.
4. Alignment/chassis fourth if the car needs a certain “rear swings out” feel.
5. Aero last unless the issue only happens at high speed.

---

## Gearing rules for drift

### General drift curve

For 4-speed drift builds, use a smooth stair-step curve instead of stacked drag-style gears.

Good general shape:

| Gear | General drift range |
|---|---:|
| Final drive | 3.10–4.10 |
| 1st | 1.90–2.75 |
| 2nd | 1.45–1.95 |
| 3rd | 1.08–1.45 |
| 4th | 0.84–1.05 |

Gear roles:

| Gear | Role |
|---|---|
| 1st | Initiation, donuts, tight slides, low-speed kickout |
| 2nd | Main drift gear for most zones |
| 3rd | Faster sweepers or longer linked corners |
| 4th | High-speed links only |

### When the user says limiter hits too fast

Do not keep shortening the final drive. Make the gearing longer:

- Lower final drive.
- Lower 1st gear ratio.
- Lower 2nd gear ratio.
- Keep 2nd close enough that the car does not bog after shifting.

Example exaggerated correction:

| Problem | Test direction |
|---|---|
| 1st hits limiter too fast | Final 3.80 → 3.35, 1st 2.70 → 2.35 |
| Still too frantic | Final 3.35 → 3.15, 1st 2.35 → 2.20 |
| Too lazy after lengthening | Add rear pressure or diff lock before shortening gears again |

### When the user says it takes too long to build speed

Use a shorter final drive, but keep 1st/2nd long enough to avoid instant limiter.

Example:

| Setting | Direction |
|---|---|
| Final drive | Increase moderately |
| 1st | Slightly increase, not huge |
| 2nd | Keep close to 1st so the engine stays in power |
| 3rd | Make usable, not decorative |

### EV / single-speed-style cars

For EVs that only expose **final drive + 1st**, do not assume extreme short gearing is correct. It can become a burnout missile.

Use this test path:

| Behavior | Final drive / 1st direction |
|---|---|
| Too planted | Shorter: raise final and/or 1st |
| Breaks loose but hits limiter too fast | Longer: lower final and/or 1st |
| Burns to 80 mph too fast | Longer gear plus add some rear stability |
| Good initiation but poor hold | Keep 1st, tune diff/rear pressure/slide hold |

Known working EV drift range from tests:

| Use case | Final drive | 1st |
|---|---:|---:|
| Controlled AWD EV drift base | 3.35–3.60 | 1.55–1.68 |
| More breakaway | 3.70–3.90 | 1.75–1.90 |
| Too violent / burnout missile fix | 3.05–3.30 | 1.45–1.58 |

---

## Differential rules

### AWD hyper drift target

For AWD drift cars, the best feel usually came from a mostly RWD diff, but not always fully maxed.

General AWD drift base:

| Setting | Range |
|---|---:|
| Front accel | 0–12% |
| Front decel | 0–3% |
| Rear accel | 90–100% |
| Rear decel | 65–82% |
| Center balance | 85–96% rear |

Use more aggressive values only when the car is too sticky:

| Setting | Aggressive break-loose |
|---|---:|
| Front accel | 0–3% |
| Front decel | 0% |
| Rear accel | 100% |
| Rear decel | 78–88% |
| Center balance | 94–98% rear |

Use more controlled values when recovery is poor:

| Setting | Controlled recovery |
|---|---:|
| Front accel | 8–18% |
| Front decel | 2–5% |
| Rear accel | 85–94% |
| Rear decel | 55–68% |
| Center balance | 78–88% rear |

### RWD drift target

For RWD cars with rear diff only:

| Goal | Accel | Decel |
|---|---:|---:|
| Controlled drift | 90–96% | 58–68% |
| Hyper angle | 100% | 72–82% |
| More coast/lift rotation | 100% | 82–90% |
| Easier recovery | 86–92% | 50–60% |

Important difference:

- **Accel lock** affects throttle breakaway and slide hold.
- **Decel lock** affects entry, lift-off rotation, and whether the rear swings out when coasting.

If the car breaks loose fine but slides out too much into corners, reduce decel lock before touching accel lock.

---

## Alignment rules

### Standard drift alignment

| Setting | Typical drift range |
|---|---:|
| Front camber | -4.2° to -5.0° |
| Rear camber | -0.2° to -1.0° |
| Front toe | -0.4° to -0.8° |
| Rear toe | -0.1° to +0.2° |
| Caster | 6.8° to 7.4° |

### Rear “swing out from under it” feel

Some long/sticky cars need chassis rotation before wheelspin. This comes from rear slip angle, not just power.

Use this package when the user says the car feels too planted, long, or glued:

| Setting | Value |
|---|---:|
| Rear toe | 0.0° to -0.1° |
| Rear camber | -0.2° to -0.5° |
| Rear diff decel | 78–88% |
| Rear ARB | +2 to +5 from base |
| Rear springs | +20 to +80 lb/in from base |

But if the car becomes hard to catch:

| Recovery change | Value |
|---|---:|
| Rear toe | +0.1° to +0.2° |
| Rear diff decel | 60–72% |
| Rear pressure | -1 to -3 psi |
| Rear ARB | -2 to -5 |

---

## Tire pressure rules

### Drift tires

| Tire | Range |
|---|---:|
| Front | 32–35 psi |
| Rear | 33–38 psi |

### Drag tires used for drift

Drag tires are usually too sticky for drift. If the user insists on drag tires, use high rear pressure.

| Tire | Range |
|---|---:|
| Front | 34–38 psi |
| Rear | 38–45 psi |

If the car hooks too much:

- Raise rear pressure.
- Reduce rear aero.
- Increase rear ARB.
- Increase rear bias / rear accel lock.
- Shorten low gearing slightly.

If the car burns out too fast and cannot hold angle:

- Lower rear pressure.
- Lengthen gearing.
- Add rear toe-in.
- Reduce rear diff decel.

---

## ARB / spring / damping rules

### Drift chassis baseline

| Setting | Direction |
|---|---|
| Front ARB | Softer than rear for front bite |
| Rear ARB | Stiffer for rotation |
| Front springs | Usually softer than rear on AWD/EV drift cars |
| Rear springs | Stiffer to help breakaway |
| Front rebound | High enough for steering response |
| Rear rebound | Higher for quicker rotation, lower for smoother recovery |
| Rear bump | Higher breaks loose faster, lower recovers better |

### If the car is too sticky

| Setting | Direction |
|---|---|
| Rear ARB | Increase |
| Rear springs | Increase |
| Rear rebound | Increase slightly |
| Rear bump | Increase slightly |
| Front ARB | Decrease slightly |

### If the car snaps or is hard to recover

| Setting | Direction |
|---|---|
| Rear ARB | Decrease |
| Rear springs | Decrease |
| Rear rebound | Decrease |
| Rear bump | Decrease |
| Rear toe | Add toe-in |

---

## Aero rules

For drift, front aero can help the car steer while sideways. Rear aero makes the car more planted.

| Goal | Front aero | Rear aero |
|---|---:|---:|
| Hyper drift / break loose | 80–100% cornering | Minimum–25% |
| Controlled drift | 75–90% | 25–50% |
| High-speed stability | 85–100% | 50–75% |
| Too sticky | Keep/increase front | Lower rear |
| Too hard to recover at speed | Keep front | Add rear gradually |

Do not max rear aero on drift cars unless the user specifically says the car spins at high speed and is impossible to catch.

---

## Braking rules

Brake settings mostly affect entry behavior.

| Goal | Brake balance | Pressure |
|---|---:|---:|
| More rotation on entry | 42–46% front | 115–125% |
| Balanced drift | 46–48% front | 110–120% |
| Calm rear entry | 50–52% front | 105–110% |

If initial breakaway is good but corner entry oversteer is too strong, move brake balance forward and lower pressure before reducing throttle breakaway.

---

## Example archetypes that worked

These are not universal presets. Use them as starting personalities the tool can adapt after scanning parts and telemetry.

### Audi RS4 Avant — S1 AWD drift wagon personality

Use this when the user likes a stable AWD wagon that can rotate and hold angle.

| Area | Setting |
|---|---:|
| Front pressure | 32.5 psi |
| Rear pressure | 30.5 psi |
| Final drive | 3.55 |
| 1st | 2.70 |
| 2nd | 1.88 |
| 3rd | 1.42 |
| 4th | 1.05 |
| Front camber | -4.2° |
| Rear camber | -1.0° |
| Front toe | -0.4° |
| Rear toe | 0.0° |
| Caster | 7.0° |
| Front ARB | 20.0 |
| Rear ARB | 34.5 |
| Front springs | 720 lb/in |
| Rear springs | 760 lb/in |
| Front rebound | 10.2 |
| Rear rebound | 9.4 |
| Front bump | 5.3 |
| Rear bump | 4.8 |
| Front diff accel | 32% |
| Front diff decel | 5% |
| Rear diff accel | 100% |
| Rear diff decel | 76% |
| Center balance | 87% rear |

Notes:

- This worked because it kept AWD catchability but gave the rear enough bias and ARB to come around.
- If the rear needs to come out more, raise rear pressure and center bias slightly before changing the whole chassis.

### Audi RS6 Avant — heavier RS4-based drift wagon personality

Use this for heavier, newer AWD wagons that feel planted.

| Area | Setting |
|---|---:|
| Front pressure | 32.5 psi |
| Rear pressure | 31.0 psi |
| Final drive | 3.35 |
| 1st | 2.50 |
| 2nd | 1.76 |
| 3rd | 1.32 |
| 4th | 1.00 |
| Front camber | -4.4° |
| Rear camber | -0.9° |
| Front toe | -0.5° |
| Rear toe | 0.0° |
| Caster | 7.1° |
| Front ARB | 19.0 |
| Rear ARB | 36.0 |
| Front springs | 820 lb/in |
| Rear springs | 900 lb/in |
| Front rebound | 10.8 |
| Rear rebound | 10.2 |
| Front bump | 5.6 |
| Rear bump | 5.2 |
| Front diff accel | 28% |
| Front diff decel | 4% |
| Rear diff accel | 100% |
| Rear diff decel | 74% |
| Center balance | 88% rear |

Notes:

- Same personality as RS4, scaled for weight and extra grip.
- Uses slightly longer gearing and stiffer rear rotation tools.

### Porsche Mission R / AWD EV drift personality

Use this for sticky AWD EV drift cars that need to stop feeling glued.

| Area | Setting |
|---|---:|
| Front pressure | 34.0 psi |
| Rear pressure | 39.5 psi |
| Final drive | 3.40 |
| 1st gear | 1.65 |
| Front camber | -5.0° |
| Rear camber | -0.4° |
| Front toe | -0.7° |
| Rear toe | 0.0° |
| Caster | 7.2° |
| Front ARB | 16.0 |
| Rear ARB | 36.0 |
| Front springs | 620 lb/in |
| Rear springs | 820 lb/in |
| Front rebound | 9.2 |
| Rear rebound | 10.6 |
| Front bump | 4.7 |
| Rear bump | 5.8 |
| Front diff accel | 3% |
| Front diff decel | 0% |
| Rear diff accel | 100% |
| Rear diff decel | 78% |
| Center balance | 94% rear |
| Front aero | 85–95% cornering |
| Rear aero | minimum–25% |

Notes:

- EVs often need less gearing aggression than expected because torque is instant.
- If it becomes a burnout missile, lengthen gearing before adding grip everywhere.

### Honda e — tiny AWD EV hyper drift personality

Use this for tiny EVs that feel too sticky or too traction-controlled.

| Area | Controlled start |
|---|---:|
| Final drive | 3.40–3.60 |
| 1st gear | 1.53–1.62 |
| Front pressure | 34–36 psi |
| Rear pressure | 36–42 psi |
| Front diff accel | 0–5% |
| Front diff decel | 0% |
| Rear diff accel | 100% |
| Rear diff decel | 78–82% |
| Center balance | 92–95% rear |
| Front toe | -0.6° to -0.8° |
| Rear toe | 0.0° to +0.1° |
| Front aero | Max or near max |
| Rear aero | Minimum |

Notes:

- The Honda e example proved that EV gearing numbers can look wrong compared with normal cars.
- A setup around **3.41 final / 1.53 first** can feel more controlled than extreme short gearing.
- If it does not break loose, shorten slightly.
- If it burns too fast, lengthen and tune diff/rear pressure instead.

---

## Suggested tool workflow

### Step 1 — Scan and classify

Classify the car before tuning:

```yaml
car_profile:
  drivetrain: AWD | RWD | FWD
  engine_type: ICE | EV | hybrid
  power_level: low | medium | high | hyper
  tire_compound: drift | sport | rally | semi_slick | slick | drag
  transmission_type: full_gears | 4_speed | final_plus_first | final_only
  weight_class: light | medium | heavy
  wheelbase: short | normal | long
  aero_available: true | false
  user_goal: low_speed_drift | drift_zone | hyper_drift | controlled_tandem | smoke | top_speed_drift
```

### Step 2 — Ask for or infer the complaint

Symptoms should drive the first update:

```yaml
observed_problem:
  initiation: too_planted | good | too_snappy
  limiter: hits_too_fast | fine | bogs
  slide_hold: dies_out | good | spins_out
  recovery: easy | hard_to_bring_back
  steering: responsive | lazy | pushes_wide
  entry_behavior: stable | rear_swings_too_much | understeer
```

### Step 3 — Suggest before applying

The tool should explain the next 3–5 changes before moving dials:

```md
Recommended first pass:
1. Change gearing because limiter behavior is the primary issue.
2. Keep current rear diff accel because initial breakaway is good.
3. Lower rear diff decel because entry oversteer is too strong.
4. Add +0.1° rear toe for recovery.
5. Leave aero unchanged for now because the issue is low-speed.
```

### Step 4 — Apply in small batches

Use no more than 5–8 changed values unless the user requests a full rebuild.

### Step 5 — Telemetry checks

Watch for:

- Rear wheel speed spike relative to front.
- Limiter time in 1st/2nd.
- Steering angle vs yaw response.
- Whether throttle is needed to initiate or if the rear rotates on coast.
- Whether the car recovers after countersteer.
- Tire heat mismatch and pressure behavior.

---

## Guardrails

1. **Do not overreact with all sliders at once.**
2. **Do not make every sticky car max rear bias + max rear pressure immediately.** That can hide the real problem if gearing is wrong.
3. **When limiter hits too fast, fix gearing first.**
4. **When initial breakaway is good, do not reduce rear diff accel.**
5. **When entry oversteer is bad, lower rear diff decel and add rear toe-in.**
6. **When the car is long and planted, controlled rear toe-out can help.** Use -0.1° carefully.
7. **For EVs, test final/1st gearing in smaller steps than ICE cars.**
8. **For drag tires used as drift tires, rear pressure often needs to be high, but gearing may still be the real issue.**
9. **Always preserve the last known good feel and branch from it.**

---

## Quick decision tree

```md
If too planted:
  First: shorten gearing slightly or increase rear pressure.
  Then: more rear diff accel / rear bias.
  Then: rear ARB/springs up.
  Last: rear toe 0.0° or -0.1°.

If limiter too fast:
  First: lengthen final and 1st/2nd.
  Keep: diff and tire pressure if slide feel is good.

If breaks loose but won't hold:
  First: tune 2nd gear.
  Then: raise rear accel or center rear bias.
  Then: slightly raise rear pressure.

If hard to recover:
  First: rear toe +0.1° or +0.2°.
  Then: lower rear diff decel.
  Then: lower rear pressure.
  Then: soften rear ARB/damping.

If rear slides out on corner entry:
  First: lower rear diff decel.
  Then: brake balance forward.
  Then: add rear toe-in.
  Keep: rear diff accel if throttle breakaway feels good.

If steering lazy while sideways:
  First: front toe-out.
  Then: front aero up.
  Then: lower front diff accel if AWD.
  Then: soften front ARB slightly.
```

---

## Preferred response style for the tuner

When generating a new tune, respond like this:

```md
Diagnosis:
The car is [behavior]. The likely cause is [cause]. Because [working part] feels good, I am leaving [settings] unchanged.

Apply these first:
| Setting | Current | New | Why |
|---|---:|---:|---|
| Final drive | 3.35 | 3.50 | More wheel speed without limiter chaos |
| Rear pressure | 39 psi | 40.5 psi | Easier breakaway |
| Rear decel | 78% | 72% | Easier recovery |

Do not change yet:
- Front alignment
- Rear accel lock
- Aero

Next test question:
Does it fail because it will not initiate, will not hold, or cannot recover?
```

This keeps the tool from blindly moving dials and helps preserve the successful feel from prior drift builds.
