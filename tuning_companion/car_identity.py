"""Compare observed car headers without treating OCR formatting as a new car."""
import unicodedata
import re


def car_name_key(name):
    if not isinstance(name, str):
        return ''
    # The game catalog abbreviates the edition as FE while the shop header
    # spells out Forza Edition. Preserve that suffix so the ordinary car is
    # still distinct; this is an exact title alias, not fuzzy OCR matching.
    name = re.sub(r'\bforza\s+edition\s*$', 'FE', name, flags=re.IGNORECASE)
    # Retain every letter, digit and model suffix. Do not guess I/1, O/0,
    # missing words or similar model names. Only spacing, case and dashes vary.
    return ''.join(c for c in unicodedata.normalize('NFC', name).casefold()
                   if not c.isspace() and unicodedata.category(c) != 'Pd'
                   and c not in ('\u00ad', '\u2212'))


def same_car_name(expected, actual):
    key = car_name_key(expected)
    return bool(key) and key == car_name_key(actual)


def matches_telemetry_name(car, observed):
    """Resolve limited I/l/1 and O/0 glyphs against one known catalogue car.

    Screen-to-screen comparisons remain strict. This only connects a settled
    header to Data Out's independently known car ID; it never repairs values.
    """
    expected = car.get('catalog_name')
    if same_car_name(expected, observed):
        return True
    from .catalog import header_catalog
    names = header_catalog()
    ident = str(car.get('car_id', car.get('signature', '').split(':')[0]))
    if not any(same_car_name(name,expected) for name in names.get(ident,())):
        return False
    b=car_name_key(observed)
    def supported(alias):
        a=car_name_key(alias)
        if not a or len(a)!=len(b) or not re.match(r'^\d{4}',a) or a[:4]!=b[:4]:return False
        differences=[{x,y} for x,y in zip(a[4:],b[4:]) if x!=y]
        return len(differences)<=2 and all(pair in ({'i','1'},{'l','1'},{'o','0'}) for pair in differences)
    # Prefer the installed game's full header when available. A shorter
    # community title cannot excuse missing race numbers or model suffixes.
    if not supported(names[ident][0]):return False
    def glyph_key(name):
        key = car_name_key(name)
        return key[:4] + key[4:].translate(str.maketrans({'i':'1', 'l':'1', 'o':'0'}))
    # A catalogue collision, even with the same PI, cannot authorize a match.
    candidates = {key for key, aliases in names.items() if any(glyph_key(name)==glyph_key(observed) for name in aliases)}
    return candidates == {ident}


def recorded_car_matches(recording, car):
    if not recording or recording.get('pi') != car.get('pi'):
        return False
    identity = recording.get('identity')
    if identity:
        return identity[0] == car.get('signature')
    # An unbound screen recording is display context, never launch evidence.
    return matches_telemetry_name(car, recording.get('car_name'))


def same_screen_car(expected, actual):
    return (same_car_name(expected['car_name'], actual['car_name'])
            and expected['pi'] == actual['pi'])
