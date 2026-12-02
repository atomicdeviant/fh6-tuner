"""Measured screen regions. Geometry is evidence, never a car identity."""
import hashlib
import json
from statistics import median

from .windows_control import ControlError
from .game_ui import counter_regions


class ScreenUnreadable(ControlError):
    def __init__(self, message, field='layout', evidence=None):
        super().__init__(message)
        self.field = self.label = field
        self.evidence = evidence or {}
        self.ocr = self.evidence
        self.readings = []


def words(raw):
    return [word for line in raw.get('lines', []) for word in line.get('words', [])]


def region(bounds):
    x0, x1, y0, y1 = bounds
    return [max(0, x0), max(0, y0), min(1, x1)-max(0, x0), min(1, y1)-max(0, y0)]


def bounds(raw, key, fallback):
    return (raw.get('layout') or {}).get('regions', {}).get(key, fallback)


def finish(kind, size, regions, anchors, text_height):
    descriptor = {'kind':kind, 'source_width':size[0], 'source_height':size[1],
                  'regions':regions, 'anchors':anchors, 'text_height':text_height}
    descriptor['revision'] = hashlib.sha256(json.dumps(descriptor, sort_keys=True).encode()).hexdigest()[:16]
    return descriptor


def _green(pixels, width, x, y):
    at = (y*width+x)*4
    b,g,r = pixels[at:at+3]
    return g > 180 and r > 130 and b < 110 and g > b*1.8


def _runs(values):
    start = None
    for index, present in enumerate(values):
        if present and start is None: start = index
        if not present and start is not None:
            yield start, index
            start = None
    if start is not None: yield start, len(values)


