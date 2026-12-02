import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from tuning_companion import launcher, local_runtime
from tuning_companion.local_runtime import Endpoint, read_endpoint, write_endpoint


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='apex launcher ')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.folder = self.root / 'runtime/tuning-companion/launcher'
        self.folder.mkdir(parents=True)
        self.chrome = self.root / 'Chrome App/chrome_proxy.exe'
        self.chrome.parent.mkdir()
        self.chrome.touch()
        self.browser = self.chrome.with_name('chrome.exe')
        self.browser.touch()
        self.config = {'executable':str(self.chrome), 'app_id':'a'*32, 'profile':'Profile 2'}
        (self.folder/'pwa.json').write_text(json.dumps(self.config))
        self.endpoint = Endpoint(8765, 'a'*32)

    def test_verified_warm_instance_opens_original_pwa(self):
        write_endpoint(self.folder/'endpoint.json', self.endpoint)
        with patch.object(launcher,'endpoint_ready',return_value=True), patch.object(launcher.subprocess,'Popen') as spawn:
            self.assertEqual(launcher.launch(self.root), self.endpoint)
        spawn.assert_called_once_with([str(self.chrome),'--profile-directory=Profile 2','--app-id='+'a'*32],
                                      cwd=self.chrome.parent,close_fds=True)

    def test_fallback_opens_actual_address_in_same_profile(self):
        with patch.object(launcher,'ensure_helper',return_value=Endpoint(52341,'b'*32)), patch.object(launcher.subprocess,'Popen') as spawn:
            launcher.launch(self.root)
        self.assertEqual(spawn.call_args.args[0],
                         [str(self.browser),'--profile-directory=Profile 2','--app=http://127.0.0.1:52341'])

    def test_fresh_download_needs_no_pwa(self):
        (self.folder/'pwa.json').unlink()
        with patch.object(launcher,'ensure_helper',return_value=self.endpoint), \
             patch.object(launcher,'find_browser',return_value=self.browser), patch.object(launcher.subprocess,'Popen') as spawn:
            launcher.launch(self.root)
        self.assertEqual(spawn.call_args.args[0], [str(self.browser),'--app=http://127.0.0.1:8765'])

    def test_system_browser_fallback(self):
        (self.folder/'pwa.json').unlink()
        with patch.object(launcher,'ensure_helper',return_value=self.endpoint), \
             patch.object(launcher,'find_browser',return_value=None), patch.object(launcher.webbrowser,'open',return_value=True) as browser:
            launcher.launch(self.root)
        browser.assert_called_once_with(self.endpoint.url)

    def test_invalid_pwa_cannot_execute_another_program(self):
        self.config['executable'] = str(self.root/'something.exe')
        (self.folder/'pwa.json').write_text(json.dumps(self.config))
        with patch.object(launcher,'find_browser',return_value=None):
            self.assertIsNone(launcher.browser_command(self.root))

    def test_cold_launch_uses_saved_port_and_verifies_new_identity(self):
        previous = Endpoint(52340,'b'*32)
        write_endpoint(self.folder/'endpoint.json', previous)
        process=Mock(); process.poll.return_value=None
        def start(command, **kwargs):
            self.assertEqual(command[command.index('--port')+1], '52340')
            self.assertIn('--auto-port',command)
            instance=command[command.index('--instance-id')+1]
            write_endpoint(self.folder/'endpoint.json',Endpoint(52341,instance))
            return process
        with patch.object(launcher,'endpoint_ready',side_effect=[False,True]), \
             patch.object(launcher.subprocess,'Popen',side_effect=start) as spawn:
            endpoint=launcher.ensure_helper(self.root)
        self.assertEqual(endpoint.port,52341)
        self.assertNotEqual(endpoint.instance_id,previous.instance_id)
        self.assertEqual(read_endpoint(self.folder/'endpoint.json'),endpoint)
        spawn.assert_called_once()

    def test_failed_helper_does_not_open_browser(self):
        process=Mock();process.poll.return_value=1
        with patch.object(launcher.subprocess,'Popen',return_value=process) as spawn:
            with self.assertRaisesRegex(RuntimeError,'could not start'):
                launcher.launch(self.root)
        spawn.assert_called_once()

    def test_stalled_helper_reports_log(self):
        process=Mock();process.poll.return_value=None
        with patch.object(launcher.subprocess,'Popen',return_value=process):
            with self.assertRaisesRegex(RuntimeError,'helper.log'):
                launcher.ensure_helper(self.root,timeout=0)

    def test_helper_only_never_opens_browser(self):
        with patch.object(launcher,'ensure_helper',return_value=self.endpoint), \
             patch.object(launcher.subprocess,'Popen') as spawn,patch.object(launcher.webbrowser,'open') as browser:
            launcher.launch(self.root,helper_only=True)
        spawn.assert_not_called();browser.assert_not_called()

    def test_registered_uri_opens_current_address_and_rejects_arguments(self):
        with patch.object(launcher,'ROOT',self.root),patch.object(launcher,'launch',return_value=self.endpoint) as launch,patch.object(launcher,'ctypes'):
            for uri in ('apex-companion://start','apex-companion://start/'):
                self.assertEqual(launcher.main(['--helper-only','--uri',uri]),0)
                self.assertFalse(launch.call_args.kwargs['helper_only'])
            launch.reset_mock()
            for uri in ('apex-companion://apply','apex-companion://start?command=apply',
                        'file:///C:/Windows/System32/cmd.exe','apex-companion://start/../apply'):
                self.assertEqual(launcher.main(['--helper-only','--uri',uri]),1)
            self.assertEqual(launcher.main(['--uri','apex-companion://start']),1)
            launch.assert_not_called()

    def test_old_no_browser_option(self):
        with patch.object(launcher,'ROOT',self.root),patch.object(launcher,'launch',return_value=self.endpoint) as launch:
            self.assertEqual(launcher.main(['--no-browser']),0)
        self.assertTrue(launch.call_args.kwargs['helper_only'])

    def test_install_tab_opens_actual_url(self):
        self.assertEqual(launcher.browser_command(self.root,self.endpoint.url,browser_tab=True),
                         [str(self.browser),'--profile-directory=Profile 2',self.endpoint.url])

    def test_startup_errors_are_logged(self):
        with patch.object(launcher,'ROOT',self.root),patch.object(launcher,'launch',side_effect=RuntimeError('test startup failure')),patch.object(launcher,'ctypes'):
            self.assertEqual(launcher.main([]),1)
        self.assertIn('test startup failure',(self.folder/'launch.log').read_text())

    def test_logs_are_bounded(self):
        log=self.folder/'launch.log'
        for _ in range(2):
            log.write_text('x'*(128*1024+1))
            launcher.launch_log(self.root,'ready')
        self.assertEqual(len(list(self.folder.glob('launch*.log'))),2)
        helper=self.folder/'helper.log';helper.write_bytes(b'x'*(256*1024+1))
        process=Mock();process.poll.return_value=1
        with patch.object(launcher.subprocess,'Popen',return_value=process):
            with self.assertRaises(RuntimeError):launcher.ensure_helper(self.root)
        self.assertEqual((self.folder/'helper.previous.log').stat().st_size,256*1024+1)


