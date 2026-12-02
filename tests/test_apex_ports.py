"""Real sockets and independent launcher processes, using disposable data only."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from tuning_companion.engine import DEFAULT_PROFILE
from tuning_companion.launcher import ROOT, ensure_helper
from tuning_companion.local_runtime import Endpoint, endpoint_ready, read_endpoint
from tuning_companion.server import CompanionServer


def request(port, method, path, body=None, headers=None):
    connection=HTTPConnection('127.0.0.1',port,timeout=3)
    try:
        connection.request(method,path,json.dumps(body) if body is not None else None,headers or {})
        response=connection.getresponse()
        return response.status,response.read()
    finally:
        connection.close()


class ForeignHandler(BaseHTTPRequestHandler):
    calls=0
    def log_message(self,*args):pass
    def do_GET(self):
        type(self).calls+=1
        self.send_response(404)
        self.end_headers()
        self.wfile.write(b'Another local app')


class PortTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='apex port ')
        self.addCleanup(self.temp.cleanup)
        self.data=Path(self.temp.name)

    def serve(self, server):
        worker=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True)
        worker.start()
        def close():
            server.shutdown();server.server_close();worker.join(2)
        self.addCleanup(close)
        return server

    def test_other_app_keeps_its_port_and_apex_uses_free_port(self):
        foreign=self.serve(ThreadingHTTPServer(('127.0.0.1',0),ForeignHandler))
        apex=self.serve(CompanionServer(foreign.server_port,0,self.data,auto_port=True))
        self.assertNotEqual(apex.server_port,foreign.server_port)
        self.assertEqual(apex.server_address[0],'127.0.0.1')
        self.assertTrue(endpoint_ready(Endpoint(apex.server_port,apex.instance_id)))
        self.assertEqual(request(foreign.server_port,'GET','/')[1],b'Another local app')
        self.assertEqual(request(apex.server_port,'POST','/api/quit',{},{
            'Origin':'http://attacker.example','Content-Type':'application/json'})[0],403)

    def test_default_strict_bind_does_not_share_another_servers_port(self):
        foreign=self.serve(ThreadingHTTPServer(('127.0.0.1',0),ForeignHandler))
        with self.assertRaises(OSError):
            CompanionServer(foreign.server_port,0,self.data)

    def test_competing_process_cannot_take_apex_port_even_with_reuse(self):
        apex=self.serve(CompanionServer(0,0,self.data))
        code="""import socket,sys
with socket.socket() as contender:
    contender.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
    try:
        contender.bind(('127.0.0.1',int(sys.argv[1])))
        contender.listen()
    except OSError as exc:
        print(exc.errno)
    else:
        sys.exit('Competing server took the port')
"""
        result=subprocess.run([sys.executable,'-B','-c',code,str(apex.server_port)],
                              capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertTrue(result.stdout.strip())
        self.assertTrue(endpoint_ready(Endpoint(apex.server_port,apex.instance_id)))
        if os.name=='nt':
            self.assertEqual(apex.socket.getsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE),1)

    def test_recorded_profiles_survive_a_port_change(self):
        first=CompanionServer(0,0,self.data)
        try:
            ident=first.store.save('manual',{**DEFAULT_PROFILE,'name':'Test car','build_name':'Saved build'})
        finally:
            first.server_close()
        second=self.serve(CompanionServer(0,0,self.data))
        self.assertIn(ident,second.store.all())

    def test_health_redirect_is_not_followed(self):
        target=self.serve(ThreadingHTTPServer(('127.0.0.1',0),ForeignHandler))
        class RedirectHandler(ForeignHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header('Location',f'http://127.0.0.1:{target.server_port}/target')
                self.end_headers()
        redirect=self.serve(ThreadingHTTPServer(('127.0.0.1',0),RedirectHandler))
        before=ForeignHandler.calls
        self.assertFalse(endpoint_ready(Endpoint(redirect.server_port)))
        self.assertEqual(ForeignHandler.calls,before)


class LauncherProcessTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='apex launch integration ')
        self.data=Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.stop_helper)
        self.busy=socket.socket()
        self.busy.bind(('127.0.0.1',0));self.busy.listen()
        self.addCleanup(self.busy.close)
        self.preferred=self.busy.getsockname()[1]
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as udp:
            udp.bind(('127.0.0.1',0))
            self.udp=udp.getsockname()[1]

    def stop_helper(self):
        endpoint=read_endpoint(self.data/'launcher/endpoint.json')
        if endpoint is None or not endpoint_ready(endpoint):return
        code,raw=request(endpoint.port,'GET','/api/state')
        token=json.loads(raw)['csrf_token']
        request(endpoint.port,'POST','/api/quit',{},{
            'Origin':endpoint.url,'X-Companion-Token':token,'Content-Type':'application/json'})
        deadline=time.monotonic()+5
        while time.monotonic()<deadline and endpoint_ready(endpoint):
            time.sleep(.05)
        self.assertFalse(endpoint_ready(endpoint),'Test helper did not stop')

    def test_cold_fallback_relaunch_and_saved_port_reuse(self):
        endpoint=ensure_helper(ROOT,port=self.preferred,udp_port=self.udp,data_dir=self.data)
        self.assertNotEqual(endpoint.port,self.preferred)
        self.assertEqual(ensure_helper(ROOT,udp_port=self.udp,data_dir=self.data),endpoint)
        self.stop_helper()
        restarted=ensure_helper(ROOT,udp_port=self.udp,data_dir=self.data)
        self.assertEqual(restarted.port,endpoint.port)
        self.assertNotEqual(restarted.instance_id,endpoint.instance_id)

    def test_stale_saved_port_taken_by_foreign_app_falls_back(self):
        endpoint=ensure_helper(ROOT,port=self.preferred,udp_port=self.udp,data_dir=self.data)
        self.stop_helper()
        with socket.socket() as foreign:
            foreign.bind(('127.0.0.1',endpoint.port));foreign.listen()
            recovered=ensure_helper(ROOT,udp_port=self.udp,data_dir=self.data)
        self.assertNotEqual(recovered.port,endpoint.port)
        self.assertTrue(endpoint_ready(recovered))

    def test_two_independent_launchers_reuse_one_helper(self):
        code="""from pathlib import Path
from tuning_companion.launcher import ROOT,ensure_helper
import json,sys
endpoint=ensure_helper(ROOT,port=int(sys.argv[2]),udp_port=int(sys.argv[3]),data_dir=Path(sys.argv[1]))
print(json.dumps({'port':endpoint.port,'instance_id':endpoint.instance_id}))
"""
        command=[sys.executable,'-B','-c',code,str(self.data),str(self.preferred),str(self.udp)]
        def launch():
            result=subprocess.run(command,cwd=ROOT,capture_output=True,text=True,timeout=35)
            self.assertEqual(result.returncode,0,result.stderr)
            return json.loads(result.stdout)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:launch(),range(2)))
        self.assertEqual(results[0],results[1])
        self.assertTrue(endpoint_ready(Endpoint(**results[0])))


if __name__=='__main__':unittest.main()

