"""Explicit offline diagnostics for a built package; no game actions."""
import argparse
import json
from pathlib import Path
import platform
import sys
import traceback

from .app_runtime import RESOURCE_ROOT, default_data_dir, frozen


def main(argv=None):
    parser = argparse.ArgumentParser(description='Check bundled APEX dependencies without accessing FH6')
    parser.add_argument('report', type=Path)
    parser.add_argument('--ocr', action='store_true')
    args = parser.parse_args(argv)
    report = {'ok': False, 'frozen': frozen(), 'python': platform.python_version(),
              'executable': sys.executable, 'data_dir': str(default_data_dir()), 'checks': {}}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    try:
        import psutil
        from PIL import Image, ImageDraw
        import apex_studio_worker
        import fh6_typecode_probe
        import fh6_typecode_export
        import fh6_typecode_import
        import pixel_art_geometry
        report['checks']['studio_dependencies'] = True
        report['checks']['psutil_version'] = psutil.__version__
        paths = ['tuning_companion/ui/index.html', 'tuning_companion/ui/studio.html',
                 'tuning_companion/ui/fonts/VT323-Regular.ttf', 'tuning_companion/windows_ocr.ps1',
                 'tuning_companion/data/car_names.json', 'tuning_companion/data/tuning_guidance.json',
                 'data/fh6_font_registry.json', 'docs/forza_drift_autotuner_guidance.md']
        missing = [p for p in paths if not (RESOURCE_ROOT / p).is_file()]
        if missing:
            raise RuntimeError('Missing package resources: ' + ', '.join(missing))
        report['checks']['resources'] = True
        if args.ocr:
            from .ocr import WindowsOCR
            sample = args.report.parent / 'package-ocr.png'
            image = Image.new('RGB', (500, 100), 'white')
            ImageDraw.Draw(image).text((20, 20), 'APEX PACKAGE CHECK', fill='black', font_size=36)
            image.save(sample)
            ocr = WindowsOCR()
            try:
                result = ocr.read(sample, scale=1)
                if 'APEX' not in json.dumps(result).upper():
                    raise RuntimeError('Windows OCR started but did not recognize the package test image')
                report['checks']['windows_ocr'] = True
            finally:
                ocr.close()
        report['ok'] = True
    except Exception:
        report['error'] = traceback.format_exc()
    args.report.write_text(json.dumps(report, indent=2), encoding='utf-8')
    return 0 if report['ok'] else 1