def tuning_layout(raw, pixels=None, size=None):
    width, height = size or (raw['width'], raw['height'])
    if not pixels:
        return None  # Old parsed fixtures remain readable; live captures bind pixels.
    if (width, height) != (raw['width'], raw['height']) or len(pixels) != width*height*4:
        raise ScreenUnreadable('The captured frame and OCR dimensions disagree.')
    heading = [w for w in words(raw) if w['text'].casefold() == 'tune' and w['y'] < height*.25]
    if not heading:
        raise ScreenUnreadable('The Tune heading is unreadable. Keep the menu visible.')
    # Find the three colored panel headings, not a fixed value-column offset.
    step = max(1, height//650)
    yellow_rows = []
    for y in range(int(height*.12), int(height*.45), step):
        hits = sum(_green(pixels,width,int(width*x/100),y) for x in range(8,94,2))
        yellow_rows.append(hits >= 32)
    panels = None
    for first, end in _runs(yellow_rows):
        top, bottom = int(height*.12)+first*step, int(height*.12)+end*step
        if bottom-top < height*.018: continue
        y = min(bottom-1, top+max(2,step))
        segments = [(a,b) for a,b in _runs([_green(pixels,width,x,y) for x in range(width)]) if b-a > width*.10]
        if len(segments) != 3: continue
        left, table, right = segments
        if not (table[1]-table[0] > width*.28 and left[1] < table[0] and table[1] < right[0]): continue
        panels = (left, table, right, top, bottom)
        break
    if panels is None:
        raise ScreenUnreadable('Could not locate the tuning panels. Keep the menu unobstructed.')
    left, table, right, top, bottom = panels
    tx0, tx1 = table[0]/width, table[1]/width
    tw = tx1-tx0
    row_words = [w for w in words(raw) if tx0 < w['x']/width < tx0+tw*.5 and bottom < w['y'] < height*.85]
    text_height = median([w['h'] for w in row_words] or [height*.023])
    regions = {'headers':[tx0+.005,tx0+tw*.54,top/height,.91],
               'values':[tx1-tw*.16,tx1-.003, bottom/height,.91],
               'units':[tx1-tw*.19,tx1-.003,top/height,.91],
               'table':[tx0,tx1,top/height,.91],
               'tabs':[left[0]/width,right[1]/width,max(0,top/height-.075),top/height],
               'locks':[tx1-tw*.13,min(1,tx1+tw*.065),top/height,.91]}
    return finish('tune',(width,height),regions,
                  {'panels':[list(left),list(table),list(right)],'header_band':[top,bottom]},text_height)


def _upgrade_caption(pixels, size):
    """Follow the outside of the card, where long black labels cannot split it.

    Broad coordinates bound the search only. A full-width horizontal seed must
    connect to both vertical edges and another full-width edge. Never accept a
    lone patch of showroom color or the blank right half of a caption.
    """
    width, height = size
    step = max(1, height // 650)
    search_top, search_bottom = int(height * .54), int(height * .73)
    seen = set()
    candidates = []
    for y in range(search_top, search_bottom, step):
        spans = _runs([_green(pixels, width, x, y) for x in range(int(width * .35))])
        for left, right in spans:
            if not (.18 < (right-left)/width < .29 and .03 < left/width < .09):
                continue
            inset = max(2, width // 800)
            edges = (left + inset, right - inset - 1)
            top, bottom = y, y + 1
            while top > search_top and all(_green(pixels,width,x,top-1) for x in edges): top -= 1
            while bottom < search_bottom and all(_green(pixels,width,x,bottom) for x in edges): bottom += 1
            key = (left,right,top,bottom)
            if key in seen: continue
            seen.add(key)
            if not .025 < (bottom-top)/height < .075: continue
            # Rounded corners and antialiasing are outside the probe span.
            probes = range(left+inset*2,right-inset*2,max(1,width//640))
            def horizontal(edge):
                return sum(_green(pixels,width,x,edge) for x in probes)/len(probes) >= .95
            if not all(any(horizontal(edge+dy) for dy in range(-step,step+1)
                           if top <= edge+dy < bottom)
                       for edge in (top+inset,bottom-inset-1)):
                continue
            candidates.append(key)
    if not candidates: return None
    # Short labels can leave an uninterrupted green strip through their letter
    # gaps. A strip contained by a validated complete card is not a second card.
    candidates = [c for c in candidates if not any(
        other[1]-other[0] > c[1]-c[0]+width*.006 and
        other[0] <= c[0]+step and other[1] >= c[1]-step and
        other[2] <= c[2]+step and other[3] >= c[3]-step
        for other in candidates)]
    # Duplicate antialiased edges are one rectangle; separate rectangles are
    # ambiguous and must not authorize an upgrade navigation command.
    if any(max(c[i] for c in candidates)-min(c[i] for c in candidates) >
           (width if i < 2 else height)*.006 for i in range(4)):
        return None
    return max(candidates,key=lambda c:(c[1]-c[0])*(c[3]-c[2]))


def _counter_glyph_band(pixels, size, card):
    """Locate paired counter text when the translucent panels have no contrast.

    This measures complete, aligned glyph groups, not their numeric value.
    The reader must still verify both complete counters and reject conflicting
    OCR. Two plausible baselines are ambiguous, not an invitation to pick one.
    """
    width,height=size
    x0,x1=card; cw=x1-x0
    top,bottom=int(height*.80),int(height*.915)
    columns=[]
    for start,end in ((.355,.501),(.815,1)):
        left,right=round(x0+cw*start),round(x0+cw*end)
        rows=[]
        for y in range(top,bottom):
            rows.append([x for x in range(left,right)
                         if min(pixels[(y*width+x)*4:(y*width+x)*4+3])>210])
        groups=[]
        for a,b in _runs([len(xs)>=max(2,height//700) for xs in rows]):
            if not .012 < (b-a)/height < .029: continue
            xs=[x for row in rows[a:b] for x in row]
            l,r=min(xs),max(xs)+1
            # Clipped text cannot supply a trustworthy counter boundary.
            if l<=left or r>=right or not .15 < (r-l)/(b-a) < 5: continue
            groups.append((l,r,top+a,top+b))
        columns.append(groups)
    pairs=[(a,b) for a in columns[0] for b in columns[1]
           if abs(a[2]-b[2])<=height*.003 and abs(a[3]-b[3])<=height*.003
           and abs((b[1]-a[1])-cw*.5)<height*.003]
    evidence={'glyph_candidates':columns}
    if len(pairs)!=1: return None,evidence
    a,b=pairs[0]
    glyph_top,glyph_bottom=min(a[2],b[2]),max(a[3],b[3])
    padding=max(3,round((glyph_bottom-glyph_top)*.55))
    band=(glyph_top-padding,glyph_bottom+padding)
    if band[0]<=top or band[1]>=bottom: return None,evidence
    # Retain surrounding text: never crop a competing digit or reflection
    # out of the candidate to make it resemble an empty counter.
    for groups,chosen in zip(columns,(a,b)):
        if any(g!=chosen and g[2]<band[1] and g[3]>band[0] for g in groups):
            return None,evidence
    evidence['counter_glyph_boxes']=[a,b]
    return band,evidence


def upgrade_layout(raw, pixels, size, selection, hub=False, ui_spec=None):
    width,height = size
    if (width,height)!=(raw['width'],raw['height']) or len(pixels)!=width*height*4:
        raise ScreenUnreadable('The captured frame and OCR dimensions disagree.')
    if not selection:
        raise ScreenUnreadable('Could not locate the selected upgrade tile. Keep the menu visible.')
    # The wide colored caption bar anchors the lower card and its two counters.
    rectangle = _upgrade_caption(pixels,size)
    card = rectangle[:2] if rectangle else None
    caption = rectangle[2:] if rectangle else None
    if not hub and not card:
        raise ScreenUnreadable('Could not locate the upgrade caption card.')
    # The counter panels are translucent: their color changes with the garage.
    # Measure matching light-to-dark and dark-to-light edges across both tiles,
    # instead of requiring a particular gray. Avoid the icons and digits.
    counter_band = None
    if card:
        x0,x1=card; cw=x1-x0
        probes=[int(x0+cw*f) for f in (.16,.22,.28,.34,.65,.69,.73,.77)]
        gap=max(1,height//650)
        def light(x,y):
            at=(y*width+x)*4
            return sum(pixels[at:at+3])/3
        starts,ends=[],[]
        for y in range(int(height*.80),int(height*.915)):
            delta=[light(x,y+gap)-light(x,y-gap) for x in probes]
            if sum(d < -10 for d in delta)>=7: starts.append(y)
            if sum(d > 10 for d in delta)>=7: ends.append(y)
        pairs=[(a,b) for a in starts for b in ends if height*.025 < b-a < height*.065]
        def separated_tiles(a,b):
            ys=range(a+gap*2,b-gap*2,max(1,(b-a)//12))
            middle=round((x0+x1)/2)
            sides=(round(x0+cw*.34),round(x0+cw*.65))
            return sum(light(middle,y)-sum(light(x,y) for x in sides)/2 > 8
                       for y in ys)/len(ys) >= .8
        pairs=[(a,b) for a,b in pairs if separated_tiles(a,b)]
        if pairs:
            # Several adjacent edge pixels are equivalent. Separate possible
            # tiles are ambiguous; retain the unreadable state in that case.
            if all(max(p[i] for p in pairs)-min(p[i] for p in pairs)<height*.008 for i in (0,1)):
                counter_band=tuple(round(median(p[i] for p in pairs)) for i in (0,1))
    counter_source='panel_edges'
    counter_evidence={}
    if counter_band is None and card:
        counter_band,counter_evidence=_counter_glyph_band(pixels,size,card)
        counter_source='paired_counter_glyphs'
    if counter_band is None and not hub:
        raise ScreenUnreadable('Could not locate the basket counters.', 'basket',
                               {'caption_card':rectangle,**counter_evidence})
    counter_band = counter_band or (int(height*.838),int(height*.903))
    y0,y1=counter_band[0]/height,counter_band[1]/height
    cx0,cx1 = (card[0]/width,card[1]/width) if card else (.046,.293)
    cw = cx1-cx0
    regions={'selection':list(selection), 'counters':[[cx0+cw*.355,cx0+cw*.501,y0,y1],[cx0+cw*.815,cx1,y0,y1]],
             'counter_ocr':[[cx0+cw*.10,cx0+cw*.501,y0,y1],[cx0+cw*.62,cx1,y0,y1]],
             'footer':[.025,.45,.9,.97]}
    if ui_spec and card:
        measured=counter_regions(ui_spec,card,counter_band,size)
        if measured:
            regions['counters']=measured
            regions['counter_ocr']=measured
            counter_evidence['game_ui']=ui_spec
    if caption: regions['caption']=[cx0,cx1,caption[0]/height,caption[1]/height]
    return finish('hub' if hub else 'upgrade',size,regions,
                  {'caption_band':caption,'card':card,'counter_band':counter_band,
                   'counter_source':counter_source,**counter_evidence},height*.022)
