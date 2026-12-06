"""Exercise an ephemeral web build in Safari using its selected test sources."""
import base64
import gzip
import json
import mimetypes
import os
import re
import shutil
import signal
import secrets
import subprocess
import sys
import threading
import time
from qa_clock import ClockSignal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, unquote, urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
import ssl

review_build = Path(os.environ['RUNNER_TEMP']) / 'qa-site'
site = review_build / 'site'
sys.path.insert(0, str(review_build))
from serve import Handler as PlayerHandler
from local_media import StreamManager
fixtures = Path('Scripts/Fixtures')
out = Path(os.environ['RUNNER_TEMP']) / 'safari-results'
out.mkdir(exist_ok=True)
results = {}
pictures = set()
loaded = threading.Event()
safari_ready = threading.Event()
recorder_ready = threading.Event()
client = 'Safari'
started = time.monotonic()
clock = ClockSignal(Path(os.environ['RUNNER_TEMP'])/('clock-media-'+sys.argv[1]), with_audio=True) if '--clock' in sys.argv else None
clock_delivery = dict(manifests=0, segments=0, range_requests=0, missing=0)
relay_delivery = {}
original_delivery = {}
relay_metric_lock = threading.Lock()
provider=int(os.environ.get('QA_PROVIDER','0'))
access=None
reference_urls={}
token=secrets.token_urlsafe(32)


slot_state = {}
def viewer_slot_free():
    request = Request(access['base'] + '/player_api.php?' + query + '&_=' + str(time.time_ns()),
                      headers={'Cache-Control':'no-cache', 'Pragma':'no-cache'})
    slot_state.clear()
    try:
        with urlopen(request, timeout=6) as response:
            slot_state['http'] = response.status
            info = json.load(response)['user_info']
        slot_state['authorized'] = str(info.get('auth','1')) == '1'
        slot_state['account'] = str(info.get('status','unknown'))[:20]
        slot_state['active'] = int(info['active_cons'])
        slot_state['limit'] = int(info['max_connections'])
        return (slot_state['authorized'] and slot_state['account']=='Active'
                and slot_state['active'] < slot_state['limit'])
    except HTTPError as error:
        slot_state['http'] = error.code
    except URLError as error:
        slot_state['transport'] = type(error.reason).__name__
        if isinstance(error.reason, ssl.SSLCertVerificationError):
            slot_state['verify_code'] = error.reason.verify_code
    except (OSError, KeyError, ValueError, TypeError) as error:
        slot_state['transport'] = type(error).__name__
    return False


if provider:
    if provider in (3,4):
        from qa_trial_profiles import read_profiles, playback_cases
        access=read_profiles()[{3:'TREX',4:'DINO'}[provider]]
        host=urlsplit(access['base']).hostname
        cases=playback_cases(access)
        movie_id,episode_id=access['movie_id'],access['episode_id']
    else:
        host=('omegatv.live','racteam.cc')[provider-1]
        cases=json.loads(os.environ.pop('QA_CASES'))
        for case in cases:
            parts=urlsplit(case['url'])
            if case['live'] and parts.hostname==host:
                _,user,password,channel=parts.path.strip('/').split('/')
                access=dict(base=parts.scheme+'://'+parts.netloc,user=unquote(user),
                    password=unquote(password),channel=channel.split('.')[0])
                break
        if access is None: raise SystemExit('The selected service has no authorized live fixture')
        title, series, movie_id, series_id, episode_id = [
            ('Violent Night 2', 'The New Adventures of Lucky Luke', '616094', '22623', '616121'),
            ('Diary of a Wimpy Kid', 'Tulsa King', '362047', '181', '94034')
        ][provider-1]
        access.update(movie=title,series=series,movie_id=movie_id,series_id=series_id,episode_id=episode_id)
    query=urlencode({'username':access['user'],'password':access['password']})
    for attempt in range(30):
        if viewer_slot_free(): break
        if attempt >= 2 and (slot_state.get('http') in (401,403,451,461) or 'verify_code' in slot_state):
            break
        time.sleep(8)
    if not (slot_state.get('account') == 'Active' and slot_state.get('authorized') and
            slot_state.get('active',0) < slot_state.get('limit',0)):
        result = {'platform':sys.argv[1], 'provider':provider, 'failed_stage':'open provider account', 'provider_response':dict(slot_state)}
        (out/(sys.argv[1]+f'-provider-{provider}.json')).write_text(json.dumps(result,indent=2))
        raise SystemExit(json.dumps(result))
    selected={('live',access['channel']):'live',('movie',movie_id):'movie',('series',episode_id):'episode'}
    for case in cases:
        parts=urlsplit(case['url'])
        path=parts.path.strip('/').split('/')
        if (parts.hostname!=host or len(path)!=4 or unquote(path[1])!=access['user']
                or unquote(path[2])!=access['password']):
            continue
        kind=selected.get((path[0],path[3].split('.')[0]))
        if kind:
            reference_urls[kind]=parts._replace(path=parts.path.rsplit('.',1)[0]+'.m3u8').geturl() if kind=='live' else case['url']


