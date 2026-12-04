"""Exercise Aerio's actual MPV view. Print case numbers and timing only."""
import json
import os
import plistlib
import subprocess
import time
from pathlib import Path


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
folder = Path(sim("get_app_container", udid, bundle, "data")) / "tmp/qa-position"
failed = False
for index, case in enumerate(json.loads(os.environ.pop("QA_CASES")), 1):
    folder.unlink(missing_ok=True)
    child = dict(os.environ, SIMCTL_CHILD_PLAYER_QA_STREAM=case["url"],
                 SIMCTL_CHILD_PLAYER_QA_LIVE=str(int(case["live"])))
    start = time.monotonic()
    sim("launch", udid, bundle, env=child, quiet=True)
    previous, advanced, first, last, longest = None, 0.0, None, None, 0.0
    while time.monotonic()-start < 35 and advanced < 10:
        time.sleep(.2)
        try:
            position = float(folder.read_text())
        except (OSError, ValueError):
            continue
        now = time.monotonic()
        if previous is not None and position > previous:
            first = first or now
            longest = max(longest, now-(last or now))
            last = now
            advanced += min(position-previous, 1.0)
        previous = position
    sim("terminate", udid, bundle, quiet=True)
    print(json.dumps(dict(case=index, launch_to_advancing_clock_ms=round(1000*(first-start)) if first else None,
                          media_seconds=round(advanced,2), longest_progress_gap_s=round(longest,2))), flush=True)
    failed |= advanced < 10
raise SystemExit(int(failed))
