"""Check the real pin button and persisted live group preference on the tested iPhone app."""
import json
import os
from pathlib import Path
import plistlib
import subprocess
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from tempfile import TemporaryDirectory
from threading import Thread

def sim(*args, **kwargs):
    return subprocess.check_output(["xcrun", "simctl", *args], text=True, **kwargs).strip()

devices = json.loads(sim("list", "devices", "available", "-j"))["devices"]
phone = next(d for rt, group in reversed(list(devices.items())) if "iOS" in rt for d in group if "iPhone" in d["name"])
udid = phone["udid"]
if phone["state"] != "Booted":
    sim("boot", udid)
sim("bootstatus", udid, "-b")
root = Path(os.environ["RUNNER_TEMP"])
app = next((root/"aerio/Build/Products/Debug-iphonesimulator").glob("*.app"))
bundle = plistlib.loads((app/"Info.plist").read_bytes())["CFBundleIdentifier"]
sim("install", udid, str(app))
data = Path(sim("get_app_container", udid, bundle, "data"))
pref = data/"Library"/"Preferences"/(bundle+".plist")

def preference():
    try:
        return plistlib.loads(pref.read_bytes()).get("defaultChannelGroup", "")
    except FileNotFoundError:
        return ""

proof = root / "catalogue-proof"
proof.mkdir(exist_ok=True)
evidence = {"device": phone["name"], "states": [], "passed": False}
started = time.monotonic()

def save():
    (proof / "pin.json").write_text(json.dumps(evidence, indent=2))

def axe(*args):
    return subprocess.check_output(["axe", *args, "--udid", udid], text=True, timeout=25)

def controls():
    nodes = list(json.loads(axe("describe-ui")))
    drawer = {}
    while nodes:
        node = nodes.pop()
        identifier = node.get("AXUniqueId") or ""
        label = node.get("AXLabel")
        if identifier.startswith("channel-pin-") or label == "Channel categories":
            drawer[identifier if identifier.startswith("channel-pin-") else "drawer"] = {
                "label": label, "frame": node.get("AXFrame")
            }
        nodes.extend(node.get("children", []))
    return drawer

def record(step, visible=None):
    evidence["states"].append({
        "step": step, "seconds": round(time.monotonic() - started, 2),
        "stored": preference(), "controls": visible if visible is not None else controls()
    })
    save()

def wait_control(identifier, label):
    end = time.monotonic() + 30
    previous = None
    while time.monotonic() < end:
        visible = controls()
        current = visible.get(identifier)
        if current and current.get("label") == label and current == previous:
            record(label + " / " + identifier, visible)
            return
        previous = current
        time.sleep(.35)
    record("timed out waiting for " + label + " / " + identifier, visible)
    raise AssertionError(f"{identifier} did not settle at {label}; see pin.json")

def wait_preference(expected):
    end = time.monotonic() + 25
    while time.monotonic() < end:
        if preference() == expected:
            return
        time.sleep(.3)
    record("persisted preference timeout")
    raise AssertionError(f"Expected default {expected!r}, found {preference()!r}")

def launch_drawer(env):
    sim("launch", "--terminate-running-process", udid, bundle, env=env)
    for _ in range(50):
        visible = controls()
        if "channel-pin-Sports" in visible:
            return
        if "drawer" in visible:
            axe("tap", "--label", "Channel categories")
            return
        time.sleep(.5)
    record("missing drawer", visible)
    raise AssertionError("Could not open Channel categories")

with TemporaryDirectory() as tmp:
    server=ThreadingHTTPServer(("127.0.0.1",0),partial(SimpleHTTPRequestHandler,directory=tmp))
    origin=f"http://127.0.0.1:{server.server_port}"
    playlist = ["#EXTM3U"]
    for group, name, stream in [("Local news","Test newsroom","news"), ("Sports","Test stadium","sports")]:
        playlist.extend([f'#EXTINF:-1 group-title="{group}",{name}', f'{origin}/{stream}.ts'])
    Path(tmp,"pin.m3u").write_text("\n".join(playlist)+"\n", encoding="utf-8")
    Thread(target=server.serve_forever,daemon=True).start()
    try:
        env=dict(os.environ,SIMCTL_CHILD_PLAYER_QA_CATALOGUE="live",SIMCTL_CHILD_PLAYER_QA_PLAYLIST=origin+"/pin.m3u")
        choose, clear = "Set as default group", "Clear default group"
        sports, all_channels = "channel-pin-Sports", "channel-pin-All"
        launch_drawer(env)
        wait_control(all_channels, clear)
        wait_control(sports, choose)
        wait_preference("")
        axe("tap", "--id", sports)
        wait_control(sports, clear)
        wait_preference("Sports")
        # Relaunch between taps to verify that Sports remains the default in a new process.
        launch_drawer(env)
        wait_control(sports, clear)
        wait_control(all_channels, choose)
        axe("tap", "--id", sports)
        wait_control(sports, choose)
        wait_control(all_channels, clear)
        sim("launch", udid, "com.apple.Preferences")
        wait_preference("")
        launch_drawer(env)
        wait_control(sports, choose)
        wait_control(all_channels, clear)
        wait_preference("")
        # Repeat the two taps in one open drawer, as a viewer changing their mind would.
        axe("tap", "--id", sports)
        wait_control(sports, clear)
        wait_preference("Sports")
        axe("tap", "--id", sports)
        wait_control(sports, choose)
        wait_control(all_channels, clear)
        wait_preference("")
        record("set and cleared in the same drawer")
        evidence["same_drawer"] = True
        evidence["passed"] = True
        save()
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as report:
            report.write("\nThe Sports default and its removal both survived an app relaunch.\n")
    except Exception:
        sim("io", udid, "screenshot", str(proof / "pin-failure.png"), stderr=subprocess.DEVNULL)
        save()
        raise
    finally:
        server.shutdown()
