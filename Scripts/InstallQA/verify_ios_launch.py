"""Verify the iPhone's Home Screen launch independently of XCTest waiting on SpringBoard."""
from pathlib import Path
import os
import re
import signal
import subprocess
import threading
import time

OCR = r'''
#import <Foundation/Foundation.h>
#import <Vision/Vision.h>
#include <stdio.h>

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc != 2) return 2;
        NSURL *image = [NSURL fileURLWithPath:[NSString stringWithUTF8String:argv[1]]];
        VNRecognizeTextRequest *request = [[VNRecognizeTextRequest alloc] init];
        request.recognitionLevel = VNRequestTextRecognitionLevelAccurate;
        VNImageRequestHandler *handler = [[VNImageRequestHandler alloc] initWithURL:image options:@{}];
        if (![handler performRequests:@[request] error:nil]) return 1;
        for (VNRecognizedTextObservation *line in request.results) {
            VNRecognizedText *candidate = [line topCandidates:1].firstObject;
            if (candidate) puts(candidate.string.UTF8String);
        }
    }
    return 0;
}
'''


def dashboard_visible(udid, results, reader):
    image = results / "iphone-home-launch.png"
    capture = subprocess.run(["xcrun", "simctl", "io", udid, "screenshot", str(image)],
                             capture_output=True, timeout=70)
    if capture.returncode:
        return False
    observed = subprocess.run([str(reader), str(image)], capture_output=True, text=True, timeout=35)
    words = re.sub(r"\W+", " ", observed.stdout.casefold())
    return (observed.returncode == 0 and "movie night" in words and "continue watching" in words
            and "playlist" in words and "wolvestv com" not in words
            and "add to home screen" not in words)


def build_dashboard_reader(directory):
    reader_source = directory / "ReadDashboard.m"
    reader_source.write_text(OCR)
    reader = directory / "read-dashboard"
    subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-fobjc-arc", "-framework", "Foundation",
                    "-framework", "Vision", str(reader_source), "-o", str(reader)],
                   check=True, timeout=300)
    return reader


def run_iphone_test(args, project, udid, results, reader):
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
