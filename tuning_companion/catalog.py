"""Offline community car names; never use stock catalog stats as upgraded stats."""
from functools import lru_cache
import json
import re
from pathlib import Path
from .game_data import reference


@lru_cache(maxsize=1)
def _names():
    try:
        return json.loads((Path(__file__).parent / 'data' / 'car_names.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {'fh6': {}, 'legacy': {}}


@lru_cache(maxsize=2)
def _header_catalog(names, models, makes):
    """Game model/make strings, with the existing catalogue supplying the year.

    The make must be a complete, unambiguous prefix of the same ordinal's
    catalogue title. No shortened or missing model words are invented by OCR.
    """
    models=dict(models);result={}
    for ident,name in names:
        aliases=[name]
        year=re.match(r'^(\d{4})\s+(.+)$',name)
        model=models.get(ident)
        if year and model:
            matches=[make for make in makes if year[2].casefold().startswith(make.casefold()+' ')]
            if len(matches)==1:
                local=f'{year[1]} {matches[0]} {model}'
                if local not in aliases:aliases.insert(0,local)
        result[ident]=tuple(aliases)
    return result


def header_catalog():
    reference.refresh()
    return _header_catalog(tuple(sorted(_names().get('fh6',{}).items())),
                           tuple(sorted((k,v['model']) for k,v in reference.cars.items() if v.get('model'))),
                           tuple(sorted(set(reference.makes.values()))))


def car_name(ordinal):
    key = str(ordinal)
    names = _names()
    local = reference.car(ordinal)
    extra = {'game_model': local.get('model'), 'game_short_name': local.get('short_name')} if local else {}
    headers=header_catalog().get(key,())
    if len(headers)>1:extra['game_header_name']=headers[0]
    for source in ('fh6', 'legacy'):
        if key in names[source]:
            return {'catalog_name': names[source][key], 'name_source': source, **extra}
    # A short game label is useful for display but cannot substitute for the
    # complete year/manufacturer/model header used by capture identity checks.
    return {'catalog_name': None, 'name_source': None, **extra}
