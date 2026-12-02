"""Read the installed game's public text resources, never its saves or memory.

STR section layout cross-checked against the installed EN.zip and:
https://github.com/7akeem0/forzatech-localization-toolkit/blob/main/docs/str_format.md
This build's section size excludes the 12-byte section header.
"""
from pathlib import Path
import os
import re
import struct
import time
import zipfile
import xml.etree.ElementTree as ET

from .game_ui import read_upgrade_ui


def read_strings(data, table):
    if len(data) < 152 or len(data) > 4_000_000 or data[:2] != b'\0\x08':
        raise ValueError('Unsupported string table')
    if data[2:128].split(b'\0', 1)[0].decode('ascii') != table:
        raise ValueError('Wrong string table')
    values_at, keys_at = struct.unpack_from('<II', data, 132)
    if values_at != 140 or not values_at < keys_at < len(data):
        raise ValueError('Invalid string table offsets')

    def section(at, end):
        if at + 12 > end:
            raise ValueError('Truncated string table')
        size, blob_size, count = struct.unpack_from('<III', data, at)
        blob = at + 12 + count * 8
        if count > 30000 or size != count * 8 + blob_size or at + 12 + size != end:
            raise ValueError('Invalid string table section')
        result = {}
        for ident, offset in struct.iter_unpack('<II', data[at + 12:blob]):
            if ident in result or offset >= blob_size:
                raise ValueError('Invalid string entry')
            start = blob + offset
            stop = data.index(b'\0', start, end)
            result[ident] = data[start:stop].decode('utf-8')
        return result

    values, keys = section(values_at, keys_at), section(keys_at, len(data))
    if values.keys() != keys.keys() or len(set(keys.values())) != len(keys):
        raise ValueError('String table keys disagree')
    return {key: values[ident] for ident, key in keys.items()}


def find_install():
    explicit = os.environ.get('APEX_FH6_PATH')
    if explicit:
        return Path(explicit)
    steam = Path(os.environ.get('ProgramFiles(x86)', 'C:/Program Files (x86)')) / 'Steam'
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam') as key:
            steam = Path(winreg.QueryValueEx(key, 'SteamPath')[0])
    except (ImportError, OSError):
        pass
    libraries = [steam]
    try:
        text = (steam / 'steamapps/libraryfolders.vdf').read_text(encoding='utf-8')
        libraries += [Path(p.replace('\\\\', '\\')) for p in re.findall(r'"path"\s*"([^"]+)"', text)]
    except OSError:
        pass
    for library in libraries:
        install = library / 'steamapps/common/ForzaHorizon6'
        if (install / 'media/Stripped/StringTables/EN.zip').is_file():
            return install
    return None


