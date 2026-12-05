"""Read installed upgrades from the English FH6 shop, never from previews."""
import json
from pathlib import Path
import re

from .screen_reader import clean, lines_in
from .windows_control import ControlError
from .screen_layout import ScreenUnreadable, bounds


class UpgradeFooterUnreadable(ScreenUnreadable):
    def __init__(self):
        super().__init__("Cannot read the bottom-left menu controls. Hide overlays covering Enter / OK or A / OK, then record again. No part was selected.")


def zero_ring(mask):
    """One tall, enclosed counter: reject the open/split bowls of 1-9."""
    if mask is None: return False
    remaining = {(x,y) for y in range(24) for x in range(16) if not mask[y*16+x]}
    holes = []
    while remaining:
        pending = [remaining.pop()]; component = set(pending)
        while pending:
            x,y = pending.pop()
            for point in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
                if point in remaining:
                    remaining.remove(point); component.add(point); pending.append(point)
        if not any(x in (0,15) or y in (0,23) for x,y in component): holes.append(component)
    if len(holes) != 1: return False
    hole = holes[0]
    x0,x1 = min(x for x,y in hole),max(x for x,y in hole)
    y0,y1 = min(y for x,y in hole),max(y for x,y in hole)
    return (len(hole)>60 and x0>=2 and x1<=13 and y0<=6 and y1>=17
            and x1-x0>=4 and all(any((x,y) in hole for x in range(3,13)) for y in range(6,18)))


def basket_status(pixels, size, layout, readings=None):
    """Empty/nonempty/unreadable, combining complete OCR digits and glyphs."""
    templates = json.loads((Path(__file__).parent/'data/upgrade-zero.json').read_text())
    evidence = []
    for index,box in enumerate(layout['regions']['counters']):
        mask = digit_mask(pixels,size,box)
        score = max((sum(a==b for a,b in zip(mask,t))/len(mask) for t in templates),default=0) if mask else 0
        ring = zero_ring(mask)
        glyph_zero = ring and score >= .84
        texts = (readings or [[],[]])[index]
        numbers = {int(t.replace(',','')) for t in texts if re.fullmatch(r'\d+|\d{1,3}(?:,\d{3})+',t.strip())}
        conflict = len(numbers)>1 or glyph_zero and any(n>0 for n in numbers)
        state = ('unreadable' if conflict else 'nonempty' if numbers and next(iter(numbers))>0
                 else 'empty' if glyph_zero else 'unreadable')
        evidence.append({'region':box,'zero_similarity':score,'zero_ring':ring,'ocr':texts,'state':state})
    state = ('nonempty' if any(e['state']=='nonempty' for e in evidence) else
             'empty' if all(e['state']=='empty' for e in evidence) else 'unreadable')
    return {'state':state,'counters':evidence}


def text_in(raw, bounds):
    return [g["text"] for g in lines_in(raw, *bounds)]


def controller_confirm_prompt(pixels, size, raw):
    """Verify colored controller buttons beside OCR's explicit OK/Back actions.

    Windows OCR often calls the circular A glyph '0'. A zero alone is never
    confirmation: require the green filled circle, adjacent OK text, and the
    separate red Back button on the same footer baseline.
    """
    width, height = size
    if (width, height) != (raw["width"], raw["height"]) or len(pixels) != width * height * 4:
        return False
    words = [w for line in raw["lines"] + raw.get("footer_lines", []) for w in line["words"]
             if .91 < (w["y"] + w["h"] / 2) / height < .96]
    confirms = [w for w in words if clean(w["text"]) in ("ok", "0k") and .035 < w["x"] / width < .105]
    backs = [w for w in words if clean(w["text"]) == "back" and .07 < w["x"] / width < .18]

    def button(word, color):
        h = word["h"]
        if not .009 < h / height < .03:
            return False
        x0, x1 = max(0, int(word["x"] - h * 2.2)), int(word["x"] - h * .2)
        y0, y1 = max(0, int(word["y"] - h * .4)), min(height, int(word["y"] + h * 1.4))
        points = []
        for y in range(y0, y1):
            for x in range(x0, x1):
                b, g, r = pixels[(y * width + x) * 4:(y * width + x) * 4 + 3]
                colored = (g > 100 and g > r * 1.25 and g > b * 1.25) if color == "green" else (r > 130 and r > g * 1.4 and r > b * 1.2)
                if colored:
                    points.append((x, y))
        if not points:
            return False
        left, right = min(x for x, y in points), max(x for x, y in points)
        top, bottom = min(y for x, y in points), max(y for x, y in points)
        w, bh = right - left + 1, bottom - top + 1
        if left <= x0 or right >= x1 - 1 or top <= y0 or bottom >= y1 - 1:
            return False
        if not (.78 < w / bh < 1.22 and .7 < bh / h < 1.6 and .42 < len(points) / (w * bh) < .86):
            return False
        # A filled round button has clear corners; a colored tile/overlay does not.
        normalized = [((x - left + .5) / w, (y - top + .5) / bh) for x, y in points]
        corners = sum(min(x, 1 - x) < .2 and min(y, 1 - y) < .2 for x, y in normalized)
        middle = sum(.25 < x < .75 and .25 < y < .75 for x, y in normalized)
        return corners / len(points) < .11 and .1 < middle / (w * bh * .25) < .85

    return any(button(ok, "green") and button(back, "red")
               for ok in confirms for back in backs
               if back["x"] > ok["x"] + ok["w"] and abs(back["y"] - ok["y"]) < height * .008)


