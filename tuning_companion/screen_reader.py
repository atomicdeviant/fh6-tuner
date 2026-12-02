"""Conservative reader for the English FH6 tuning menu.

Only the middle settings table is parsed. Performance statistics and explanatory
text cannot become tuning values. Unsupported layouts remain read-only.
"""
from __future__ import annotations

import math
import re
from copy import deepcopy

from .windows_control import ControlError
from .screen_layout import bounds, ScreenUnreadable

PAGE_NAMES = {"tires": "Tires", "gearing": "Gearing", "alignment": "Alignment",
              "arb": "Antiroll bars", "springs": "Springs", "damping": "Damping",
              "aero": "Aero", "brakes": "Brakes", "differential": "Differential"}


class OCRValueConflict(ControlError):
    """Conflicting numeric passes can be retried on a fresh, settled frame."""
    def __init__(self, label, readings, ocr, field=None):
        super().__init__(f"OCR readings disagree for {label}.")
        self.label = label
        self.field = field or label
        self.readings = sorted(readings)
        self.ocr = ocr


class OCRReadIncomplete(ControlError):
    """A recognized tuning row is incomplete; fresh frames may recover it."""
    def __init__(self, message, label, ocr):
        super().__init__(message)
        self.label, self.ocr, self.readings = label, ocr, []
        self.field = label


def clean(value):
    return re.sub(r"\s+", " ", value.replace("−", "-").replace("–", "-")).strip().lower()


def numeric_text(text, percent=False):
    text = clean(text)
    # Windows OCR renders the percent glyph as 0/0 on a selected dark row.
    # Normalize only that suffix, and only on known percentage controls.
    if percent:
        text = re.sub(r"(?<=\d)\s*0/0$", "%", text)
    # English FH6 uses grouped values such as 1,052.3 for stiffer springs.
    # Strip only correctly grouped thousands, never arbitrary punctuation.
    # Keep the previously supported decimal comma for one/two decimal places.
    if re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?\s*[%°]?", text):
        text = text.replace(',', '')
    elif re.fullmatch(r"[+-]?\d+,\d{1,2}\s*[%°]?", text):
        text = text.replace(',', '.')
    return text


def number(text, percent=False):
    text = numeric_text(text, percent)
    if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?(?:\s*[%°])?", text):
        return None
    return float(text.rstrip("%° "))


def lines_in(ocr, x0, x1, y0, y1):
    """Regroup words by baseline, since OCR groups columns inconsistently."""
    width, height = ocr["width"], ocr["height"]
    words = [w for line in ocr["lines"] for w in line["words"]
             if x0 <= (w["x"] + w["w"] / 2) / width <= x1
             and y0 <= (w["y"] + w["h"] / 2) / height <= y1]
    groups = []
    for word in sorted(words, key=lambda w: w["y"] + w["h"] / 2):
        cy = word["y"] + word["h"] / 2
        if not groups or abs(groups[-1]["cy"] - cy) > height * .009:
            groups.append({"cy": cy, "words": []})
        groups[-1]["words"].append(word)
    for group in groups:
        group["words"].sort(key=lambda w: w["x"])
        group["text"] = " ".join(w["text"] for w in group["words"])
    return groups


