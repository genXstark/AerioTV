"""Measure the first real poster on the native Movies and Series screens of an iPhone simulator."""
import json
import os
import plistlib
import subprocess
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2

root = Path(os.environ['RUNNER_TEMP'])
proof = root / 'catalogue-proof'
proof.mkdir(exist_ok=True)
media = Path(os.environ['WOLVES_TEST_POSTERS'])
films = json.loads((media / 'films.json').read_text())
server = ThreadingHTTPServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(media)))
threading.Thread(target=server.serve_forever, daemon=True).start()
origin = 'http://127.0.0.1:' + str(server.server_port)

def sim(*args, **kwargs):
    return subprocess.check_output(['xcrun', 'simctl', *args], text=True, **kwargs).strip()

devices = json.loads(sim('list','devices','available','-j'))['devices']
device = next(d for rt, entries in reversed(list(devices.items())) if 'iOS' in rt for d in entries if 'iPhone' in d['name'])
udid = device['udid']
if device['state'] != 'Booted':
    sim('boot', udid)
sim('bootstatus', udid, '-b')
app = next((root / 'aerio/Build/Products/Debug-iphonesimulator').glob('*.app'))
bundle = plistlib.loads((app / 'Info.plist').read_bytes())['CFBundleIdentifier']
sim('install', udid, str(app))
tmp = Path(sim('get_app_container',udid,bundle,'data')) / 'tmp'
items = []
for kind in ['movie','series']:
    for film in films:
        label = film['name'] + (' Studio' if kind == 'series' else '')
        items.append(dict(id=kind + str(film['id']),name=label,posterURL=origin+'/'+film['slug']+'.webp',
                          rating='8',releaseYear=str(film['year']),type={kind:{}},
                          serverID='141340AB-C9AE-40A2-9827-0388A0A0BC03'))

def locate(file):
    image = cv2.imread(str(file),cv2.IMREAD_GRAYSCALE)
    h,w = image.shape
    scale=450/w
    scan=cv2.resize(image,(450,round(h*scale)),interpolation=cv2.INTER_AREA)
    matches=[]
    for film in films:
        art=cv2.imread(str(media/(film['slug']+'.webp')),cv2.IMREAD_GRAYSCALE)
        # The native grid scales and crops posters centrally. Compare the inner half.
        best=(0,0)
        for width in range(83,226,3):
            height=round(width*art.shape[0]/art.shape[1])
            part=cv2.resize(art,(width,height),interpolation=cv2.INTER_AREA)
            x,y=width//4,height//4
            score=cv2.matchTemplate(scan,part[y:height-y,x:width-x],cv2.TM_CCOEFF_NORMED)
            _,value,_,(_,row)=cv2.minMaxLoc(score)
            if value>best[0]:best=(value,max(0,row-y))
        if best[0]>.63:matches.append((film['name'],round(best[0],3),round(best[1]/scan.shape[0],3)))
    return sorted(matches,key=lambda v:v[2])

report={'simulator':device['name'],'screens':{}}
for screen in ['movies','series']:
    env=dict(os.environ, SIMCTL_CHILD_PLAYER_QA_CATALOGUE=screen,
             SIMCTL_CHILD_PLAYER_QA_CATALOGUE_ITEMS=json.dumps(items))
    status=tmp/'qa-catalogue-loaded'
    status.unlink(missing_ok=True)
    sim('launch','--terminate-running-process',udid,bundle,env=env)
    for _ in range(50):
        if status.exists(): break
        time.sleep(.25)
    assert status.exists() and status.read_text()=='ready',status.read_text() if status.exists() else 'Fixture did not load'
    file=proof/(screen+'.png')
    deadline=time.monotonic()+65
    while time.monotonic()<deadline:
        time.sleep(2)
        sim('io',udid,'screenshot',str(file),stderr=subprocess.DEVNULL)
        found=locate(file)
        if len(found)>=2:break
    report['screens'][screen]=found
    (proof/'geometry.json').write_text(json.dumps(report,indent=2))
    print(screen,found,flush=True)
    assert len(found)>=2 and found[0][2]<.39,'Expected two real posters and first row above 39% of the screen'
server.shutdown()