def source_control(kind):
    """Decode six seconds independently after Safari releases its one viewer slot."""
    url=reference_urls.get(kind)
    if not url:
        return {'status':'no matching fixture'}
    for _ in range(8):
        if viewer_slot_free():
            break
        time.sleep(2)
    else:
        return {'status':'slot occupied'}
    start=time.monotonic()
    try:
        probe=subprocess.run(['ffmpeg','-nostdin','-loglevel','error','-rw_timeout','7000000','-i',url,
            '-map','0:v:0','-an','-t','6','-vf','fps=2,scale=32:18','-pix_fmt','gray','-f','rawvideo','pipe:1'],
            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=20)
        raw=probe.stdout
        status='completed' if probe.returncode==0 else 'decoder error'
    except subprocess.TimeoutExpired as error:
        raw=error.stdout or b''
        status='timeout'
    size=32*18
    frames=[raw[i:i+size] for i in range(0,len(raw)-size+1,size)]
    return {'status':status,'frames':len(frames),'distinct_frames':len(set(frames)),
            'elapsed_ms':round(1000*(time.monotonic()-start))}


class Handler(PlayerHandler):
    def log_message(self,*args):
        pass

    def send(self,data,kind):
        self.reply(200,data,kind)

    def send_response(self, code, message=None):
        observed = getattr(self, 'original_request', None)
        if observed:
            resource, begin = observed
            with relay_metric_lock:
                row = original_delivery.setdefault(resource, dict(requests=0, ranges=0, status={}, max_header_ms=0))
                row['requests'] += 1
                row['ranges'] += int(bool(self.headers.get('Range')))
                row['status'][str(code)] = row['status'].get(str(code), 0) + 1
                row['max_header_ms'] = max(row['max_header_ms'], round((time.monotonic()-begin)*1000))
        super().send_response(code, message)

    def reply(self, status, data=b"", mime="text/plain", extra=None):
        request = getattr(self, 'media_request', None)
        if request is not None:
            kind, playlist, begin = request
            with relay_metric_lock:
                row = relay_delivery.setdefault(kind, dict(manifests=0, segments=0, segment_bytes=0,
                    errors=0, first_playlist_segments=None, first_playlist_wait_ms=None))
                if status >= 400:
                    row['errors'] += 1
                elif playlist:
                    row['manifests'] += 1
                    if row['first_playlist_segments'] is None:
                        row['first_playlist_segments'] = data.count(b'#EXTINF:')
                        row['first_playlist_wait_ms'] = round((time.monotonic()-begin)*1000)
                elif self.command == 'GET':
                    row['segments'] += 1
                    row['segment_bytes'] += len(data)
        super().reply(status, data, mime, extra)

    def do_GET(self):
        self.media_request = None
        self.original_request = None
        if self.path.startswith('/_local/'):
            original = re.fullmatch(r'/_local/media/[\w-]{32}/(original\.mp4|provider\.m3u8|part-[a-f0-9]{32})',urlsplit(self.path).path)
            if provider and original:
                self.original_request = ('provider segment' if original[1].startswith('part-') else original[1], time.monotonic())
            match = re.fullmatch(r'/_local/media/([\w-]{32})/(stream\.m3u8|s\d+\.ts)',urlsplit(self.path).path)
            if provider and match:
                with self.server.media.lock:
                    stream = self.server.media.streams.get(match[1])
                    if stream and isinstance(stream.url, str):
                        kind = urlsplit(stream.url).path.strip('/').split('/')[0]
                        if kind in ('live','movie','series'):
                            self.media_request = kind, match[2]=='stream.m3u8', time.monotonic()
            return super().do_GET()
        url=urlsplit(self.path)
        path=url.path.strip('/')
        if '--metadata' in sys.argv and path=='metadata/xmltv.php':
            start=time.strftime('%Y%m%d%H%M%S +0000',time.gmtime(time.time()-900))
            future=time.strftime('%Y%m%d%H%M%S +0000',time.gmtime(time.time()+3600))
            xml=f'<tv><channel id="signal"><display-name>Metadata station</display-name></channel><programme channel="signal" start="{start}" stop="{future}"><title>Current test bulletin</title></programme></tv>'
            self.send(gzip.compress(xml.encode()),'application/gzip')
        elif '--metadata' in sys.argv and path=='metadata/player_api.php':
            action=parse_qs(url.query).get('action',[''])[0]
            payload={'get_live_streams':[dict(name='Metadata station',stream_id=1,epg_channel_id='SIGNAL')],
                'get_short_epg':{'epg_listings':[]},'get_simple_data_table':{'epg_listings':[]},
                'get_vod_streams':[dict(name='Metadata movie',stream_id=12,stream_icon='/missing-cover.webp')],
                'get_series':[dict(name='Metadata series',series_id=14)],
                'get_vod_info':{'info':{'movie_image':'/cinema/spring.webp'}},
                'get_series_info':{'info':{'cover':'/cinema/charge.webp'},'episodes':{}}}
            self.send(json.dumps(payload.get(action,[])).encode(),'application/json')
        elif path == 'qa/safari-ready':
            safari_ready.set()
            self.send(b'<!doctype html><title>Wolves TV</title>', 'text/html')
        elif path=='qa/recorder-ready':
            recorder_ready.wait(90)
            self.send(b'ok','text/plain')
        elif clock and path in ('qa/time','qa/held'):
            self.send(str(time.time_ns()//1_000_000 if path=='qa/time' else clock.held).encode(),'text/plain')
        elif clock and path=='clock.m3u':
            self.send(b'#EXTM3U\n#EXTINF:-1,Local latency signal\n/clock-media/clock.m3u8\n','text/plain')
        elif clock and path.startswith('clock-media/'):
            media=clock.folder/Path(path).name
            if media.suffix=='.ts' and clock.resume>time.monotonic():
                clock.held+=1
                time.sleep(max(0,clock.resume-time.monotonic()))
            try: data=media.read_bytes()
            except FileNotFoundError:
                clock_delivery['missing']+=1
                self.reply(404)
                return
            if media.suffix=='.ts':
                if self.command=='GET': clock_delivery['segments']+=1
                if self.headers.get('Range'): clock_delivery['range_requests']+=1
                self.reply_media(data,'video/mp2t')
            else:
                clock_delivery['manifests']+=1
                count = data.count(b'#EXTINF:')
                sequence = re.search(rb'#EXT-X-MEDIA-SEQUENCE:(\d+)', data)
                clock_delivery.setdefault('first_window_segments', count)
                clock_delivery['last_window_segments'] = count
                if sequence:
                    number = int(sequence[1])
                    clock_delivery.setdefault('first_sequence', number)
                    clock_delivery['last_sequence'] = number
                self.send(data,'application/vnd.apple.mpegurl')
        elif path=='player_api.php':
            action=parse_qs(url.query).get('action',[''])[0]
            now=int(time.time())
            payload={
                'get_live_streams':[dict(name=name,stream_id=i) for i,name in enumerate(['North test signal','South test signal'],1)],
                'get_short_epg':{'epg_listings':[dict(title=base64.b64encode(b'Test programme').decode(),start_timestamp=now-100,stop_timestamp=now+1600)]},
                'get_vod_streams':[dict(name='Fixture movie',stream_id=1,container_extension='mp4')],
                'get_series':[dict(name='Fixture series',series_id=2)],
                'get_series_info':{'episodes':{'1':[dict(title='Fixture episode',season=1,episode_num=1,id=3,container_extension='mp4')]}}
            }
            self.send(json.dumps(payload.get(action,{})).encode(),'application/json')
        elif path.startswith('live/') and path.endswith('.m3u8'):
            seq=int((time.monotonic()-started)/2)
            lines=['#EXTM3U','#EXT-X-VERSION:3','#EXT-X-TARGETDURATION:2',f'#EXT-X-MEDIA-SEQUENCE:{seq}',f'#EXT-X-DISCONTINUITY-SEQUENCE:{seq//12}']
            for i in range(seq,seq+6):
                if i and i%12==0: lines.append('#EXT-X-DISCONTINUITY')
                lines.extend(['#EXTINF:2.0,',f'/segment/{i%12}.ts'])
            self.send(('\n'.join(lines)+'\n').encode(),'application/vnd.apple.mpegurl')
        elif path.startswith('segment/') and path.split('/')[-1] in {f'{i}.ts' for i in range(12)}:
            self.send((fixtures/'hls'/Path(path).name).read_bytes(),'video/mp2t')
        elif path in ('movie/sample/sample/1.mp4','series/sample/sample/3.mp4'):
            data=(fixtures/'motion.mp4').read_bytes()
            match=re.fullmatch(r'bytes=(\d+)-(\d*)',self.headers.get('Range',''))
            if not match:
                self.send(data,'video/mp4')
                return
            a=int(match[1]); b=min(len(data)-1,int(match[2]) if match[2] else len(data)-1)
            self.send_response(206);self.send_header('Content-Type','video/mp4')
            self.send_header('Content-Range',f'bytes {a}-{b}/{len(data)}');self.send_header('Accept-Ranges','bytes')
            self.send_header('Content-Length',str(b-a+1));self.end_headers()
            try: self.wfile.write(data[a:b+1])
            except (BrokenPipeError,ConnectionResetError): pass
        elif path.startswith('demo/') or (path.startswith('cinema/') and path.endswith('.mp4')):
            super().do_GET()
        elif path=='qa-driver.js':
            driver='safari_metadata.js' if '--metadata' in sys.argv else 'safari_dashboard.js' if '--dashboard' in sys.argv else 'safari_provider.js' if provider else 'safari_clock.js' if clock else 'safari_fixture.js'
            self.send((Path('Scripts')/driver).read_bytes(),'application/javascript')
        else:
            file=(site/(path or 'index.html')).resolve()
            if not file.is_relative_to(site.resolve()) or not file.is_file():
                self.send_error(404);return
            data=file.read_bytes()
            if not path and 'check' in parse_qs(url.query):
                loaded.set()
                data=data.replace(b'</body>',b'<script defer src="/qa-driver.js"></script></body>')
            self.send(data,mimetypes.guess_type(file)[0] or 'application/octet-stream')

    def do_POST(self):
        if self.path.startswith('/_local/'):
            return super().do_POST()
        if self.path=='/qa/access':
            match=self.rfile.read(min(256,int(self.headers.get('Content-Length',0)))).decode()
            if not access or not secrets.compare_digest(match,token) or self.headers.get('Origin')!=f'http://127.0.0.1:{server.server_port}':
                self.send_error(403);return
            payload=access
            self.send(json.dumps(payload).encode(),'application/json')
            return
        if clock and self.path=='/qa/outage':
            clock.resume=time.monotonic()+8
            self.send(str(time.time_ns()//1_000_000+8000).encode(),'text/plain')
            return
        value=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if self.path=='/qa/result' and value.get('platform') in ('mac','iphone'):
            results[value['platform']]=value
        elif self.path=='/qa/picture' and value in ('mac','iphone'):
            pictures.add(value)
        self.send(b'ok','text/plain')


server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
server.media=StreamManager(fixtures/'motion.mp4')
threading.Thread(target=server.serve_forever,daemon=True).start()
platform=sys.argv[1]
if clock:
    deadline=time.monotonic()+45
    while (len(list(clock.folder.glob('part*.ts')))<7 or not (clock.folder/'clock.m3u8').exists()) and time.monotonic()<deadline:
        if clock.proc.poll() is not None: raise RuntimeError('Timestamp encoder failed')
        time.sleep(.2)
    if not (clock.folder/'clock.m3u8').exists():raise RuntimeError('Timestamp playlist did not start')
url=f'http://127.0.0.1:{server.server_port}/?check={platform}'
if provider: url+='#'+token
elif '--dashboard' in sys.argv: url+='#demo'
if platform=='mac':
    subprocess.run(['open','-a','Safari',url],check=True)
else:
    sim=['xcrun','simctl']
    from boot_web_simulator import boot_simulator
    udid=os.environ.get('QA_SIMULATOR_UDID') or boot_simulator()
    # Exercise the browser and loopback network on a neutral page before opening
    # a review page. A cold SpringBoard can acknowledge openurl before Safari
    # is able to reach the host, including on the offline catalogue demo.
    if provider or '--dashboard' in sys.argv or '--metadata' in sys.argv:
        for attempt, wait in enumerate((30, 60, 90)):
            if attempt == 2:
                subprocess.run(sim + ['shutdown', udid], check=True, timeout=90,
                               stdout=subprocess.DEVNULL)
                udid = boot_simulator()
            probe = f'http://127.0.0.1:{server.server_port}/qa/safari-ready?attempt={attempt}'
            opener = subprocess.Popen(sim + ['openurl', udid, probe],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                if safari_ready.wait(wait):
                    break
            finally:
                if opener.poll() is None:
                    opener.kill()
                opener.wait(timeout=10)
        else:
            raise RuntimeError('iPhone Safari could not reach the empty loopback readiness page')
    print('Simulator booted; opening the page in Safari',flush=True)
    # openurl brings Safari to the foreground itself. A separate synchronous
    # launch can hang on cold simulators before openurl has a chance to run.
    # Cold simulator boot and Safari's first launch are outside the actual playback measurement.
    for launch_budget in (60, 90):
        opener=subprocess.Popen(sim+['openurl',udid,url],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            if loaded.wait(launch_budget): break
        finally:
            if opener.poll() is None:
                opener.kill()
                opener.wait(timeout=10)
        try: subprocess.run(sim+['terminate',udid,'com.apple.mobilesafari'],capture_output=True,timeout=15)
        except subprocess.TimeoutExpired: pass
    else:
        raise RuntimeError('Mobile Safari did not open the local QA page on the booted iPhone simulator')
# Record the simulator's actual picture. Periodic stills avoid interference between
# simctl's screen recorder and WebKit frame callbacks on the shared Intel runner.
capture_stop=threading.Event()
capture_dir=Path(os.environ['RUNNER_TEMP'])/('web-capture-'+platform)
capture_times=[]
def capture():
    capture_dir.mkdir(exist_ok=True)
    while not capture_stop.is_set():
        frame=capture_dir/f'frame-{len(capture_times):04}.png'
        try:
            cmd=sim+['io',udid,'screenshot',str(frame)] if platform=='iphone' else ['/usr/sbin/screencapture','-x',str(frame)]
            proc=subprocess.run(cmd,capture_output=True,timeout=18)
            if proc.returncode==0 and frame.is_file():
                capture_times.append((time.monotonic(),frame))
        except subprocess.TimeoutExpired:
            pass
        capture_stop.wait(1)
capture_thread=None
desktop_recorder=None
record_review='--capture' in sys.argv and not provider and not clock
if record_review and platform=='mac':
    device=None
    try:
        listed=subprocess.run(['ffmpeg','-hide_banner','-f','avfoundation','-list_devices','true','-i',''],
                              capture_output=True,text=True,timeout=12)
        device=re.search(r'\[(\d+)\] Capture screen 0',listed.stderr)
    except subprocess.TimeoutExpired:
        pass
    if device:
        desktop_recorder=subprocess.Popen(['ffmpeg','-loglevel','error','-y','-f','avfoundation','-framerate','15',
            '-i',device[1]+':none','-vf',"scale='min(1280,iw)':-2",'-an','-pix_fmt','yuv420p',
            '-c:v','libx264','-threads','2','-preset','ultrafast','-movflags','+faststart',str(out/'mac-safari.mp4')],
            stdin=subprocess.PIPE,stdout=subprocess.DEVNULL)
if record_review:
    capture_thread=threading.Thread(target=capture,daemon=True)
    capture_thread.start()
recorder_ready.set()
print('Waiting for playback measurements from '+client,flush=True)
limit=time.monotonic()+(210 if provider else 165 if clock else 130)
while platform not in results and time.monotonic()<limit:
    if platform in pictures and '--capture' in sys.argv:
        pictures.remove(platform)
        if platform=='iphone':
            subprocess.run(sim+['io',udid,'screenshot',str(out/'iphone.png')],check=True)
        else:
            subprocess.run(['/usr/sbin/screencapture','-x',str(out/'mac.png')],check=False)
    time.sleep(.25)
result=results.get(platform,dict(platform=platform,failed_stage='no result from Safari'))
result['client']=client
if clock:
    clock_delivery['encoder_running'] = clock.proc.poll() is None
    result['clock_transport'] = clock_delivery
if provider:
    result['provider']=provider
    with relay_metric_lock:
        result['relay_delivery']={kind:values.copy() for kind,values in relay_delivery.items()}
        result['original_delivery']={kind:values.copy() for kind,values in original_delivery.items()}
print(json.dumps(result),flush=True)
if desktop_recorder:
    try:
        desktop_recorder.communicate(b'q\n',timeout=15)
    except subprocess.TimeoutExpired:
        desktop_recorder.kill()
        desktop_recorder.wait()
    movie=out/'mac-safari.mp4'
    if movie.exists() and (desktop_recorder.returncode or movie.stat().st_size<30000):
        movie.unlink()
if capture_thread:
    capture_stop.set()
    capture_thread.join(20)
    print('Captured review screenshots:', len(capture_times), flush=True)
    if len(capture_times)>=3 and not (platform=='mac' and (out/'mac-safari.mp4').exists()):
        concat=capture_dir/'frames.txt'
        timeline=[]
        for (a,frame),(b,_) in zip(capture_times,capture_times[1:]):
            timeline.extend([f"file '{frame.name}'",f"duration {b-a:.3f}"])
        timeline.append(f"file '{capture_times[-1][1].name}'")
        concat.write_text('\n'.join(timeline)+'\n')
        subprocess.run(['ffmpeg','-v','error','-y','-f','concat','-safe','0','-i',str(concat),
            '-vf',('scale=360:-2' if platform=='iphone' else "scale='min(1280,iw)':-2"),
            '-pix_fmt','yuv420p','-c:v','libx264','-movflags','+faststart',
            str(out/(platform+'-sampled-walkthrough.mp4'))],check=True)
if record_review and not any((out/name).is_file() for name in (platform+'-sampled-walkthrough.mp4',platform+'-safari.mp4')):
    result['failed_stage']='record the generated demo'
for key in list(server.media.streams):
    server.media.close(key)
server.shutdown()
if clock: clock.close()
if provider:
    failed={s['kind'] for s in result.get('samples',[]) if s.get('failed')}
    result['failed_source_controls']={kind:source_control(kind) for kind in ('live','movie','episode') if kind in failed}
    print('Independent playback controls:',json.dumps(result['failed_source_controls']),flush=True)
(out/(platform+(f'-provider-{provider}' if provider else '-clock' if clock else '')+'.json')).write_text(json.dumps(result,indent=2))
sys.exit(int('failed_stage' in result))
