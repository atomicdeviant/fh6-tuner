"""Build a clean portable ZIP. Run with packaging/requirements-windows.txt installed."""
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import uuid
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
VERSION = '0.2.0'


def flag_grid():
    # Original geometric checkered flag; no font glyphs or external artwork.
    bg, green, dim = (2, 6, 2), (160, 239, 120), (37, 73, 25)
    pixels = [[bg for _ in range(32)] for _ in range(32)]
    for y in range(4, 29):
        for x in range(4, 6):
            pixels[y][x] = green
    for y in range(5, 23):
        for x in range(6, 29):
            pixels[y][x] = green if ((x - 6) // 4 + (y - 5) // 4) % 2 == 0 else dim
    return pixels


def flag_png(size):
    grid = flag_grid()
    def chunk(kind, data):
        return struct.pack('!I', len(data)) + kind + data + struct.pack('!I', zlib.crc32(kind + data))
    raw = bytearray()
    for y in range(size):
        raw.append(0)
        for x in range(size):
            raw.extend(grid[y * 32 // size][x * 32 // size])
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('!2I5B', size, size, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(bytes(raw), 9)) + chunk(b'IEND', b''))


def stage_assets(folder, version):
    ui_source = ROOT / 'tuning_companion/ui'
    ui = folder / 'tuning_companion/ui'
    for source in ui_source.rglob('*'):
        if not source.is_file() or source.suffix in ('.pyc', '.woff2') or 'Mondwest-LICENSE' in source.name:
            continue
        target = ui / source.relative_to(ui_source)
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.suffix in ('.html', '.css', '.js', '.webmanifest'):
            text = source.read_text(encoding='utf-8')
            text = re.sub(r'@font-face\s*\{[^}]*PPMondwest[^}]*\}', '', text)
            text = re.sub(r'<link\b[^>]*PPMondwest-Regular\.woff2[^>]*>', '', text)
            text = text.replace("'/fonts/PPMondwest-Regular.woff2', ", '')
            text = text.replace('<option value="PP Mondwest">Mondwest</option>', '')
            text = text.replace('PP Mondwest', 'VT323')
            if source.name == 'offline.html':
                text = text.replace('Start the local helper to connect telemetry and tuning.',
                                    'Open Apex.exe from your extracted APEX folder to reconnect.')
                text = text.replace('Allow the Windows prompt if asked. APEX reconnects automatically.',
                                    'Apex.exe opens the current address automatically, even when the port changes.')
                text = text.replace('<a id="start-helper" class="button" href="apex-companion://start">Start APEX</a>', '')
            if source.name == 'offline.js':
                text = text.replace("start.addEventListener('click'", "start?.addEventListener('click'")
            if source.name == 'sw.js':
                text = re.sub(r"const CACHE = 'apex-offline-[^']+';",
                              f"const CACHE = 'apex-offline-portable-{version}';", text, count=1)
            target.write_text(text, encoding='utf-8')
        elif source.parent.name != 'icons':
            shutil.copy2(source, target)
    icons = ui / 'icons'
    icons.mkdir(exist_ok=True)
    rects = ''.join(f'<rect x="{x}" y="{y}" width="1" height="1" fill="#{bytes(color).hex()}"/>'
                    for y, row in enumerate(flag_grid()) for x, color in enumerate(row))
    svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" shape-rendering="crispEdges">' + rects + '</svg>'
    for source in (ui_source / 'icons').iterdir():
        if source.suffix == '.svg':
            (icons / source.name).write_text(svg, encoding='utf-8')
        elif source.suffix == '.png':
            size = int(source.stem.rsplit('-', 1)[1])
            (icons / source.name).write_bytes(flag_png(size))
    png = flag_png(256)
    (folder / 'Apex.ico').write_bytes(struct.pack('<HHH', 0, 1, 1)
        + struct.pack('<BBBBHHII', 0, 0, 0, 0, 1, 32, len(png), 22) + png)
    for relative in ('docs/forza_drift_autotuner_guidance.md', 'docs/tuning-reference-library.md'):
        target = folder / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / relative, target)
    for source in (ROOT / 'tuning_companion/data').iterdir():
        if source.is_file():
            target = folder / 'tuning_companion/data' / source.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    target = folder / 'data/fh6_font_registry.json'
    target.parent.mkdir(exist_ok=True)
    shutil.copy2(ROOT / 'src/data/fh6_font_registry.json', target)
    versions = tuple(map(int, version.split('.'))) + (0,)
    (folder / 'version.txt').write_text(f'''VSVersionInfo(
      ffi=FixedFileInfo(filevers={versions}, prodvers={versions}, mask=0x3f,
        flags=0, OS=0x40004, fileType=1, subtype=0, date=(0,0)),
      kids=[StringFileInfo([StringTable('040904B0',[
        StringStruct('FileDescription','APEX local companion'),
        StringStruct('FileVersion','{version}'), StringStruct('ProductName','APEX'),
        StringStruct('ProductVersion','{version}'), StringStruct('OriginalFilename','Apex.exe')])]),
        VarFileInfo([VarStruct('Translation',[1033,1200])])])''', encoding='utf-8')


def copy_notices(bundle):
    notices = bundle / 'licenses'
    notices.mkdir()
    for name in ('LICENSE', 'LICENSE.forza-painter', 'LICENSE.custom-importer'):
        shutil.copy2(ROOT / name, notices / name)
    shutil.copy2(ROOT / 'tuning_companion/ui/fonts/OFL.txt', notices / 'VT323-OFL.txt')
    shutil.copy2(ROOT / 'tuning_companion/data/LICENSE-fh6-tel.txt', notices / 'car-data-MIT.txt')
    shutil.copy2(Path(sys.base_prefix) / 'LICENSE.txt', notices / 'Python-LICENSE.txt')
    for name in ('pyinstaller',):
        distribution = importlib.metadata.distribution(name)
        for entry in distribution.files or []:
            if any(part.lower().startswith(('license', 'copying')) for part in entry.parts):
                source = Path(distribution.locate_file(entry))
                if source.is_file():
                    target = notices / name / Path(*entry.parts[1:])
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, target)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', default=VERSION)
    args = parser.parse_args(argv)
    if os.name != 'nt' or struct.calcsize('P') != 8:
        parser.error('Build with 64-bit Python on Windows')
    if not re.fullmatch(r'\d+\.\d+\.\d+', args.version):
        parser.error('Version must be major.minor.patch')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:6]
    work = ROOT / 'build/apex' / stamp
    assets = work / 'assets'
    assets.mkdir(parents=True)
    stage_assets(assets, args.version)
    subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean',
                    '--distpath', str(work / 'dist'), '--workpath', str(work / 'work'),
                    str(ROOT / 'packaging/apex.spec')], cwd=ROOT, check=True,
                   env={**os.environ, 'APEX_BUILD_ASSETS': str(assets)})
    bundle = work / 'dist/APEX'
    shutil.copy2(ROOT / 'packaging/START-HERE.txt', bundle / 'START-HERE.txt')
    shutil.copy2(ROOT / 'docs/apex-invite-beta-tester.md', bundle / 'TESTER-GUIDE.md')
    copy_notices(bundle)
    metadata = {'name': 'APEX Invite Beta', 'version': args.version, 'architecture': 'windows-x64',
                'python': sys.version, 'built_at': stamp,
                'dependencies': {name: importlib.metadata.version(name)
                                 for name in ('pyinstaller', 'pyinstaller-hooks-contrib')},
                'files': {str(p.relative_to(bundle)).replace('\\', '/'): hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in sorted(bundle.rglob('*')) if p.is_file()}}
    (bundle / 'build-info.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')
    output = ROOT / 'dist'
    output.mkdir(exist_ok=True)
    archive = output / f'APEX-Invite-Beta-{args.version}-windows-x64.zip'
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as package:
        for path in sorted(bundle.rglob('*')):
            if path.is_file():
                package.write(path, 'APEX/' + path.relative_to(bundle).as_posix())
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix('.zip.sha256').write_text(f'{digest}  {archive.name}\n', encoding='ascii')
    print(json.dumps({'zip': str(archive), 'bundle': str(bundle), 'bytes': archive.stat().st_size,
                      'sha256': digest}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
