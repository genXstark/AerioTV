"""Exercise an ephemeral web build in actual Safari using generated media only."""
import base64
import json
import mimetypes
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

site = Path(os.environ['RUNNER_TEMP']) / 'qa-site'
fixtures = Path('Scripts/Fixtures')
out = Path(os.environ['RUNNER_TEMP']) / 'safari-results'
out.mkdir(exist_ok=True)
results = {}
pictures = set()
started = time.monotonic()


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def send(self,data,kind):
        self.send_response(200)
        self.send_header('Content-Type',kind)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.end_headers()
        try: self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError): pass

    def do_GET(self):
        url=urlsplit(self.path)
        path=url.path.strip('/')
        if path=='player_api.php':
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
            import re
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
        elif path=='qa-driver.js':
            self.send(Path('Scripts/safari_fixture.js').read_bytes(),'application/javascript')
        else:
            file=(site/(path or 'index.html')).resolve()
            if not file.is_relative_to(site.resolve()) or not file.is_file():
                self.send_error(404);return
            data=file.read_bytes()
            if not path and 'check' in parse_qs(url.query):
                data=data.replace(b'</body>',b'<script defer src="/qa-driver.js"></script></body>')
            self.send(data,mimetypes.guess_type(file)[0] or 'application/octet-stream')

    def do_POST(self):
        value=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if self.path=='/qa/result' and value.get('platform') in ('mac','iphone'):
            results[value['platform']]=value
        elif self.path=='/qa/picture' and value in ('mac','iphone'):
            pictures.add(value)
        self.send(b'ok','text/plain')


server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
threading.Thread(target=server.serve_forever,daemon=True).start()
platform=sys.argv[1]
url=f'http://127.0.0.1:{server.server_port}/?check={platform}'
if platform=='mac':
    subprocess.run(['open','-a','Safari',url],check=True)
else:
    sim=['xcrun','simctl']
    devices=json.loads(subprocess.check_output(sim+['list','devices','available','-j']))['devices']
    device=next(d for runtime,group in reversed(list(devices.items())) if 'iOS' in runtime for d in group if 'iPhone' in d['name'])
    udid=device['udid']
    subprocess.run(sim+['bootstatus',udid,'-b'],check=True,timeout=800,stdout=subprocess.DEVNULL)
    subprocess.run(sim+['openurl',udid,url],check=True)
rec=None
limit=time.monotonic()+130
while platform not in results and time.monotonic()<limit:
    if platform in pictures:
        pictures.remove(platform)
        if platform=='iphone':
            subprocess.run(sim+['io',udid,'screenshot',str(out/'iphone.png')],check=True)
            rec=subprocess.Popen(sim+['io',udid,'recordVideo','--codec=h264',str(out/'iphone-demo.mp4')])
        else:
            subprocess.run(['/usr/sbin/screencapture','-x',str(out/'mac.png')],check=False)
    time.sleep(.25)
if rec:
    rec.send_signal(signal.SIGINT)
    rec.wait(timeout=20)
result=results.get(platform,dict(platform=platform,failed_stage='no result from Safari'))
print(json.dumps(result),flush=True)
(out/f'{platform}.json').write_text(json.dumps(result,indent=2))
server.shutdown()
sys.exit(int('failed_stage' in result))
