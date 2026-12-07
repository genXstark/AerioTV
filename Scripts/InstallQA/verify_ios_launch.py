"""Verify a simulator Home Screen launch independently of XCTest waiting on SpringBoard."""
from pathlib import Path
import os
import re
import signal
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
    for (let index = 0; index < recognizer.results.count; index++) {
        const observation = recognizer.results.objectAtIndex(index);
        const candidates = observation.topCandidates(1);
        if (candidates.count > 0) lines.push(ObjC.unwrap(candidates.firstObject.string));
    }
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


def run_mobile_test(args, project, udid, results):
    reader = project / "read-dashboard.js"
    reader.write_text(OCR)
    # A tap can finish on the iPhone while XCTest waits forever for the
    # now-backgrounded SpringBoard. Observe the named native icon tap and
    # the dashboard on the simulator screen from the host in that case.
    tapped = threading.Event()
    proc = subprocess.Popen(args, cwd=project, start_new_session=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def monitor():
        for line in proc.stdout:
            print(line, end="", flush=True)
            if 'Tapping the installed Wolves TV Home Screen icon' in line or 'Tap "Wolves TV" Icon' in line:
                tapped.set()

    thread = threading.Thread(target=monitor, daemon=True)
    thread.start()
    deadline = time.monotonic() + 790
    try:
        while proc.poll() is None:
            if time.monotonic() >= deadline:
                raise TimeoutError("The simulator installation did not finish")
            if tapped.wait(3):
                time.sleep(2)
                try:
                    visible = dashboard_visible(udid, results, reader)
                except subprocess.TimeoutExpired:
                    continue
                if visible:
                    print("Confirmed the SpringBoard icon tap and the standalone Wolves TV dashboard", flush=True)
                    return "SpringBoard icon and simulator screen"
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
