# APEX tuning references

Reviewed September 10, 2026. APEX must not use AI models to create tuning templates or recommendations. Runtime tuning uses local, deterministic code and a versioned source catalog. There are no model calls, external inference services, or runtime web requests for tuning. Windows OCR reads the game screens; it does not create templates.

## Sources and scope

| Source | Applicability | Used for |
| --- | --- | --- |
| [Anthony Curtis / ForzaTune](https://forzatune.com/guide/the-fully-updated-forza-tuning-guide/) | Author's FH6 guide | Road and loose-surface pressure reference ranges, roll-bar balance, suspension travel and aero tradeoffs |
| [ForzaTune gearing guide](https://forzatune.com/support/forza-horizon-5-gear-tuning/) | FH5 and earlier, directional reference only | Drag and top-speed gearing experiments with measured acceleration/speed comparisons |
| [QuickTune dirt/cross-country guide](https://forzaquicktune.com/tuning-guide/fh5/part4/) | FH5, directional reference only | Rally/off-road compliance, travel, and chassis-specific considerations |
| [JesusGodGod's firsthand FH6 RWD drift guide](https://www.reddit.com/r/ForzaHorizon6/comments/1u2d7ag/a_guide_to_rwddrift_tuning/) | Community experience, RWD only | Rear pressure and acceleration-lock references; not presented as universal consensus |
| [Your tested drift notes](forza_drift_autotuner_guidance.md) | User-tested AWD/RWD behavior | Controlled symptom passes, preserving working gears and limiting simultaneous changes |

The machine-readable references are in `tuning_companion/data/tuning_guidance.json`. Every rule has a source ID. Older-game directions are labeled in the UI; their numerical setup tables were not imported as FH6 presets. Reference ranges are starting points for comparison, not validated tunes for every car.

## Matching and control behavior

- Setup precedes Driving feel. A current, complete recording of the same car, PI, build signature, and session unlocks the controls. Saved data alone does not authorize game input.
- Preferences are saved by the recorded build's identity, including verified parts and control layout. A fresh recording establishes a new adjustment baseline. Global preferences from the old interface are not assigned to an unidentified car.
- Every mode's center position, 50, means keep that recorded baseline. It is not a measured handling score. Selecting a mode alone makes no changes.
- The thin tick is the recording baseline. The filled handle is the requested adjustment. The hollow marker is a verified APEX request for that mode, or the baseline when verified current values equal it. The highlighted gap shows the requested movement. Settings under each dial compare actual current readings with proposed values.
- Current markers require a complete matching verification, identical saved values, and the current rule version. Symptom passes and partially deferred slider passes do not manufacture a current dial position. APEX cannot uniquely reverse-map an arbitrary tune into five subjective feel scores.
- The mode guide includes only rules supported by recorded adjustable controls and any required drivetrain. Verified installed parts remain attached as build context. Unread parts, weight, and slider limits are not guessed.
- Reference comparisons use the game's recorded units. Recent driving evidence appears only after enough relevant samples; a telemetry fraction is an observation, not a diagnosis.

## Boundaries for future changes

Do not add LLM, generative-model, or external inference dependencies for tuning. New templates need an attributable human-authored source or user-provided test results, game/version applicability, and compatible control/drivetrain conditions. Preserve the immutable recordings and verified launch history.

The existing slider coefficients are bounded adjustment increments implemented in code, not source-validated optimal values. This update removes their hidden mode offsets; it does not relabel those coefficients as researched presets. Source ranges remain reference guidance and do not silently overwrite settings. Repeatable driving tests are still required to establish a better tune for a particular build.
