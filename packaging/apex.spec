# Windows one-folder build. Assets are prepared by scripts/build_apex_windows.py.
import os
from pathlib import Path

root = Path(SPECPATH).parent
assets = Path(os.environ['APEX_BUILD_ASSETS'])
datas = [(str(p), str(p.parent.relative_to(assets))) for p in assets.rglob('*')
         if p.is_file() and p.name not in ('Apex.ico', 'version.txt')]
a = Analysis(
    [str(root / 'scripts/apex_desktop.py')],
    pathex=[str(root), str(root / 'src')],
    binaries=[], datas=datas,
    hiddenimports=['PIL.ImageDraw'],
    hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=['tkinter', 'numpy', 'cv2', 'pytest'],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='Apex',
          debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
          console=False, icon=str(assets / 'Apex.ico'), version=str(assets / 'version.txt'))
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='APEX')
