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
class CatalogueServer(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path != '/groups.m3u':
            return super().do_GET()
        content = ['#EXTM3U']
        for group, channel in [('Local news','Test newsroom'),('Sports','Test stadium')]:
            content.extend([f'#EXTINF:-1 group-title="{group}",{channel}', f'http://127.0.0.1:{self.server.server_port}/{group[:2]}.ts'])
        playlist = ('\n'.join(content)+'\n').encode()
        self.send_response(200)
        self.send_header('Content-Type','application/x-mpegurl')
        self.send_header('Content-Length',str(len(playlist)))
        self.end_headers()
        self.wfile.write(playlist)

server = ThreadingHTTPServer(('127.0.0.1', 0), partial(CatalogueServer, directory=str(media)))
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
        server_id = '141340AB-C9AE-40A2-9827-0388A0A0BC03'
        item_id = kind + str(film['id'])
        poster = origin + '/' + film['slug'] + '.webp'
        name = 'Science Fiction' if film['slug'] in ('charge', 'tears-of-steel') else 'Animation'
        detail = dict(id=item_id, name=label, posterURL=poster, rating='8', plot='', genre='',
                      releaseDate=str(film['year']), cast='', director='', categoryID=name, categoryName=name,
                      serverID=server_id, tmdbID='', youtubeTrailer='', country='')
        if kind == 'movie':
            detail.update(duration='', imdbID='', containerExtension='mp4', dispatcharrUUID='')
        else:
            detail.update(seasons=[], episodeCount=0)
        items.append(dict(id=item_id, name=label, posterURL=poster, rating='8', releaseYear=str(film['year']),
                          type={kind:{}}, serverID=server_id, **{kind:detail}))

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
    title = 'Movie categories' if screen == 'movies' else 'Series categories'
    def tap(flag, value):
        subprocess.run(['axe', 'tap', flag, value, '--udid', udid], check=True, timeout=45)
        time.sleep(.7)
    tap('--id', 'vod-categories')
    tree = subprocess.check_output(['axe', 'describe-ui', '--udid', udid], text=True, timeout=45)
    assert title in tree and 'Science Fiction' in tree and 'Animation' in tree, 'Provider groups missing from category picker'
    sim('io', udid, 'screenshot', str(proof/(screen+'-categories.png')), stderr=subprocess.DEVNULL)
    tap('--label', 'Science Fiction')
    narrowed = proof/(screen+'-filtered.png')
    until = time.monotonic()+28
    while time.monotonic()<until:
        tree = subprocess.check_output(['axe','describe-ui','--udid',udid],text=True,timeout=25)
        selected = {film['name'] for film in films if film['name'] in tree}
        if selected == {'Charge','Tears of Steel'}: break
        time.sleep(.5)
    (proof/(screen+'-filtered-accessibility.json')).write_text(tree)
    assert selected == {'Charge','Tears of Steel'}, selected
    sim('io', udid, 'screenshot', str(narrowed), stderr=subprocess.DEVNULL)
    # Negative template matching can mistake the dark screen for a dark poster.
    # The accessibility tree gives the actual visible titles. Independently verify their artwork.
    matched = {name for name,score,_ in locate(narrowed) if score>.76}
    assert selected.issubset(matched), matched
    tap('--id', 'vod-categories')
    tap('--label', 'All titles')
    until = time.monotonic()+24
    while time.monotonic()<until:
        sim('io', udid, 'screenshot', str(file), stderr=subprocess.DEVNULL)
        restored = locate(file)
        tree = subprocess.check_output(['axe','describe-ui','--udid',udid],text=True,timeout=25)
        if len(restored)>=5 and all(film['name'] in tree for film in films): break
        time.sleep(.5)
    assert len(restored)>=5 and all(film['name'] in tree for film in films), 'Clearing the filter did not restore the library'
    report.setdefault('categories', {})[screen] = dict(label=title, choices=2, filtered=sorted(selected), restored=len(restored))
    (proof/'geometry.json').write_text(json.dumps(report,indent=2))
env=dict(os.environ, SIMCTL_CHILD_PLAYER_QA_CATALOGUE='live', SIMCTL_CHILD_PLAYER_QA_PLAYLIST=origin+'/groups.m3u')
sim('launch','--terminate-running-process',udid,bundle,env=env)
def live_state(contains, excludes=()):
    deadline = time.monotonic()+35
    tree = ''
    while time.monotonic()<deadline:
        tree = subprocess.check_output(['axe','describe-ui','--udid',udid],text=True,timeout=25)
        if all(label in tree for label in contains) and not any(label in tree for label in excludes):return
        time.sleep(.6)
    sim('io',udid,'screenshot',str(proof/'live-at-failure.png'),stderr=subprocess.DEVNULL)
    (proof/'live-accessibility.json').write_text(tree)
    raise AssertionError('Expected live category or channel was missing')
live_state(['Channel categories'])
tap('--label','Channel categories')
live_state(['channel-category-Local news','channel-category-Sports'])
sim('io',udid,'screenshot',str(proof/'channel-categories.png'),stderr=subprocess.DEVNULL)
tap('--id','channel-category-Sports')
live_state(['Test stadium'],['Test newsroom'])
tap('--label','Channel categories')
tap('--id','channel-category-Local news')
live_state(['Test newsroom'],['Test stadium'])
report['categories']['live']=dict(label='Channel categories',choices=2,filtered=['Sports','Local news'])
(proof/'geometry.json').write_text(json.dumps(report,indent=2))
server.shutdown()
