"""Use Apple's desktop and mobile UI test runners to install the real web player."""
import json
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
        destination='platform=macOS'
    else:
        groups=json.loads(subprocess.check_output(['xcrun','simctl','list','devices','available','-j']))['devices']
        udid=next(d['udid'] for rt,group in reversed(list(groups.items())) if 'iOS' in rt for d in group if 'iPhone' in d['name'])
        run('xcrun','simctl','bootstatus',udid,'-b',timeout=680,stdout=subprocess.DEVNULL)
        run('xcrun','simctl','openurl',udid,url,timeout=80)
        destination='platform=iOS Simulator,id='+udid
    with tempfile.TemporaryDirectory() as work:
        root=Path(work)
        for sub,name in [('Host','Host.swift'),('Tests','InstallTests.swift')]:
            (root/sub).mkdir()
            (root/sub/name).write_bytes((source/name).read_bytes())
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
        (results/(platform+'.json')).write_text(json.dumps({'platform':platform,'installed':True}))
finally:
    server.terminate()
    server.wait(timeout=5)
