"""Checks for source compatibility and the distribution boundary."""
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.build_apex_windows import stage_assets
from tuning_companion import app_runtime, launcher
from tuning_companion.local_runtime import Endpoint


class PackageTests(unittest.TestCase):
    def test_source_data_stays_in_checkout(self):
        with patch.object(sys, 'frozen', False, create=True):
            self.assertEqual(app_runtime.default_data_dir(Path('source')), Path('source/runtime/tuning-companion'))

    def test_frozen_data_survives_replacing_or_moving_app_folder(self):
        with patch.object(sys, 'frozen', True, create=True), \
             patch.dict(app_runtime.os.environ, {'LOCALAPPDATA': 'C:/Users/Test/AppData/Local'}):
            expected = Path('C:/Users/Test/AppData/Local/APEX Invite Beta')
            self.assertEqual(app_runtime.default_data_dir(Path('old/download')), expected)
            self.assertEqual(app_runtime.default_data_dir(Path('new/download')), expected)

    def test_frozen_children_use_exe_roles_not_python_arguments(self):
        with patch.object(sys, 'frozen', True, create=True), patch.object(sys, 'executable', 'C:/Portable App/Apex.exe'):
            self.assertEqual(app_runtime.child_command('server'), ['C:/Portable App/Apex.exe', '--apex-server'])
            with self.assertRaisesRegex(ValueError, 'unavailable'):
                app_runtime.child_command('studio-worker')
            self.assertEqual(app_runtime.child_environment()['PYINSTALLER_RESET_ENVIRONMENT'], '1')
        with self.assertRaises(ValueError):
            app_runtime.child_command('arbitrary-code')

    def test_frozen_launch_does_not_adopt_source_install_legacy_helper(self):
        with tempfile.TemporaryDirectory() as name:
            data = Path(name)
            folder = data / 'launcher'
            folder.mkdir()
            (folder / 'pwa.json').write_text('{}')
            with patch.object(sys, 'frozen', True, create=True), \
                 patch.object(launcher, 'helper_ready', return_value=True) as legacy, \
                 patch.object(launcher.subprocess, 'Popen', side_effect=RuntimeError('new packaged helper')):
                with self.assertRaisesRegex(RuntimeError, 'new packaged helper'):
                    launcher.ensure_helper(launcher.ROOT, data_dir=data)
            legacy.assert_not_called()

    def test_explicit_data_directory_also_contains_launch_logs(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            with patch.object(launcher, 'launch', return_value=Endpoint(51234, 'a' * 32)):
                self.assertEqual(launcher.main(['--helper-only', '--data-dir', str(folder)]), 0)
            self.assertIn('51234', (folder / 'launcher/launch.log').read_text())

    def test_assets_exclude_personal_font_and_every_offline_asset_exists(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            stage_assets(folder, '0.1.0')
            ui = folder / 'tuning_companion/ui'
            self.assertFalse(list(folder.rglob('*.woff2')))
            self.assertFalse(list(folder.rglob('pwa.json')))
            self.assertFalse(list(folder.rglob('profiles.json')))
            self.assertFalse((folder / 'runtime').exists())
            self.assertFalse(list(folder.rglob('windows_ocr.ps1')))
            self.assertTrue((ui / 'manual.js').is_file())
            for source in ui.rglob('*'):
                if source.suffix in ('.js', '.css', '.html', '.webmanifest'):
                    self.assertNotIn('PPMondwest-Regular.woff2', source.read_text(encoding='utf-8'))
            offline = (ui / 'offline.html').read_text()
            self.assertIn('Open Apex.exe', offline)
            self.assertNotIn('apex-companion://', offline)
            sw = (ui / 'sw.js').read_text()
            self.assertIn("const CACHE = 'apex-offline-portable-0.1.0';", sw)
            assets = re.search(r'const ASSETS = \[(.*?)\];', sw, re.S).group(1)
            for asset in re.findall(r"'(/[^']+)'", assets):
                self.assertTrue((ui / asset.lstrip('/')).is_file(), asset)
            manifest = json.loads((ui / 'manifest.webmanifest').read_text())
            for icon in manifest['icons']:
                self.assertTrue((ui / icon['src'].lstrip('/')).is_file())
            self.assertGreater((folder / 'Apex.ico').stat().st_size, 100)


if __name__ == '__main__':
    unittest.main()