class GameData:
    def __init__(self, install=None):
        self.install = Path(install) if install else find_install()
        self.next_check = 0
        self.fingerprint = None
        self.cars, self.upgrades = {}, {}
        self.parts, self.areas, self.formats = {}, {}, {}
        self.makes = {}
        self.ui, self.ui_source, self.ui_error = None, None, ''
        self.source = None
        self.error = ''

    def refresh(self):
        if time.monotonic() < self.next_check:
            return
        self.next_check = time.monotonic() + 60
        if not self.install:
            self.install = find_install()
        if not self.install:
            return
        try:
            archive = self.install / 'media/Stripped/StringTables/EN.zip'
            stat = archive.stat()
            ui_archive = self.install / 'media/UI.zip'
            ui_stat = ui_archive.stat() if ui_archive.is_file() else None
            fingerprint = (stat.st_mtime_ns, stat.st_size,
                           (ui_stat.st_mtime_ns,ui_stat.st_size) if ui_stat else None)
            if fingerprint == self.fingerprint:
                return
            with zipfile.ZipFile(archive) as zip:
                tables = {}
                crcs = {}
                for table in ('Data_Car', 'UpgradeTypes', 'Upgrades', 'UpgradeAreas', 'UpgradeCar', 'List_CarMake'):
                    if table not in ('Data_Car','UpgradeTypes') and table+'.str' not in zip.namelist():
                        tables[table]={};continue
                    info = zip.getinfo(table + '.str')
                    if info.file_size > 4_000_000:
                        raise ValueError('String table too large')
                    tables[table] = read_strings(zip.read(info), table)
                    crcs[table] = f'{info.CRC:08x}'
            cars = {}
            for key, value in tables['Data_Car'].items():
                match = re.fullmatch(r'IDS_(DisplayName|ModelShort)_(\d+)', key)
                if match and value.strip():
                    cars.setdefault(match[2], {})['model' if match[1] == 'DisplayName' else 'short_name'] = value
            self.cars = cars
            upgrades = {}
            for key, value in tables['UpgradeTypes'].items():
                if re.fullmatch(r'IDS_Name_\d+', key) and value.strip():
                    upgrades.setdefault(value.casefold(), []).append(int(key.rsplit('_', 1)[1]))
            # E.g. Fuel System has separate engine-specific IDs. A label alone
            # cannot choose between those, so keep only unambiguous references.
            self.upgrades = {label: ids[0] for label, ids in upgrades.items() if len(ids) == 1}
            def names(table):
                return {int(k.rsplit('_',1)[1]):v for k,v in tables[table].items()
                        if re.fullmatch(r'IDS_Name_\d+',k) and v.strip()}
            self.parts,self.areas=names('Upgrades'),names('UpgradeAreas')
            self.formats={k:v for k,v in tables['UpgradeCar'].items() if k.endswith('Format')}
            self.makes={int(k.rsplit('_',1)[1]):v for k,v in tables['List_CarMake'].items()
                        if re.fullmatch(r'IDS_DisplayName_\d+',k) and v.strip()}
            self.ui,self.ui_source,self.ui_error=None,None,''
            if ui_stat:
                try:
                    files=('Resources/Anthem/Shared_GarageMenus.xaml','Resources/Anthem/Global_KitParts.xaml')
                    with zipfile.ZipFile(ui_archive) as zip:
                        info=[zip.getinfo(name) for name in files]
                        if any(i.file_size>1_000_000 for i in info):raise ValueError('UI resource too large')
                        self.ui=read_upgrade_ui(*(zip.read(i) for i in info))
                    self.ui_source={'archive':str(ui_archive),'crc32':{i.filename:f'{i.CRC:08x}' for i in info}}
                except (OSError,ValueError,KeyError,RuntimeError,NotImplementedError,ET.ParseError,zipfile.BadZipFile) as exc:
                    self.ui_error=str(exc)
            self.source = {'kind': 'local-game-strings', 'archive': str(archive), 'crc32': crcs,
                           'car_count': len(cars), 'upgrade_type_count': len(self.upgrades),
                           'upgrade_name_count':len(self.parts),'upgrade_area_count':len(self.areas),
                           'make_name_count':len(self.makes),
                           'ui':self.ui_source,'ui_error':self.ui_error}
            self.fingerprint, self.error = fingerprint, ''
        except (OSError, ValueError, KeyError, RuntimeError, NotImplementedError, UnicodeError, struct.error, zipfile.BadZipFile) as exc:
            # Never retain a catalog from a now-unreadable game update.
            self.cars, self.upgrades, self.source, self.fingerprint = {}, {}, None, None
            self.parts,self.areas,self.formats={},{},{}
            self.makes={}
            self.ui,self.ui_source=None,None
            self.error = str(exc)

    def car(self, ordinal):
        self.refresh()
        return self.cars.get(str(ordinal), {})

    def upgrade_type(self, label):
        self.refresh()
        return self.upgrades.get(label.strip().casefold())

    def upgrade_ui(self):
        self.refresh()
        return {**self.ui,'source':self.ui_source} if self.ui else None

    def part_name_ids(self, label):
        self.refresh()
        label=label.strip().casefold()
        # The game itself formats aero names as manufacturer - part name.
        if self.formats.get('IDS_AeroPartNameFormat')=='{0} - {1}' and ' - ' in label:
            label=label.split(' - ',1)[1]
        return sorted(ident for ident,name in self.parts.items() if name.casefold()==label)

    def library(self):
        self.refresh()
        return {'scope':'global_name_catalog','per_car_availability':False,
                'installed_state':False,'source':self.source,'error':self.error,
                'areas':[{'id':k,'name':v} for k,v in sorted(self.areas.items())],
                'parts':[{'id':k,'name':v} for k,v in sorted(self.parts.items())],
                'name_formats':self.formats,'upgrade_ui':self.upgrade_ui()}


reference = GameData()
