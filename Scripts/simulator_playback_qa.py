"""Exercise Aerio's actual MPV view. Print case numbers and timing only."""
import json
import os
import plistlib
from recorded_picture import FILTER as PICTURE_FILTER, measure as measure_recorded_picture
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, unquote, urlencode
from urllib.request import Request, urlopen
from tempfile import TemporaryDirectory
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
import signal
import sys


def sim(*args, env=None, quiet=False):
    return subprocess.run(["xcrun", "simctl", *args], env=env, check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL if quiet else None,
                          text=True).stdout.strip()


devices = json.loads(sim("list", "devices", "available", "-j"))["devices"]
udid = next(d["udid"] for rt, group in reversed(list(devices.items())) if "iOS" in rt
            for d in group if "iPhone" in d["name"])
sim("boot", udid)
sim("bootstatus", udid, "-b")
app = next((Path(os.environ["RUNNER_TEMP"]) / "aerio/Build/Products/Debug-iphonesimulator").glob("*.app"))
bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
sim("install", udid, str(app))
tmp = Path(sim("get_app_container", udid, bundle, "data")) / "tmp"


def launch(**values):
    child = dict(os.environ)
    child.update({"SIMCTL_CHILD_PLAYER_QA_" + k: v for k, v in values.items()})
    sim("launch", udid, bundle, env=child, quiet=True)


if "--clock-only" in sys.argv:
    from native_clock import measure
    measure(sim, udid, launch, bundle)
    raise SystemExit(0)

preview = "--preview" in sys.argv
cases = [] if preview else json.loads(os.environ.pop("QA_CASES"))


def library(url):
    parts = urlsplit(url)
    kind, user, password, filename = parts.path.strip("/").split("/")
    (tmp / "qa-library").unlink(missing_ok=True)
    (tmp / "qa-movie").unlink(missing_ok=True)
    launch(LIBRARY=urlunsplit(parts._replace(path="", query="", fragment="")), USER=unquote(user),
           PASSWORD=unquote(password), CHANNEL=filename.split(".")[0])
    try:
        deadline = time.monotonic() + 160
        while not (tmp / "qa-library").exists() and time.monotonic() < deadline:
            time.sleep(.5)
        counts = json.loads((tmp / "qa-library").read_text()) if (tmp / "qa-library").exists() else {}
        name = (tmp / "qa-movie").read_text().strip() if (tmp / "qa-movie").exists() else ""
        movie = urlunsplit(parts._replace(path=f"/movie/{user}/{password}/{name}")) if name else None
        return counts, movie
    finally:
        sim("terminate", udid, bundle, quiet=True)


def wait_for_available_test_slot(media_url, seconds=240):
    parts=urlsplit(media_url)
    fields=parts.path.strip("/").split("/")
    query=urlencode(dict(username=unquote(fields[1]),password=unquote(fields[2])))
    request=Request(urlunsplit((parts.scheme,parts.netloc,"/player_api.php",query,"")),
                    headers={"User-Agent":"WolvesTV/1"})
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        try:
            with urlopen(request,timeout=7) as reply:
                info=json.load(reply)["user_info"]
            if int(info["auth"])!=1:
                return False
            if int(info["active_cons"])==0:
                return True
        except (OSError,ValueError,TypeError,KeyError):
            return False
        time.sleep(10)
    return False


