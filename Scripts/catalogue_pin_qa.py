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

def wait_preference(expected):
    end = time.monotonic()+12
    while time.monotonic()<end:
        if preference()==expected:
            return
        time.sleep(.25)
    raise AssertionError("The channel pin did not persist")

def axe(*args):
    return subprocess.check_output(["axe", *args, "--udid", udid], text=True, timeout=25)

def find_node(field, value):
    end = time.monotonic()+35
    while time.monotonic()<end:
        nodes = list(json.loads(axe("describe-ui")))
        while nodes:
            node=nodes.pop()
            if node.get(field)==value:
                return node
            nodes.extend(node.get("children", []))
        time.sleep(.5)
    raise AssertionError("The expected live category control is missing")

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
        sim("launch","--terminate-running-process",udid,bundle,env=env)
        find_node("AXLabel","Channel categories")
        axe("tap","--label","Channel categories")
        find_node("AXUniqueId","channel-pin-Sports")
        assert preference()=="", "Unexpected previous default on the new simulator"
        axe("tap","--id","channel-pin-Sports")
        wait_preference("Sports")
        axe("tap","--id","channel-pin-Sports")
        wait_preference("")
        print("Verified the Sports channel group pin and restored the original default.", flush=True)
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as report:
            report.write("\nThe native Sports category pin persisted and cleared on the iPhone Simulator.\n")
    finally:
        server.shutdown()
