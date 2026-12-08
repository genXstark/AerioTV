"""Verify a simulator Home Screen launch independently of XCTest waiting on SpringBoard."""
from pathlib import Path
import json
import os
import re
import signal
import struct
import subprocess
import threading
import time

OCR = r'''
ObjC.import('Foundation');
ObjC.import('Vision');

function run(args) {
    const imageURL = $.NSURL.fileURLWithPath(args[0]);
    const recognizer = $.VNRecognizeTextRequest.alloc.init;
    const handler = $.VNImageRequestHandler.alloc.initWithURLOptions(imageURL, $.NSDictionary.dictionary);
    const error = Ref();
    if (!handler.performRequestsError($.NSArray.arrayWithObject(recognizer), error)) {
        throw new Error('Vision could not read the simulator screen');
    }
    const lines = [];
    const icons = [];
    for (let index = 0; index < recognizer.results.count; index++) {
        const observation = recognizer.results.objectAtIndex(index);
        const candidates = observation.topCandidates(1);
        if (!candidates.count) continue;
        const text = ObjC.unwrap(candidates.firstObject.string);
        lines.push(text);
        if (args[1] === 'icon' && /^wolves\s*tv$/i.test(text.trim())) {
            try {
                const box = observation.boundingBox;
                const x = box.origin.x + box.size.width / 2;
                const y = 1 - box.origin.y - box.size.height / 2;
                if (Number.isFinite(x) && Number.isFinite(y)) icons.push([x, y]);
            } catch (_) {
                // AXe can also address a visible Home Screen icon by its name.
            }
        }
    }
    if (args[1] === 'icon') return JSON.stringify({lines, icons});
    return lines.join('\n');
}
'''


def dashboard_visible(udid, results, reader):
    image = results / "mobile-home-launch.png"
    capture = subprocess.run(["xcrun", "simctl", "io", udid, "screenshot", str(image)],
                             capture_output=True, timeout=70)
    if capture.returncode:
        return False
    observed = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", str(reader), str(image)],
                              capture_output=True, text=True, timeout=35)
    words = re.sub(r"\W+", " ", observed.stdout.casefold())
    return (observed.returncode == 0 and "movie night" in words and "continue watching" in words
            and "playlist" in words and "wolvestv com" not in words
            and "add to home screen" not in words)


def tap_home_icon(udid, results, reader, size):
    image = reader.parent / "current-home.png"
    capture = subprocess.run(["xcrun", "simctl", "io", udid, "screenshot", str(image)],
                             capture_output=True, timeout=35)
    if capture.returncode:
        return False
    screen = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", str(reader), str(image), "icon"],
                            capture_output=True, text=True, timeout=35)
    if screen.returncode:
        return False
    observed = json.loads(screen.stdout)
    labels = {line.strip().casefold() for line in observed["lines"]}
    landmarks = {"fitness", "watch", "contacts", "files", "utilities", "shortcuts", "health", "passwords"}
    if len(landmarks & labels) < 2:
        if any("wolvestv.com" in line for line in labels) and "playlist" in labels and "add to home screen" not in labels:
            subprocess.run(["axe", "button", "home", "--udid", udid], capture_output=True, timeout=20)
        return False
    if not ({"wolves tv", "wolvestv"} & labels):
        return False
    options = [["--label", "Wolves TV"]]
    with image.open("rb") as screenshot:
        screenshot.seek(16)
        pixel_width, pixel_height = struct.unpack(">II", screenshot.read(8))
    matching_screen = size[1] > 0 and abs(size[0] / size[1] - pixel_width / pixel_height) < 0.015
    if observed["icons"] and matching_screen:
        x, y = max(observed["icons"], key=lambda point: point[1])
        if 0 < x < 1 and 0.04 < y < 1:
            options.insert(0, ["-x", str(round(x * size[0])), "-y", str(round(y * size[1] - 28))])
    for target in options:
        try:
            touch = subprocess.run(["axe", "tap", *target, "--udid", udid], capture_output=True, timeout=20)
        except subprocess.TimeoutExpired:
            continue
        if touch.returncode == 0:
            (results / "mobile-home-icon.png").write_bytes(image.read_bytes())
            print("Tapped the visible Wolves TV icon on the simulator Home Screen", flush=True)
            return True
    return False


def run_mobile_test(args, project, udid, results):
    reader = project / "read-dashboard.js"
    reader.write_text(OCR)
    # A tap can finish on the iPhone while XCTest waits forever for the
    # now-backgrounded SpringBoard. Observe the named native icon tap and
    # the dashboard on the simulator screen from the host in that case.
    tapped = threading.Event()
    test_started = threading.Event()
    screen_size = None
    proc = subprocess.Popen(args, cwd=project, start_new_session=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def monitor():
        nonlocal screen_size
        for line in proc.stdout:
            print(line, end="", flush=True)
            if "Test Case" in line and "testInstall" in line and "started" in line:
                test_started.set()
            size = re.search(r"Host opening installed Wolves TV icon at screen size (\d+)x(\d+)", line)
            if size:
                screen_size = tuple(map(int, size.groups()))
            if 'Tapping the installed Wolves TV Home Screen icon' in line or 'Tap "Wolves TV" Icon' in line:
                tapped.set()

    thread = threading.Thread(target=monitor, daemon=True)
    thread.start()
    # A cold simulator can spend most of the build budget compiling and launching XCTest.
    # Start the UI budget at testInstall so Safari has time to finish the actual gestures.
    started = time.monotonic()
    deadline = started + 790
    ui_deadline_set = False
    last_host_touch = 0.0
    try:
        while proc.poll() is None:
            if test_started.is_set() and not ui_deadline_set:
                deadline = min(started + 1200, time.monotonic() + 600)
                ui_deadline_set = True
            if time.monotonic() >= deadline:
                raise TimeoutError("The simulator installation did not finish")
            if screen_size is not None and not tapped.is_set():
                try:
                    if tap_home_icon(udid, results, reader, screen_size):
                        last_host_touch = time.monotonic()
                        tapped.set()
                except subprocess.TimeoutExpired:
                    pass
            if tapped.wait(3):
                time.sleep(2)
                try:
                    visible = dashboard_visible(udid, results, reader)
                except subprocess.TimeoutExpired:
                    continue
                if visible:
                    print("Confirmed the SpringBoard icon tap and the standalone Wolves TV dashboard", flush=True)
                    return "Simulator touch input and standalone dashboard" if screen_size else "SpringBoard icon and simulator screen"
                if last_host_touch and time.monotonic() - last_host_touch > 18:
                    tapped.clear()
        if proc.returncode:
            raise subprocess.CalledProcessError(proc.returncode, args)
        return "XCTest"
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=5)
        thread.join(timeout=3)