def read_page(ocr, appearance=None, locked=None, *, allow_missing_units=False):
    width, height = ocr["width"], ocr["height"]
    if not ocr.get('layout') and abs(width / height - 16 / 9) > .025:
        raise ControlError("This scanner is calibrated for a 16:9 game window. Use a 16:9 resolution for screenshot tuning.")
    heading = lines_in(ocr, .04, .26, .08, .145)
    if not any(clean(line["text"]) == "tune" for line in heading):
        raise ControlError("Open FH6's Tune Car menu. This screenshot is not a recognized tuning page.")
    tabs = " ".join(g["text"] for g in lines_in({**ocr,'lines':ocr.get('tab_lines',ocr['lines'])}, *bounds(ocr,'tabs',(.10,.88,.145,.193)))).lower()
    if not all(name in tabs for name in ("tires", "gearing", "alignment")):
        raise ScreenUnreadable("The tuning tabs are unreadable. Keep the English menu unobstructed.", 'tabs', ocr)
    headers = lines_in(ocr, *bounds(ocr,'headers',(.275,.525,.194,.89)))
    content = [clean(g["text"]) for g in headers]
    page = None
    tests = [("tires", ("tire pressure",)), ("gearing", ("final drive",)),
             ("alignment", ("camber", "toe")), ("arb", ("antiroll bars",)),
             ("springs", ("springs", "ride height")), ("damping", ("rebound stiffness", "bump stiffness")),
             ("aero", ("downforce",)), ("brakes", ("braking force",)),
             ("differential", ("acceleration", "deceleration"))]
    matches = [key for key, labels in tests if all(label in content for label in labels)]
    if len(matches) == 1:
        page = matches[0]
    if not page:
        raise ScreenUnreadable("The tuning row labels are unreadable. Keep the menu unobstructed.", 'row labels', ocr)
    identity = {**ocr,'lines':ocr.get('identity_lines',ocr['lines'])}
    name_rows = lines_in(identity, .075, .68, .025, .085)
    names = [g["text"] for g in name_rows if re.match(r"^\d{4}\s", g["text"])]
    if len(names) != 1:
        raise ScreenUnreadable("Could not read the car name at the top of the tuning screen.", 'car name', ocr)
    pi_rows = lines_in(identity, .045, .071, .025, .085)
    pis = [int(g["text"]) for g in pi_rows if re.fullmatch(r"\d{3}", g["text"])]
    if len(pis) != 1:
        raise ScreenUnreadable("Could not read the car's PI from the screenshot.", 'car PI', ocr)
    values = lines_in(ocr, *bounds(ocr,'values',(.685,.729,.24,.895)))
    ux0,ux1,uy0,uy1 = bounds(ocr,'units',(.675,.733,.195,.89))
    unit_words = ocr.get("unit_words") or [w for l in ocr["lines"] for w in l["words"]
                  if ux0 < (w["x"]+w['w']/2) / width < ux1 and uy0 < w["y"] / height < uy1]
    group = ""
    fields = []
    for row in headers:
        label = clean(row["text"])
        key = None
        if label in ("tire pressure", "camber", "toe", "front caster", "caster", "springs", "ride height",
                     "rebound stiffness", "bump stiffness", "front", "rear", "center", "centre"):
            # Front/Rear without an adjacent value is a differential group heading.
            if label not in ("front", "rear") or page == "differential":
                group = label
        if page in ("tires", "arb", "aero") and label in ("front", "rear"):
            key = f"{page}.{label}"
        elif page in ("springs", "damping", "alignment"):
            groups = {"springs": "spring", "ride height": "height", "rebound stiffness": "rebound",
                      "bump stiffness": "bump", "camber": "camber", "toe": "toe"}
            if label in ("front", "rear") and group in groups:
                key = f"{page}.{label}_{groups[group]}"
            if page == "alignment" and (label in ("angle", "caster angle") or label == "front" and group in ("caster", "front caster")):
                key = "alignment.caster"
        elif page == "gearing":
            if label == "final drive":
                key = "gearing.final"
            else:
                match = re.fullmatch(r"(?:gear )?([1-9]|10)(?:st|nd|rd|th)?", label)
                if match:
                    key = f"gearing.gear{match[1]}"
        elif page == "brakes":
            key = {"balance": "brakes.balance", "pressure": "brakes.pressure"}.get(label)
        elif page == "differential":
            if group in ("front", "rear") and label in ("acceleration", "deceleration"):
                key = f"differential.{group}_{label}"
            elif group in ("center", "centre") and label == "balance":
                key = "differential.center"
        if key is None:
            continue
        look = appearance(row["cy"]) if appearance else "unverified"
        lock_evidence = locked(row["cy"]) if locked else None
        is_locked = lock_evidence is True
        percent = page in ("brakes", "differential")
        candidates = [v for scan in ocr.get("value_passes", [values]) for v in scan
                      if abs(v["cy"] - row["cy"]) < height * .012 and number(v["text"], percent) is not None]
        # FH6's displayed controls use at most two fractional digits. Broken
        # punctuation such as 1,052.3 -> 1.0523 is incomplete, not a small spring.
        candidates = [v for v in candidates if re.fullmatch(r'[+-]?\d+(?:\.\d{1,2})?\s*[%°]?',numeric_text(v['text'],percent))]
        if page == "gearing":
            # The supported FH6 menu displays every ratio with two decimals.
            # Windows OCR can drop the final digit (observed: 3.71 -> 3.7).
            # An incomplete ratio is unreadable, never a competing value. If
            # no complete read remains, row OCR must recover it before input.
            candidates = [v for v in candidates if re.fullmatch(r"\d+\.\d{2}", numeric_text(v["text"]))]
        distinct = {number(v["text"], percent) for v in candidates}
        if len(distinct) > 1 and not is_locked:
            raise OCRValueConflict(label, distinct, ocr, field=key)
        text = numeric_text(candidates[0]["text"], percent) if candidates and not is_locked else ""
        unit = "ratio" if page == "gearing" else "setting"
        if page in ("brakes", "differential"):
            unit = "%"
        elif page == "alignment":
            unit = "deg"
        elif page == "tires" or page in ("springs", "aero"):
            above = [w for w in unit_words if w["y"] < row["cy"]]
            accepted = {"psi": "psi", "bar": "bar", "lb/in": "lb/in", "lbs/in": "lb/in",
                        "kgf/mm": "kgf/mm", "kg/mm": "kgf/mm", "n/mm": "N/mm",
                        "in": "in", "cm": "cm", "lb": "lb", "lbs": "lb", "kgf": "kgf", "kg": "kgf"}
            recognized = [(w, accepted[clean(w["text"])]) for w in above if clean(w["text"]) in accepted]
            family = ({"psi", "bar"} if page == "tires" else {"lb", "kgf"} if page == "aero"
                      else {"in", "cm"} if key.endswith("_height") else {"lb/in", "kgf/mm", "N/mm"})
            recognized = [(word, unit_name) for word, unit_name in recognized if unit_name in family]
            if not recognized and not is_locked and not allow_missing_units:
                raise OCRReadIncomplete(f"The units for {label} are unreadable.", key, ocr)
            latest_y = max((word["y"] for word, _ in recognized), default=-1)
            unit_reads = {unit_name for word, unit_name in recognized if latest_y - word["y"] < height * .015}
            if len(unit_reads) > 1 and not is_locked:
                raise OCRReadIncomplete(f"OCR unit readings disagree for {label}. Scan again.", key, ocr)
            unit = unit_reads.pop() if len(unit_reads)==1 else "unknown"
        value = number(text)
        if lock_evidence is False and value is None:
            raise OCRReadIncomplete(f"The value for {label} is unreadable and no padlock was confirmed.", key, ocr)
        if percent and value is not None and not 0 <= value <= (200 if key == "brakes.pressure" else 100):
            raise ControlError("The percentage is outside the supported tuning range.")
        decimals = len(text.rstrip("%° ").replace(",", ".").split(".")[1]) if "." in text.replace(",", ".") else 0
        if page == "alignment":
            # The FH6 English alignment page uses one decimal and a degree
            # glyph. Windows OCR also renders that glyph as a trailing zero.
            decimals = 1
            if value is not None and (round(value, 1) != value or not -5 <= value <= (7 if key.endswith("caster") else 5)):
                raise ControlError("The alignment number is not a valid FH6 angle.")
        fields.append({"id": key, "label": (group.title() + " / " if group and page not in ("tires", "arb", "aero", "gearing", "brakes") else "") + row["text"],
                       "value": value, "unit": unit, "decimals": decimals,
                       "y": row["cy"], "appearance": look, "locked": is_locked})
    if not fields or len({f["id"] for f in fields}) != len(fields):
        raise ControlError("Could not identify unique settings on this page.")
    if page == "tires" and {f["id"] for f in fields} != {"tires.front", "tires.rear"}:
        raise ControlError("Both tire pressures must be readable.")
    if ocr.get('layout'):
        ocr['layout']['rows'] = [{'id':f['id'],'center_y':f['y'],'locked':f['locked'],'appearance':f['appearance']} for f in fields]
    return {"page": page, "title": PAGE_NAMES[page], "car_name": names[0], "pi": pis[0],
            "width": width, "height": height, "fields": fields, "layout": ocr.get('layout'),
            "selected": next((f["id"] for f in fields if f["appearance"] == "selected"), None)}


