"""Verify the iPhone's Home Screen launch independently of XCTest waiting on SpringBoard."""
from pathlib import Path
import os
import re
import signal
import subprocess
import threading
import time

OCR = r'''
import AppKit
import Vision
let url = URL(fileURLWithPath: CommandLine.arguments[1])
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
try VNImageRequestHandler(url: url).perform([request])
for line in request.results ?? [] {
    if let text = line.topCandidates(1).first?.string { print(text) }
}
'''


def dashboard_visible(udid, results, reader):
    image = results / "iphone-home-launch.png"
    capture = subprocess.run(["xcrun", "simctl", "io", udid, "screenshot", str(image)],
                             capture_output=True, timeout=20)
    if capture.returncode:
        return False
    observed = subprocess.run([str(reader), str(image)], capture_output=True, text=True, timeout=20)
    words = re.sub(r"\W+", " ", observed.stdout.casefold())
    return (observed.returncode == 0 and "movie night" in words and "continue watching" in words
            and "playlist" in words and "wolvestv com" not in words
            and "add to home screen" not in words)


def run_iphone_test(args, project, udid, results):
    reader_source = project / "ReadDashboard.swift"
    reader_source.write_text(OCR)
    reader = project / "read-dashboard"
    subprocess.run(["xcrun", "--sdk", "macosx", "swiftc", str(reader_source), "-o", str(reader)],
                   check=True, timeout=120)
    # A tap can finish on the iPhone while XCTest waits forever for the
    # now-backgrounded SpringBoard. Observe the named native icon tap and
    # the dashboard on the simulator screen from the host in that case.
    tapped = threading.Event()
    proc = subprocess.Popen(args, cwd=project, start_new_session=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def monitor():
        for line in proc.stdout:
            print(line, end="", flush=True)
            if 'Tap "Wolves TV" Icon' in line:
                tapped.set()

    thread = threading.Thread(target=monitor, daemon=True)
    thread.start()
    deadline = time.monotonic() + 790
    try:
        while proc.poll() is None:
            if time.monotonic() >= deadline:
                raise TimeoutError("The iPhone installation did not finish")
            if tapped.wait(3):
                time.sleep(2)
                if dashboard_visible(udid, results, reader):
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
