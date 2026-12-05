"""Report the built invite beta's resources and capability without accessing FH6."""
import argparse
import importlib.util
import json
from pathlib import Path
import platform
import sys
import traceback

from .app_runtime import RESOURCE_ROOT, default_data_dir, invite_beta


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    args = parser.parse_args(argv)
    report = {'ok': False, 'invite_beta': invite_beta(), 'python': platform.python_version(),
              'executable': sys.executable, 'data_dir': str(default_data_dir()), 'checks': {}}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    try:
        paths = ['tuning_companion/ui/index.html', 'tuning_companion/ui/manual.js',
                 'tuning_companion/ui/studio.html', 'tuning_companion/ui/studio-raster.js',
                 'tuning_companion/ui/fonts/VT323-Regular.ttf',
                 'tuning_companion/data/car_names.json', 'tuning_companion/data/tuning_guidance.json',
                 'data/fh6_font_registry.json', 'docs/forza_drift_autotuner_guidance.md']
        missing = [path for path in paths if not (RESOURCE_ROOT / path).is_file()]
        if missing:
            raise RuntimeError('Missing package resources: ' + ', '.join(missing))
        report['checks']['resources'] = True
        modules = ('apex_studio_worker', 'tuning_companion.studio_launch', 'tuning_companion.macro',
                   'tuning_companion.windows_control', 'tuning_companion.ocr')
        bundled = [name for name in modules if importlib.util.find_spec(name) is not None]
        if not invite_beta() or bundled or (RESOURCE_ROOT / 'tuning_companion/windows_ocr.ps1').exists():
            raise RuntimeError('Live automation must be absent from the frozen invite beta: ' + ', '.join(bundled))
        report['checks']['live_automation_absent'] = True
        report['ok'] = True
    except Exception:
        report['error'] = traceback.format_exc()
    args.report.write_text(json.dumps(report, indent=2), encoding='utf-8')
    return 0 if report['ok'] else 1