def tune_targets(tune):
    if tune.get("source") == "recording":
        return deepcopy(tune["numeric_targets"])
    mapping = {
        "Tire pressure": {"Front": "tires.front", "Rear": "tires.rear"},
        "Gearing": {"Final drive": "gearing.final", **{f"Gear {i}": f"gearing.gear{i}" for i in range(1, 11)}},
        "Alignment": {"Front camber": "alignment.front_camber", "Rear camber": "alignment.rear_camber",
                      "Front toe": "alignment.front_toe", "Rear toe": "alignment.rear_toe", "Caster": "alignment.caster"},
        "Anti-roll bars": {"Front": "arb.front", "Rear": "arb.rear"},
        "Springs & ride height": {"Front spring": "springs.front_spring", "Rear spring": "springs.rear_spring",
                                  "Front ride height": "springs.front_height", "Rear ride height": "springs.rear_height"},
        "Damping": {f"{a.title()} {k}": f"damping.{a}_{k}" for a in ("front", "rear") for k in ("rebound", "bump")},
        "Aero": {"Front": "aero.front", "Rear": "aero.rear"},
        "Brakes": {"Balance slider": "brakes.balance", "Pressure": "brakes.pressure"},
        "Differential": {**{f"{a.title()} {k}": f"differential.{a}_{k}" for a in ("front", "rear") for k in ("acceleration", "deceleration")},
                         "Center balance to rear": "differential.center"},
    }
    targets = {}
    for section in tune["sections"]:
        for row in section["rows"]:
            key = mapping.get(section["title"], {}).get(row["label"])
            match = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)(.*)", row["value"])
            if not key or not match:
                continue
            unit = match[2].strip()
            if "of slider" in unit:
                continue  # Physical range is unknown; never guess an endpoint.
            if unit == "°": unit = "deg"
            if not unit: unit = "ratio" if key.startswith("gearing.") else "setting"
            targets[key] = {"value": float(match[1]), "unit": unit}
    return targets


def target_for(field, targets):
    if field["value"] is None:
        return None
    target = targets.get(field["id"])
    if target is None:
        return None
    value = target["value"]
    if target["unit"] != field["unit"]:
        conversions = {("psi", "bar"): .0689475729, ("lb/in", "kgf/mm"): .0178579673,
                       ("lb/in", "N/mm"): .175126835, ("lb", "kgf"): .45359237,
                       ("in", "cm"): 2.54}
        multiplier = conversions.get((target["unit"], field["unit"]))
        if multiplier is None:
            raise ControlError(f"Units do not match for {field['label']}.")
        value *= multiplier
    if not math.isfinite(value):
        raise ControlError("Non-finite tune target.")
    return round(value, field["decimals"])