def selected_box(pixels, size, hub=False):
    """Find both long yellow sides of the selection outline in the menu area."""
    width, height = size
    runs = []
    def yellow_at(x,y):
        if not 0 <= y < height: return False
        at=(y*width+x)*4
        b,g,r=pixels[at:at+3]
        return r>150 and g>185 and b<90
    for x in range(int(width * .033), int(width * .301), max(1, width // 1280)):
        start = None
        for y in range(int(height * (.40 if hub else .15)), int(height * (.855 if hub else .605))):
            b, g, r = pixels[(y * width + x) * 4:(y * width + x) * 4 + 3]
            yellow = r > 150 and g > 185 and b < 90
            if yellow and start is None: start = y
            if not yellow and start is not None:
                if (y - start) / height > (.025 if hub else .095): runs.append((x, start, y))
                start = None
        if start is not None and (y - start) / height > (.025 if hub else .095):
            runs.append((x, start, y))
    pairs = []
    for left in runs:
        for right in runs:
            span = (right[0] - left[0]) / width
            shape = (.16 < span < .25) if hub else (.05 < span < .14 and .85 < (right[0]-left[0])/max(1,left[2]-left[1]) < 1.18)
            if shape and abs(left[1] - right[1]) < height * .006 and abs(left[2] - right[2]) < height * .006:
                # The top and bottom must join the two sides. Visible square
                # borders validate a tile at this scale; width percentages only
                # bound the search and cannot authorize an isolated stripe.
                hits = []
                for edge in (left[1],left[2]-1):
                    probes = range(left[0]+int((right[0]-left[0])*.2),left[0]+int((right[0]-left[0])*.8),max(1,width//640))
                    margin=max(2,height//300)
                    hits.append(sum(any(yellow_at(x,edge+dy) for dy in range(-margin,margin+1)) for x in probes)/max(1,len(probes)))
                if min(hits)<.7: continue
                pairs.append((left[0] / width, min(left[1], right[1]) / height,
                              right[0] / width, max(left[2], right[2]) / height))
    if not pairs and not hub:
        # The friends overlay may cover the middle of the left edge. Require
        # an intact right edge plus the top and bottom of the opposite edge.
        for right in runs:
            for x in range(max(int(width*.043), right[0]-int(width*.088)), right[0]-int(width*.077)):
                hits = []
                for y in range(right[1], right[2]):
                    b, g, r = pixels[(y*width+x)*4:(y*width+x)*4+3]
                    hits.append(r > 150 and g > 185 and b < 90)
                margin = max(1, int(height*.008))
                if sum(hits) > len(hits)*.55 and any(hits[:margin]) and any(hits[-margin:]):
                    pairs.append((x/width, right[1]/height, right[0]/width, right[2]/height))
    if not pairs: return None
    # Adjacent pixels describe one border; separated boxes indicate animation.
    if max(p[0] for p in pairs) - min(p[0] for p in pairs) > .01 or max(p[1] for p in pairs) - min(p[1] for p in pairs) > .01:
        return None
    return tuple(sum(p[i] for p in pairs) / len(pairs) for i in range(4))


def digit_mask(pixels, size, bounds):
    width, height = size
    x0, x1, y0, y1 = bounds
    points = []
    for y in range(int(y0 * height), int(y1 * height)):
        for x in range(int(x0 * width), int(x1 * width)):
            p = pixels[(y * width + x) * 4:(y * width + x) * 4 + 3]
            if min(p) > 210: points.append((x, y))
    if not points: return None
    left, right = min(p[0] for p in points), max(p[0] for p in points)
    top, bottom = min(p[1] for p in points), max(p[1] for p in points)
    if left <= int(x0 * width) or right >= int(x1 * width) - 1 or top <= int(y0 * height) or bottom >= int(y1 * height) - 1:
        return None  # Never normalize a cropped digit into a plausible zero.
    if not .4 < (right - left + 1) / (bottom - top + 1) < .85: return None
    if not .012 < (bottom - top + 1) / height < .029: return None
    white = set(points)
    return [int((left + round(x * (right-left) / 15), top + round(y * (bottom-top) / 23)) in white)
            for y in range(24) for x in range(16)]


def empty_basket(pixels, size, part_layout=False):
    # Windows OCR omits isolated zeroes. Match the two observed zero glyphs,
    # including their full bounding boxes, instead of assuming missing means 0.
    templates = json.loads((Path(__file__).parent / "data/upgrade-zero.json").read_text())
    # Stay inside the dark counter tiles; showroom reflections above/below
    # them are not part of the number (notably the DeLorean engine camera).
    # Part detail screens move both counters down by one text half-line.
    top, bottom = (.86, .89) if part_layout else (.85, .88)
    for bounds in ((.14, .17, top, bottom), (.255, .289, top, bottom)):
        mask = digit_mask(pixels, size, bounds)
        if mask is None or not any(sum(a == b for a, b in zip(mask, template)) / len(mask) >= .91 for template in templates):
            return False
    return True


def normalized_installed(raw, box, reread):
    """Require one whole INSTALLED badge inside the native selection rectangle."""
    width, height = raw["width"], raw["height"]
    normalized = reread([0, 0, 1, 1], None)
    if (normalized["width"], normalized["height"]) != (width, height):
        return False
    footer = clean(" ".join(text_in(normalized, (.035, .4, .91, .96))))
    if re.search(r"\b(?:install|buy|purchase|remove)\b", footer):
        return False
    selected = text_in(normalized, (box[0], box[2], box[1], box[3]))
    if any(clean(text) in ("not installed", "uninstalled", "owned") for text in selected):
        return False

    def badges(result):
        return [word for line in result["lines"] if clean(line["text"]) == "installed"
                for word in line["words"] if clean(word["text"]) == "installed"
                and .045 <= word["x"] / width < .30 and .15 <= word["y"] / height < .59]

    def inside(word):
        return (box[0] < word["x"] / width < (word["x"] + word["w"]) / width < box[2]
                and box[1] < word["y"] / height < (word["y"] + word["h"]) / height < box[3])

    full = badges(normalized)
    if full:
        return len(full) == 1 and inside(full[0])
    # A colored marker can interfere with full-frame OCR. Require two crop
    # passes to read the same text inside the native highlight and agree on
    # its location. A badge elsewhere or a purchase footer cannot reach here.
    # The top of a part tile carries its badge. Lower labels can be tire sizes.
    tile = [box[0], box[1], box[2] - box[0], (box[3] - box[1]) * .28]
    matches = []
    for preprocess in ("gray", "contrast"):
        crop = reread(tile, preprocess)
        found = badges(crop)
        if (crop["width"], crop["height"]) != (width, height) or len(found) != 1 or not inside(found[0]):
            return False
        matches.append(found[0])
    return all(abs(matches[0][key] - matches[1][key]) <= height * .005 for key in ("x", "y", "w", "h"))


def read_upgrade(raw, box, basket_empty, reread_badge=None):
    width, height = raw["width"], raw["height"]
    if not raw.get('layout') and abs(width / height - 16 / 9) > .025:
        raise ControlError("Use a 16:9 game resolution for build recording.")
    identity = {**raw, "lines": raw.get("identity_lines", raw["lines"])}
    names = [t for t in text_in(identity, (.075, .68, .025, .085)) if re.match(r"^\d{4}\s", t)]
    pis = [int(t) for t in text_in(raw, (.045, .071, .025, .085)) if re.fullmatch(r"\d{3}", t)]
    crop_pis = [int(t) for t in text_in(identity, (.045, .071, .025, .085)) if re.fullmatch(r"\d{3}", t)]
    if len(pis) == 1 and len(crop_pis) == 1 and pis != crop_pis:
        raise ControlError("The car PI readings disagree. Keep the menu clear and still.")
    if len(pis) != 1: pis = crop_pis
    headings = text_in(raw, (.04, .30, .10, .163))
    if len(headings) != 1 and raw.get("heading_lines"):
        headings = text_in({**raw, "lines": raw["heading_lines"]}, (.04, .30, .10, .163))
    if not headings:
        headings = [t for t in text_in(raw, (.04, .30, .15, .20)) if clean(t) == "upgrades"]
    if len(names) != 1 or len(pis) != 1 or len(headings) != 1 or box is None:
        raise ScreenUnreadable("Could not verify the upgrade screen. Keep the menu clear and still.", 'upgrade header', raw)
    heading = headings[0]
    hub = clean(heading) == "upgrades"
    if hub:
        captions = text_in(raw, (.04, .235, box[1], box[3]))
    else:
        captions = text_in({**raw,'lines':raw.get('caption_lines',raw['lines'])}, bounds(raw,'caption',(.05,.292,.59,.66)))
    if len(captions) != 1:
        raise ScreenUnreadable("Could not read the highlighted upgrade.", 'upgrade caption', raw)
    footer_lines = text_in(raw, (.035, .4, .91, .96))
    if raw.get("footer_lines"):
        # Preserve warnings/actions from the full frame as well as the crop.
        footer_lines += text_in({**raw, "lines": raw["footer_lines"]}, (.035, .4, .91, .96))
    footer = clean(" ".join(footer_lines))
    markers = text_in(raw, (.045, .30, .15, .59))
    marker_words = clean(" ".join(markers)).split()
    performance = any(clean(t) == "performance" for t in text_in(raw, (.30, .55, .59, .66)))
    install = bool(re.search(r"\b(?:install|buy|purchase|remove)\b", footer))
    # The white keycap and adjacent action can be recognized in different OCR
    # passes. Combine only the first footer control, preserving Install above.
    primary = text_in(raw, (.035, .105, .91, .96))
    if raw.get("footer_lines"):
        primary += text_in({**raw, "lines": raw["footer_lines"]}, (.035, .105, .91, .96))
    primary_words = set(clean(" ".join(primary)).split())
    # Touching a controller changes Enter to A. The adjacent action must still
    # explicitly say OK; A alone cannot make an Install/Buy preview a menu.
    confirm_ok = (bool(primary_words & {"enter", "a"}) or raw.get("controller_confirm_verified") is True) and bool(primary_words & {"ok", "0k"})
    if not hub and not (confirm_ok or install or "toggle" in footer):
        raise UpgradeFooterUnreadable()
    menu = confirm_ok and not install and "toggle" not in footer and not performance and not any("installed" in t or "owned" in t for t in marker_words)
    selected_markers = text_in(raw, (box[0], box[2], box[1], box[3]))
    selected_installed = any(clean(t) == "installed" for t in selected_markers)
    contradictory = any(clean(t) in ("not installed", "uninstalled", "owned") for t in selected_markers)
    recovered = (not hub and basket_empty is True and height > 1080 and reread_badge is not None
                 and not install and not selected_installed and not contradictory and "owned" not in marker_words
                 and bool(re.search(r"\btoggle\b", footer)) and normalized_installed(raw, box, reread_badge))
    if hub:
        if not all(t in clean(" ".join(text_in(raw, (.04, .235, .44, .85)))) for t in ("custom upgrade", "custom tuning", "auto upgrade")):
            raise ControlError("The upgrades hub is not recognized.")
        kind = "hub"
    elif menu:
        kind = "menu"
    elif "toggle" in footer and (performance or recovered or any(t in ("installed", "owned") for t in marker_words)):
        kind = "part"
    else:
        raise ControlError("This upgrade layout is not supported yet. No part was selected.")
    if not hub and basket_empty is None:
        raise ScreenUnreadable('The basket counters are unreadable. Keep the counter tiles visible, then Continue.', 'basket', raw)
    if not hub and basket_empty is False:
        raise ControlError("Empty the upgrade basket before recording the installed build.")
    installed = kind == "part" and not install and not contradictory and (selected_installed or recovered)
    stats = {}
    if installed:
        detail = {**raw, "lines": raw.get("detail_lines", raw["lines"])}
        stat_text = " ".join(text_in(detail, (.05, .255, .65, .84))).lower()
        for key, label, unit, limits in (("power", "power", "hp|kw|ps", (1, 10000)),
                ("torque", "torque", r"ft[·�•. ]?lb|nm|n·m", (1, 20000)),
                ("weight", "weight", "lb|kg", (100, 50000)),
                ("front_weight", "front", "%", (10, 90))):
            match = re.search(r"\b" + label + r"\s+([\d,]+(?:\.\d+)?)\s*(" + unit + r")", stat_text)
            if match:
                number = float(match[1].replace(",", ""))
                if limits[0] <= number <= limits[1]:
                    stats[key] = {"value": number, "unit": "ft·lb" if match[2].startswith("ft") else match[2]}
        drives = [t for t in text_in(raw, (.22, .25, .70, .74)) if t in ("AWD", "RWD", "FWD")]
        if len(drives) == 1: stats["drivetrain"] = drives[0]
    return {"kind": kind, "heading": heading, "caption": captions[0], "installed": installed,
            "stats_mode": any(clean(t).startswith("power ") or clean(t) == "power" for t in text_in(raw, (.05, .29, .65, .69))),
            "stats": stats, "car_name": names[0], "pi": pis[0], "width": width, "height": height,
            "selection": [round(v, 3) for v in box], "empty_basket": basket_empty, 'layout':raw.get('layout')}