def playback(index, case, folder):
    position_file = tmp / "qa-position"
    position_file.unlink(missing_ok=True)
    first = last = previous = None
    advanced = longest = 0.0
    stats={"samples":0,"changes":0,"first_changed_ms":None,"centre_changes":0,"multi_region_changes":0}
    stop=Event()
    recording_closed=Event()
    record_demo = preview and index == 0
    record_provider = index > 0
    window_seconds = 50 if record_provider else 35
    movie = (Path(os.environ["RUNNER_TEMP"]) / "native-demo/native-motion.mp4"
             if record_demo else folder / "provider-display.mp4")
    recorded = {"samples": 0, "changes": 0, "moving_quarters": 0}
    def start_recorder():
        return subprocess.Popen(["xcrun","simctl","io",udid,"recordVideo","--codec=h264",str(movie)],
                                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

    # Attaching simctl's recorder and taking an independent screenshot at the same
    # time can lose the opening portion of a healthy recording. Arm before launching.
    early_recorder = start_recorder() if record_provider else None
    if early_recorder is not None:
        deadline = time.monotonic() + 15
        while not movie.exists() and time.monotonic() < deadline:
            if early_recorder.poll() is not None:
                raise RuntimeError("The simulator recorder exited during startup")
            time.sleep(.1)
    start = time.monotonic()
    try:
        launch(STREAM=case["url"], LIVE=str(int(case["live"])))
    except BaseException:
        if early_recorder is not None and early_recorder.poll() is None:
            early_recorder.send_signal(signal.SIGINT)
            early_recorder.wait(timeout=35)
        raise

    def observe_recording():
        recorder = early_recorder
        if recorder is None:
            while first is None:
                if stop.wait(.1): return
            recorder = start_recorder()
        try:
            stop.wait(115)
        finally:
            try:
                if recorder.poll() is None: recorder.send_signal(signal.SIGINT)
                recorder.wait(timeout=35)
            finally:
                recording_closed.set()
        duration = float(subprocess.check_output(
            ["ffprobe","-v","error","-show_entries","format=duration","-of","default=nk=1:nw=1",str(movie)],
            timeout=25, text=True))
        recorded["duration_s"] = round(duration, 2)
        # Discard the simulator home screen and launch transitions. Only score the
        # actual playback interval ending when the media-clock observation ends.
        trim = ["-ss", str(max(0.0, duration - window_seconds))] if record_provider else []
        args = ["ffmpeg","-v","error","-threads","2",*trim,"-i",str(movie),"-an","-filter_threads","1","-vf",PICTURE_FILTER,
                "-pix_fmt","gray","-f","rawvideo","-"]
        pixels = subprocess.check_output(args,timeout=150)
        recorded.update(measure_recorded_picture(pixels))
        if record_demo and recorded["samples"] >= 4:
            subprocess.run(["ffmpeg","-v","error","-y","-ss",str(min(4,recorded["samples"]*.25)),"-i",str(movie),
                            "-frames:v","1",str(movie.with_name("synthetic-playback.jpg"))],check=True,timeout=30)
    def observe_picture():
        picture=None
        while not stop.wait(7 if record_provider else 2):
            if first is None: continue
            screen=folder/"screen.jpg"
            try:
                sim("io",udid,"screenshot","--type=jpeg",str(screen),quiet=True)
                current=subprocess.check_output([str(folder/"thumbnail"),str(screen)])
            except (OSError,subprocess.CalledProcessError):
                continue
            regions=[]
            if picture is not None and len(current)==len(picture)==5*256:
                for i in range(0,len(current),256):
                    regions.append(sum(abs(a-b)>=8 for a,b in zip(picture[i:i+256],current[i:i+256]))>=20)
            if regions and (regions[0] or sum(regions[1:])>=2):
                stats["centre_changes"] += int(regions[0])
                stats["multi_region_changes"] += int(sum(regions[1:])>=2)
                stats["changes"]+=1
                if stats["first_changed_ms"] is None:
                    stats["first_changed_ms"]=round(1000*(time.monotonic()-start))
            if index==0 and stats["samples"]==2:
                (Path(os.environ["RUNNER_TEMP"])/"native-demo/synthetic-playback.jpg").write_bytes(screen.read_bytes())
            picture=current
            stats["samples"]+=1
    observer=Thread(target=observe_recording if record_demo else observe_picture,daemon=True)
    observer.start()
    recorder = Thread(target=observe_recording,daemon=True) if record_provider else None
    if recorder is not None:
        recorder.start()
    try:
        while True:
            now=time.monotonic()
            if now-(first or start)>=(window_seconds if first else 50): break
            try:
                pos=float(position_file.read_text())
            except (OSError,ValueError):
                time.sleep(.2)
                continue
            if previous is not None and pos>previous:
                first=first or now
                longest=max(longest,now-(last or now))
                last=now
                advanced+=min(pos-previous,5.0)
            previous=pos
            time.sleep(.2)
        if last: longest=max(longest,time.monotonic()-last)
    finally:
        stop.set()
        if record_provider or record_demo:
            # Close the capture before terminating so the SpringBoard transition
            # cannot count as picture motion. Release the decoder and viewer slot
            # before ffmpeg analyses the recording, especially with 4K sources.
            recording_closed.wait(40)
        sim("terminate",udid,bundle,quiet=True)
        if recorder is not None:
            recorder.join(205)
            movie.unlink(missing_ok=True)
        observer.join(205 if record_demo else 10)
    samples,changes=stats["samples"],stats["changes"]
    print(json.dumps(dict(case=index, launch_to_advancing_clock_ms=round(1000*(first-start)) if first else None,
                          media_seconds=round(advanced,2), max_observed_clock_gap_s=round(longest,2),
                          first_confirmed_picture_change_ms=stats["first_changed_ms"],
                          picture_samples=samples, changed_pictures=changes,
                          centre_changes=stats["centre_changes"], multi_region_changes=stats["multi_region_changes"],
                          media_kind=("live" if case["live"] else "on demand"),
                          recording_seconds=recorded.get("duration_s"),
                          recorded_samples=recorded["samples"], recorded_changes=recorded["changes"],
                          moving_quarters=recorded["moving_quarters"])), flush=True)
    # Independently require moving pixels across multiple quarters of the screen recording.
    # A still screenshot or advancing audio clock cannot satisfy the provider check.
    screen_moved = (recorded["samples"] >= 60 and recorded["changes"] >= 2 and recorded["moving_quarters"] >= 2
                    if record_provider else changes >= 2)
    return advanced >= window_seconds - 5 and screen_moved and longest < 3


def reference_picture(index, case):
    # The application has terminated. Open a short, separate source sample only after its slot is idle.
    if not wait_for_available_test_slot(case["url"], seconds=65):
        print(json.dumps(dict(reference_case=index, status="slot unavailable")),flush=True)
        return
    args=["ffmpeg","-v","error","-nostdin","-rw_timeout","8000000","-i",case["url"],"-t","12",
          "-an","-sn","-dn","-vf","fps=2,scale=64:36","-pix_fmt","gray","-f","rawvideo","pipe:1"]
    try:
        result=subprocess.run(args,capture_output=True,timeout=35)
    except (OSError,subprocess.TimeoutExpired):
        print(json.dumps(dict(reference_case=index,status="source unavailable")),flush=True)
        return
    size=64*36
    frames=[result.stdout[n:n+size] for n in range(0,len(result.stdout)-size+1,size)]
    changes=sum(sum(abs(a-b)>=8 for a,b in zip(first,second)) >= size*.078125 for first,second in zip(frames,frames[1:]))
    print(json.dumps(dict(reference_case=index, exit=result.returncode, source_samples=len(frames),
                          changed_source_samples=changes, unique_source_pictures=len(set(frames)))),flush=True)


failed = False
demo = Path(os.environ["RUNNER_TEMP"]) / "native-demo"
demo.mkdir(exist_ok=True)
# No provider has been configured or sent to the simulator at this point.
if preview:
    info = plistlib.loads((app / "Info.plist").read_bytes())
    assert info['CFBundleDisplayName'] == 'Wolves TV' and bundle == 'com.wolvestv.review.aerio'
    with TemporaryDirectory() as temporary:
        recognizer = Path(temporary) / 'welcome'
        subprocess.run(['xcrun','swiftc','Scripts/qa_welcome.swift','-o',str(recognizer)],check=True)
        start = time.monotonic()
        launch()
        until = start + 100
        frame = demo / 'first-launch.png'
        while time.monotonic() < until:
            capture = time.monotonic()
            sim('io',udid,'screenshot',str(frame),quiet=True)
            after = time.monotonic()
            if subprocess.run([str(recognizer),str(frame)]).returncode == 0:
                (demo/'first-launch.json').write_text(json.dumps({
                    'display_name': info['CFBundleDisplayName'], 'bundle': bundle,
                    'branded_setup_visible': True, 'capture_started_s': round(capture-start,3),
                    'capture_finished_s': round(after-start,3)},indent=2))
                break
            time.sleep(0.4)
        else:
            raise RuntimeError('The initial setup screen and Wolves TV name were not visible together')
else:
    launch()
    time.sleep(5)
    sim("io",udid,"screenshot",str(demo/"first-launch.png"),quiet=True)
sim("terminate",udid,bundle,quiet=True)
checked = set()
for case in list(cases):
    host = urlsplit(case["url"]).netloc
    if not case["live"] or host in checked:
        continue
    checked.add(host)
    counts, movie = library(case["url"])
    print(json.dumps(dict(library=len(checked), counts=counts)), flush=True)
    failed |= len(counts) != 5 or min(counts.values(), default=0) <= 0
    if movie and not any(urlsplit(c["url"]).netloc == host and "/movie/" in urlsplit(c["url"]).path for c in cases):
        cases.append(dict(url=movie, live=False))
with TemporaryDirectory() as folder:
    folder = Path(folder)
    subprocess.run(["xcrun","swiftc","Scripts/qa_thumbnail.swift","-o",str(folder/"thumbnail")],check=True)
    server = ThreadingHTTPServer(("127.0.0.1",0),partial(SimpleHTTPRequestHandler,directory="Scripts/Fixtures"))
    Thread(target=server.serve_forever,daemon=True).start()
    try:
        generated_url = f"http://127.0.0.1:{server.server_port}/motion.mp4"
        generated_ok = playback(0, dict(url=generated_url, live=False), folder)
        failed |= not generated_ok
        if generated_ok and not preview:
            launch(STREAM=generated_url, LIVE="0")
            movie = demo / "native-motion.mp4"
            recorder = subprocess.Popen(["xcrun", "simctl", "io", udid, "recordVideo", "--codec=h264", str(movie)],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                time.sleep(18)
            finally:
                if recorder.poll() is None: recorder.send_signal(signal.SIGINT)
                recorder.wait(timeout=25)
                sim("terminate", udid, bundle, quiet=True)
            if not movie.is_file() or movie.stat().st_size < 24000:
                raise RuntimeError("The generated native demonstration was not recorded")
    finally:
        server.shutdown()
        server.server_close()
    occupied=set()
    last_host=None
    for index, case in enumerate(cases, 1):
        host=urlsplit(case["url"]).netloc
        if host!=last_host and host not in occupied and not wait_for_available_test_slot(case["url"]):
            occupied.add(host)
        last_host=host
        if host in occupied:
            print(json.dumps(dict(case=index,failed_stage="account unavailable")),flush=True)
            failed=True
            continue
        passed = playback(index, case, folder)
        failed |= not passed
        if not passed or index in (7,8): reference_picture(index, case)
raise SystemExit(int(failed))
