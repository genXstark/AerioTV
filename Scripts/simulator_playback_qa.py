"""Exercise Aerio's actual MPV view. Print case numbers and timing only."""
import json
import os
import plistlib
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, unquote
from tempfile import TemporaryDirectory
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
import signal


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
cases = json.loads(os.environ.pop("QA_CASES"))


def launch(**values):
    child = dict(os.environ)
    child.update({"SIMCTL_CHILD_PLAYER_QA_" + k: v for k, v in values.items()})
    sim("launch", udid, bundle, env=child, quiet=True)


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


def playback(index, case, folder):
    position_file = tmp / "qa-position"
    position_file.unlink(missing_ok=True)
    start = time.monotonic()
    launch(STREAM=case["url"], LIVE=str(int(case["live"])))
    first = last = previous = picture = None
    capture = None
    advanced = longest = 0.0
    next_picture = start
    samples = changes = 0
    try:
        while True:
            now = time.monotonic()
            if now - (first or start) >= (35 if first else 50):
                break
            try:
                pos = float(position_file.read_text())
            except (OSError, ValueError):
                time.sleep(.2)
                continue
            if previous is not None and pos > previous:
                first = first or now
                longest = max(longest, now-(last or now))
                last = now
                advanced += min(pos-previous, 5.0)
            previous = pos
            if first and now >= next_picture:
                screen = str(folder / "screen.png")
                sim("io", udid, "screenshot", screen, quiet=True)
                current = subprocess.check_output([str(folder / "thumbnail"), screen])
                if index == 0 and samples == 2:
                    demo = Path(os.environ["RUNNER_TEMP"]) / "native-demo"
                    (demo / "synthetic-playback.png").write_bytes(Path(screen).read_bytes())
                    capture = subprocess.Popen(["xcrun","simctl","io",udid,"recordVideo","--codec=h264",
                                                str(demo/"synthetic-playback.mp4")])
                if picture is not None and sum(abs(a-b) >= 8 for a,b in zip(picture,current)) >= 20:
                    changes += 1
                picture = current
                samples += 1
                next_picture = time.monotonic()+2.5
            time.sleep(.2)
        if last:
            longest = max(longest, time.monotonic()-last)
    finally:
        if capture:
            capture.send_signal(signal.SIGINT)
            capture.wait(timeout=20)
        sim("terminate", udid, bundle, quiet=True)
    print(json.dumps(dict(case=index, launch_to_advancing_clock_ms=round(1000*(first-start)) if first else None,
                          media_seconds=round(advanced,2), max_observed_clock_gap_s=round(longest,2),
                          picture_samples=samples, changed_pictures=changes)), flush=True)
    return advanced >= 30 and changes >= 2 and longest < 3


failed = False
demo = Path(os.environ["RUNNER_TEMP"]) / "native-demo"
demo.mkdir(exist_ok=True)
# No provider has been configured or sent to the simulator at this point.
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
        failed |= not playback(0, dict(url=f"http://127.0.0.1:{server.server_port}/motion.mp4",live=False), folder)
    finally:
        server.shutdown()
        server.server_close()
    for index, case in enumerate(cases, 1):
        failed |= not playback(index, case, folder)
raise SystemExit(int(failed))
