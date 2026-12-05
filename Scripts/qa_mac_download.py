import json,os,signal,sys,subprocess,time
from pathlib import Path
from urllib.request import urlopen,Request
root=Path(sys.argv[1])
launcher=root/'Wolves TV'/'Start Wolves TV.command'
assert os.access(launcher,os.X_OK), 'Launcher is not executable after extraction'
app=subprocess.Popen([str(launcher)],cwd=root,stdout=subprocess.DEVNULL,start_new_session=True)
base='http://127.0.0.1:8787'
try:
 end=time.monotonic()+30
 while True:
  if app.poll() is not None:raise RuntimeError('The launcher exited before serving the player')
  try:
   with urlopen(base+'/_local/player.json',timeout=2) as r:
    assert json.load(r)['demo']
   break
  except OSError:
   if time.monotonic()>end:raise
   time.sleep(.3)
 for path in ('/','/manifest.webmanifest'):
  with urlopen(base+path,timeout=4) as r:assert r.status==200
 api='/demo/player_api.php?username=demo&password=demo&action='
 for action in ('get_live_streams','get_vod_streams','get_series','get_short_epg&stream_id=1'):
  with urlopen(base+api+action,timeout=4) as r:assert json.load(r)
 for channel in (1,2):
  with urlopen(base+f'/demo/live/demo/demo/{channel}.m3u8') as r:
   segment=next(s for s in r.read().decode().splitlines() if s.startswith('/demo/'))
  with urlopen(base+segment) as r:assert r.read(1)==b'G'
 for kind in ('movie','series'):
  with urlopen(Request(base+f'/demo/{kind}/demo/demo/1.mp4',headers={'Range':'bytes=8-39'})) as r:
   assert r.status==206 and len(r.read())==32
 print('Mac archive launched. Two live feeds, guide, films, episodes and byte ranges passed.')
finally:
 if app.poll() is None:os.killpg(app.pid,signal.SIGTERM)
 try:app.wait(timeout=8)
 except subprocess.TimeoutExpired:os.killpg(app.pid,signal.SIGKILL)
