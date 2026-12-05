"""Use Apple's desktop and mobile UI test runners to install the real web player."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import secrets
import threading
import json
import plistlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.request

platform=sys.argv[1]
mac=platform=='macOS'
source=Path(__file__).resolve().parent
temp=Path(os.environ['RUNNER_TEMP'])
results=temp/'install-results'
results.mkdir(exist_ok=True)
witness=threading.Event()
probe=None
index=temp/'qa-site/site/index.html'
original=index.read_bytes()
path='/'+secrets.token_urlsafe(16)
class Witness(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path==path:
            witness.set()
            self.send_response(204)
        else: self.send_response(404)
        self.end_headers()
    def log_message(self,*args): pass
probe=ThreadingHTTPServer(('127.0.0.1',0),Witness)
threading.Thread(target=probe.serve_forever,daemon=True).start()
condition = "true" if mac else "navigator.standalone || matchMedia('(display-mode: standalone)').matches"
report=f"<script>if({condition}) new Image().src='http://127.0.0.1:{probe.server_port}{path}'</script>"
index.write_bytes(original.replace(b'</body>',report.encode()+b'</body>'))
if mac:
    server=subprocess.Popen(['/bin/sh',str(temp/'qa-site/Start on Mac.command')],start_new_session=True)
    url='http://127.0.0.1:8787/'
else:
    server=subprocess.Popen([sys.executable,str(temp/'qa-site/serve.py'),'--port','18734'])
    url='http://127.0.0.1:18734/'
def run(*args,**kw):
    subprocess.run(args,check=True,**kw)
try:
    for _ in range(30):
        try:
            with urllib.request.urlopen(url+'manifest.webmanifest',timeout=2) as r:
                assert json.load(r)['name']=='Wolves TV'
            break
        except OSError:time.sleep(.3)
    else:raise RuntimeError('Review player did not start')
    if mac:
        run('open','-a','Safari',url)
        if not witness.wait(45):
            raise RuntimeError('Safari did not render the player before Add to Dock')
        destination='platform=macOS'
    else:
        sys.path.insert(0, str(source.parent))
        from boot_web_simulator import boot_simulator
        udid = boot_simulator()
        # The test opens Safari via the host app's button. A second cold launch
        # here can hang before XCTest even starts on a hosted Intel simulator.
        print('Simulator is ready for the Home Screen installation test', flush=True)
        destination='platform=iOS Simulator,id='+udid
    with tempfile.TemporaryDirectory() as work:
        root=Path(work)
        for sub,name in [('Host','Host.swift'),('Tests','InstallTests.swift')]:
            (root/sub).mkdir()
            (root/sub/name).write_bytes((source/name).read_bytes())
        if not mac:
            (root/'Tests/IconLocator.swift').write_bytes((source/'IconLocator.swift').read_bytes())
            (root/'Tests/WolvesReference.png').write_bytes((temp/'qa-site/site/icons/Icon-192.png').read_bytes())
        spec={'name':'InstallCheck','options':{'bundleIdPrefix':'local.wolves','deploymentTarget':{platform:'14.0' if mac else '17.0'}},
            'settings':{'base':{'SWIFT_VERSION':'5.0','GENERATE_INFOPLIST_FILE':'YES','CODE_SIGN_IDENTITY':'-'}},
            'targets':{'Host':{'type':'application','platform':platform,'sources':['Host']},
              'InstallTests':{'type':'bundle.ui-testing','platform':platform,'sources':['Tests'],
                'dependencies':[{'target':'Host'}],'settings':{'base':{'TEST_TARGET_NAME':'Host'}}}},
            'schemes':{'InstallCheck':{'build':{'targets':{'Host':'all'}},'test':{'targets':['InstallTests']}}}}
        (root/'project.json').write_text(json.dumps(spec))
        run('xcodegen','generate','--spec','project.json',cwd=root)
        run('xcodebuild','test','-project','InstallCheck.xcodeproj','-scheme','InstallCheck','-destination',destination,
            '-parallel-testing-enabled','NO','-resultBundlePath',str(results/(platform+'.xcresult')),cwd=root,timeout=790)
        evidence = {'platform': platform, 'installed': True}
        if mac:
            apps = Path.home()/'Applications'
            deadline = time.monotonic()+45
            installed = None
            while time.monotonic() < deadline and installed is None:
                for bundle in apps.glob('*.app'):
                    info = bundle/'Contents/Info.plist'
                    if not info.is_file():
                        continue
                    detail = plistlib.loads(info.read_bytes())
                    if 'wolves tv' in (bundle.stem+' '+str(detail.get('CFBundleDisplayName',''))).lower():
                        installed = (bundle, detail)
                        break
                if installed is None:
                    time.sleep(1)
            if installed is None:
                raise RuntimeError('Add to Dock produced no Wolves TV app. Bundles found: '+str([p.name for p in apps.glob('*.app')]))
            bundle, detail = installed
            run('open','-a',str(bundle),url)
            bid = detail['CFBundleIdentifier']
            check = subprocess.run(['lsappinfo','find','bundleid='+bid],capture_output=True,text=True)
            for _ in range(15):
                if check.stdout.strip(): break
                time.sleep(1)
                check = subprocess.run(['lsappinfo','find','bundleid='+bid],capture_output=True,text=True)
            if not check.stdout.strip():
                raise RuntimeError('Installed web app did not register a running process')
            evidence.update(bundle=bundle.name, launched=True)
        else:
            if not witness.wait(25):
                raise RuntimeError('Home Screen icon did not open the review URL in standalone mode')
            evidence.update(home_icon_launched=True, standalone_page_loaded=True)
        (results/(platform+'.json')).write_text(json.dumps(evidence))
finally:
    if probe:
        probe.shutdown()
        probe.server_close()
        index.write_bytes(original)
    if mac:
        import signal
        os.killpg(server.pid,signal.SIGTERM)
    else:
        server.terminate()
    server.wait(timeout=5)
