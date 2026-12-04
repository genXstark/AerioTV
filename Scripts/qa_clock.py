"""Local wall-clock signal encoder for Safari playback measurements."""
import functools
import operator
from pathlib import Path
import subprocess
import threading
import time


class ClockSignal:
    def __init__(self, folder, with_audio=False):
        self.folder = Path(folder)
        self.folder.mkdir(exist_ok=True)
        self.resume = 0
        self.held = 0
        self.stop = threading.Event()
        audio = ['-f','lavfi','-i','anullsrc=r=48000:cl=stereo',
                 '-map','0:v:0','-map','1:a:0','-c:a','aac','-b:a','64k','-shortest'] if with_audio else []
        self.proc = subprocess.Popen([
            'ffmpeg','-y','-loglevel','error','-f','rawvideo','-pixel_format','rgb24',
            '-video_size','320x180','-framerate','15','-i','pipe:0',*audio,
            '-c:v','libx264','-preset','ultrafast','-tune','zerolatency','-pix_fmt','yuv420p',
            '-threads','1','-g','15','-sc_threshold','0','-f','hls','-hls_time','1','-hls_list_size','30',
            '-hls_flags','delete_segments+temp_file+program_date_time+independent_segments',
            '-hls_segment_filename',str(self.folder/'part%d.ts'),
            str(self.folder/'clock.m3u8')],stdin=subprocess.PIPE)
        self.thread=threading.Thread(target=self.produce,daemon=True)
        self.thread.start()

    def produce(self):
        next_frame=time.monotonic()
        while not self.stop.is_set():
            stamp=(time.time_ns()//1_000_000).to_bytes(6,'big')
            payload=bytes([180])+stamp+bytes([functools.reduce(operator.xor,stamp)])
            row=bytearray([35,59,65]*32)
            for value in payload:
                for shift in range(7,-1,-1):
                    row.extend(bytes([240 if value>>shift & 1 else 12])*12)
            row.extend(bytes([35,59,65])*32)
            border=bytes([35,59,65])*320*65
            try: self.proc.stdin.write(border+row*50+border)
            except (BrokenPipeError,OSError): return
            next_frame+=1/15
            self.stop.wait(max(0,next_frame-time.monotonic()))

    def close(self):
        self.stop.set()
        self.thread.join(3)
        self.proc.stdin.close()
        self.proc.wait(timeout=15)