class EndpointTests(unittest.TestCase):
    def test_invalid_saved_endpoint_does_not_supply_a_destination(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'endpoint.json'
            for data in ([],{'version':1,'port':True,'instance_id':'a'*32},
                         {'version':1,'port':70000,'instance_id':'a'*32},
                         {'version':1,'port':8765,'instance_id':'invalid'},
                         {'version':1,'url':'https://example.com'}):
                path.write_text(json.dumps(data))
                self.assertIsNone(read_endpoint(path))
            path.write_text('{broken')
            self.assertIsNone(read_endpoint(path))
            self.assertEqual(path.read_text(),'{broken')

    def test_health_requires_correct_app_and_instance(self):
        for data,expected in (({'app':'other'},False),
                               ({'app':local_runtime.APP_ID,'instance_id':'b'*32},False),
                               ({'app':local_runtime.APP_ID,'instance_id':'a'*32},True),
                               ([],False)):
            response=Mock();response.read.return_value=json.dumps(data).encode()
            response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False)
            with patch.object(local_runtime,'build_opener') as opener:
                opener.return_value.open.return_value=response
                self.assertEqual(local_runtime.endpoint_ready(Endpoint(8765,'a'*32)),expected)

    def test_html_server_is_not_a_fatal_error(self):
        response=Mock();response.read.return_value=b'<html>Another app</html>'
        response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False)
        with patch.object(local_runtime,'build_opener') as opener:
            opener.return_value.open.return_value=response
            self.assertFalse(local_runtime.endpoint_ready(Endpoint(8765)))


if __name__=='__main__':unittest.main()

