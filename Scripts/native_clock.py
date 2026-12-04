"""Measure the encoder's wall clock on the actual iPhone simulator display."""
from functools import partial, reduce
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from operator import xor
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import threading
import time

from qa_clock import ClockSignal


def timestamp(pixels, width, now):
    """Recover the fixture's 64-bit barcode inside a letterboxed or full-screen picture."""
    height = len(pixels) // width
    for y in sorted(range(8, height - 8, 7), key=lambda n: abs(n - height / 2)):
        row = pixels[y * width:(y + 1) * width]
        transitions = [x for x in range(1, width) if (row[x] > 128) != (row[x - 1] > 128)]
        for i in range(len(transitions) - 4):
            start, end1, start2, end2 = transitions[i:i + 4]
            if row[start] <= 128 or start > width // 3:
                continue
            mean = (end2 - start) / 4
            if mean < 2 or abs(end1 - start - mean) > 1 or abs(start2 - end1 - mean) > 1:
                continue
            for hundredths in range(int(100 * mean) - 22, int(100 * mean) + 23):
                cell = hundredths / 100
                if start + 63.5 * cell >= width:
                    continue
                def read_byte(n):
                    value = 0
                    for bit in range(n * 8, n * 8 + 8):
                        value = (value << 1) | (row[int(start + (bit + 0.5) * cell)] > 128)
                    return value
                if read_byte(0) != 180 or read_byte(1) != (now >> 40):
                    continue
                data = bytes(read_byte(n) for n in range(1, 7))
                stamp = int.from_bytes(data, 'big')
                if 0 <= now - stamp < 120000 and reduce(xor, data) == read_byte(7):
                    return stamp
    return None


def measure(sim, udid, launch, bundle):
    temp = Path(os.environ['RUNNER_TEMP'])
    out = temp / 'native-demo'
    out.mkdir(exist_ok=True)
    clock = ClockSignal(temp / 'native-clock-hls')

    class Media(SimpleHTTPRequestHandler):
        def do_GET(self):
            if re.fullmatch(r'/part\d+\.ts', self.path):
                delay = clock.resume - time.monotonic()
                if delay > 0:
                    clock.held += 1
                    time.sleep(delay)
            super().do_GET()

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), partial(Media, directory=str(clock.folder)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    readings = []
    released = fresh = None
    first = previous = None
    launched = False
    try:
        manifest = clock.folder / 'clock.m3u8'
        limit = time.monotonic() + 75
        while time.monotonic() < limit:
            if clock.proc.poll() is not None:
                raise RuntimeError(f'The timestamp encoder exited with status {clock.proc.returncode}')
            try:
                complete = manifest.read_text().count('#EXTINF:')
            except (FileNotFoundError, PermissionError):
                complete = 0
            if complete >= 4:
                break
            time.sleep(.2)
        else:
            count = len(list(clock.folder.glob('*.ts')))
            raise RuntimeError(f'The source did not publish four complete segments; {count} segment files exist')
        started = time.monotonic()
        launch(STREAM=f'http://127.0.0.1:{server.server_port}/clock.m3u8', LIVE='1')
        launched = True
        limit = time.monotonic() + 160
        while time.monotonic() < limit:
            frame = temp / 'native-clock-screen.png'
            begin = time.time_ns() // 1_000_000
            sim('io', udid, 'screenshot', str(frame), quiet=True)
            end = time.time_ns() // 1_000_000
            pixels = subprocess.check_output(['ffmpeg','-v','error','-i',str(frame),'-vf','scale=480:-2',
                                              '-frames:v','1','-f','rawvideo','-pix_fmt','gray','pipe:1'])
            stamp = timestamp(pixels, 480, end)
            if stamp is not None and stamp != previous:
                previous = stamp
                if first is None:
                    first = round(1000 * (time.monotonic() - started))
                    shutil.copyfile(frame, out / 'native-clock.png')
                if released is None:
                    readings.append((max(0, begin - stamp), end - stamp))
                    if len(readings) == 12:
                        clock.resume = time.monotonic() + 8
                        released = time.time_ns() // 1_000_000 + 8000
                elif stamp >= released:
                    fresh = end - released
                    break
            time.sleep(.3)
        result = dict(client='Aerio native MPV on iPhone Simulator', baseline_samples=len(readings),
                      first_decoded_screenshot_ms=first, held_requests=clock.held, outage_seconds=8,
                      first_post_outage_source_picture_ms=fresh)
        if readings:
            result.update(median_lower_ms=statistics.median(r[0] for r in readings),
                          median_upper_ms=statistics.median(r[1] for r in readings))
        if first is None and frame.is_file():
            shutil.copyfile(frame, out / 'last-generated-picture.png')
        (out / 'native-clock.json').write_text(json.dumps(result, indent=2))
        print(json.dumps(result), flush=True)
        if len(readings) < 12 or not clock.held or fresh is None:
            raise RuntimeError('Insufficient native picture or recovery evidence')
    finally:
        if launched:
            subprocess.run(['xcrun','simctl','terminate',udid,bundle],capture_output=True)
        server.shutdown()
        server.server_close()
        clock.close()
