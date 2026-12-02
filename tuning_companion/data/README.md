# Local reference data

## Tuning guidance

`tuning_guidance.json` contains attributed, human-authored reference guidance for
the six driving modes. APEX must not use AI models to generate templates or
recommendations. Rules are matched locally to recorded controls and drivetrain;
reference ranges never silently replace settings. See the
[source library and matching policy](../../docs/tuning-reference-library.md).

## Car names

Offline snapshot downloaded September 10, 2026 from
[TheBanHammer/fh6-tel](https://github.com/TheBanHammer/fh6-tel), licensed under MIT.
The full upstream license is included in `LICENSE-fh6-tel.txt`.

`car_names.json` contains the upstream `src/lib/fh6-car-ordinals.json` table in
`fh6`, and `src/lib/car-ordinals.json` in `legacy`. The upstream car-name helper
uses FH6 entries first and legacy Forza entries as fallback; this companion does
the same and exposes the match source. Names are community mappings that require
confirmation. Unknown cars use their numeric ID. No stock vehicle stats are used
to fill the user's upgraded build.

Class-6 R/X handling follows the primary
[ForzaHorizon6-Overlay guide](https://github.com/SkoiZz94/ForzaHorizon6-Overlay/blob/main/GUIDE.md):
both classes report the same class ID; PI 999 identifies X.
