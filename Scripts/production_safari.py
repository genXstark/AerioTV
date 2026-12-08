"""Run the existing provider UI checks against the published site in Apple's Safari."""
import json
import os
from pathlib import Path
import socket
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlsplit
from urllib.request import ProxyHandler, Request, build_opener, urlopen

ORIGIN = "https://play.wolvestv.com"
DRIVER = "http://127.0.0.1:49321"
LOCAL_DRIVER = build_opener(ProxyHandler({}))
TITLES = {
    "Omega": ("omegatv.live", "Violent Night 2", "The New Adventures of Lucky Luke", "616094", "22623", "616121"),
    "Racoon": ("racteam.cc", "Diary of a Wimpy Kid", "Tulsa King", "362047", "181", "94034"),
}


def call(method, path, data=None, timeout=120):
    payload = json.dumps(data).encode() if data is not None else None
    request = Request(DRIVER + path, data=payload, method=method, headers={"Content-Type": "application/json"})
    try:
        with LOCAL_DRIVER.open(request, timeout=timeout) as response:
            return json.load(response)["value"]
    except HTTPError as error:
        detail = json.load(error).get("value", {})
        if path == "/session":
            raise RuntimeError(str(detail.get("message", "Could not start Safari"))[:450]) from None
        raise RuntimeError("Safari command failed: " + str(detail.get("error", error.code))) from None


def account(cases, service):
    host, movie, series, movie_id, series_id, episode_id = TITLES[service]
    for case in cases:
        uri = urlsplit(case["url"])
        if case["live"] and uri.hostname == host:
            _, user, password, channel = uri.path.strip("/").split("/")
            return dict(base=f"{uri.scheme}://{uri.netloc}", user=unquote(user), password=unquote(password),
                        channel=channel.split(".")[0], movie=movie, series=series, movie_id=movie_id,
                        series_id=series_id, episode_id=episode_id)
    raise ValueError("The selected service has no authorized test profile")


def slot_available(profile):
    # Use the same public HTTPS origin and provider egress as the actual player.
    body = json.dumps({"origin": profile["base"],
                       "params": {"username": profile["user"], "password": profile["password"]}}).encode()
    deadline = time.monotonic() + 120
    while True:
        request = Request(ORIGIN + "/_local/catalog", data=body,
                          headers={"Content-Type": "application/json", "Origin": ORIGIN, "Cache-Control": "no-cache"})
        with urlopen(request, timeout=15) as response:
            info = json.load(response)["user_info"]
        if str(info.get("auth")) != "1" or info.get("status") != "Active":
            return False
        if int(info["active_cons"]) < int(info["max_connections"]):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(8)


def profiles_for(cases):
    profiles = {name: account(cases, name) for name in TITLES}
    edge = os.environ.get("QA_EDGE_PROFILE", "")
    if edge:
        profile = json.loads(edge)
        if profile.get("base") != "http://edge.bz:8080":
            raise ValueError("Unexpected Edge test service")
        profiles["Edge"] = profile
    return profiles


def observe_tab(execute, sample_movie):
    """Count actual changes in the Mac video rectangle if the browser callbacks pause."""
    with tempfile.TemporaryDirectory() as folder:
        clip = Path(folder) / "video.mov"
        capture = None
        result = None
        started = time.monotonic()
        try:
            while time.monotonic() - started < 245:
                state = execute("return {result:window.wolvesPlaybackResult||null, area:window.wolvesMovieArea||null}")
                result = state["result"]
                if result is not None:
                    break
                area = state["area"]
                if (sample_movie and capture is None and isinstance(area, list) and len(area) == 4
                        and all(isinstance(i, int) and 0 <= i < 20000 for i in area)
                        and min(area[2:]) > 20 and shutil.which("ffmpeg")):
                    capture = subprocess.Popen(["screencapture","-x","-R",",".join(map(str,area)),
                                                "-V","8",str(clip)],
                                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                time.sleep(1)
            if result is None:
                return {"failed_stage":"Timed out waiting for the UI measurements"}
            movie = next((s for s in result.get("samples",[]) if s["kind"] == "movie"), None)
            if sample_movie and movie:
                observation = {"recorded":False}
                if capture and capture.poll() == 0 and clip.is_file():
                    decoded = subprocess.run(["ffmpeg","-nostdin","-v","error","-i",str(clip),"-an","-t","8",
                                              "-vf","fps=4,scale=32:18","-pix_fmt","gray","-f","rawvideo","pipe:1"],
                                             capture_output=True, timeout=30)
                    frames = [decoded.stdout[i:i+576] for i in range(0,len(decoded.stdout)-575,576)]
                    if decoded.returncode == 0 and len(frames) >= 24:
                        gaps = [sum(abs(a-b) for a,b in zip(x,y))/576 for x,y in zip(frames,frames[1:])]
                        changed = [i for i,difference in enumerate(gaps,1) if difference >= .75]
                        marks = [0,*changed,len(frames)-1]
                        observation = {"recorded":True,"samples":len(frames),"changes":len(changed),
                                       "longest_gap_s":max(b-a for a,b in zip(marks,marks[1:]))/4}
                movie["screen_motion"] = observation
                slow_callbacks = movie.get("max_observed_frame_gap_ms",0) > 2500
                optical_pass = (observation["recorded"] and observation["changes"] >= 10
                                and observation["longest_gap_s"] <= 2.5)
                if slow_callbacks and not optical_pass:
                    movie["failed"] = True
                    result["failed_stage"] = "UHD picture continuity"
            return result
        finally:
            if capture and capture.poll() is None:
                capture.terminate()
                capture.wait(timeout=10)


def measure(platform, cases, source, directory):
    caps = {"browserName": "Safari", "platformName": "iOS" if platform == "iphone" else "macOS"}
    if platform == "iphone":
        caps.update({"safari:useSimulator": True, "safari:deviceUDID": os.environ["QA_SIMULATOR_UDID"]})
    session = call("POST", "/session", {"capabilities": {"alwaysMatch": caps}}, timeout=190)
    prefix = "/session/" + session["sessionId"]

    def execute(script, args=None):
        return call("POST", prefix + "/execute/sync", {"script": script, "args": args or []})

    all_passed = True
    try:
        for name, profile in profiles_for(cases).items():
            try:
                free = slot_available(profile)
            except (URLError, OSError, ValueError, KeyError):
                free = False
            if not free:
                (directory / f"{platform}-{name}.json").write_text(json.dumps({"platform":platform, "service":name, "origin":ORIGIN, "failed_stage":"provider did not confirm an available connection"}))
                print(name, "has no confirmed free viewer slot", flush=True)
                all_passed = False
                continue
            call("POST", prefix + "/url", {"url": ORIGIN + "/?check=" + platform})
            assert execute("return location.origin") == ORIGIN
            # Pass the encrypted fixture directly into this isolated automation session.
            # The production player uses its normal login and media endpoints.
            execute(source, [profile])
            result = observe_tab(execute, platform == "mac" and name == "Racoon")
            result.update(origin=ORIGIN, service=name, browser=session["capabilities"].get("browserVersion"),
                          platform=platform)
            (directory / f"{platform}-{name}.json").write_text(json.dumps(result, indent=2))
            samples = result.get("samples", [])
            print(name, platform, [(s["kind"], s.get("first_frame_ms"), s.get("waits"), s.get("failed", False))
                                    for s in samples], "guide rows", result.get("schedule_rows"),
                  "failure", result.get("failed_stage"), flush=True)
            all_passed &= len(samples) == 3 and not result.get("failed_stage")
            execute("document.getElementById('stop')?.click(); localStorage.clear(); sessionStorage.clear()")
            call("POST", prefix + "/url", {"url": "about:blank"})
    finally:
        call("DELETE", prefix)
    return all_passed


def inspect_iphone(cases, source, directory):
    client = Path(os.environ["WOLVES_IOS_INSPECTOR"])
    environment = {k: v for k, v in os.environ.items() if k not in ("QA_CASES", "QA_EDGE_PROFILE")}
    passed = True
    for name, profile in profiles_for(cases).items():
        if name != "Omega":
            continue
        out = directory / f"iphone-{name}.json"
        result = {"platform":"iphone", "service":name, "origin":ORIGIN}
        try:
            if not slot_available(profile):
                raise RuntimeError("account unavailable")
            run = subprocess.run(["node", str(client), str(out)], env=environment,
                                 input=json.dumps({"source":source,"profile":profile,"service":name}),
                                 text=True, capture_output=True, timeout=360)
            if not out.is_file():
                raise RuntimeError("Mobile Safari inspector could not complete the UI sample")
            result = json.loads(out.read_text())
        except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired) as error:
            # Driver output can echo input arguments. Only a fixed stage or an error class leaves the runner.
            result["failed_stage"] = str(error) if type(error) is RuntimeError else type(error).__name__
            out.write_text(json.dumps(result, indent=2))
        rows = result.get("samples", [])
        if name == "Omega":
            for row in rows:
                if row.get("kind") != "movie":
                    continue
                events = [(e["event"], e["at_ms"]) for e in row.get("events", [])
                          if e.get("event") in {"loadstart","loadedmetadata","playing","waiting","error","stalled"}]
                requests = [(r["resource"], r.get("status"), r.get("at_ms"), r.get("duration_ms"), r.get("bytes"))
                            for r in row.get("delivery", [])
                            if r.get("resource") in {"original.mp4","stream.m3u8","converted segment","media","stop"}]
                print("MOVIE_TIMING", json.dumps({"events": events, "requests": requests,
                      "original_mp4": row.get("original_route") == "MP4", "native": row.get("final_player") == "Safari",
                      "policy": row.get("preload_policy"), "first_frame_ms": row.get("first_frame_ms"), "ready_ms": row.get("ready_ms"),
                      "waits":row.get("waits"), "max_frame_gap_ms":row.get("max_observed_frame_gap_ms")}), flush=True)
        print(name, "iphone", [(x["kind"], x.get("first_frame_ms"), x.get("waits")) for x in rows],
              "guide", result.get("schedule_rows"), result.get("failed_stage"), flush=True)
        passed &= len(rows) == 4 and not result.get("failed_stage")
    return passed


def main():
    platform = sys.argv[1]
    if platform not in ("iphone", "mac", "both"):
        raise SystemExit("Choose iphone, mac or both")
    cases = json.loads(os.environ.pop("QA_CASES"))
    source = Path(__file__).with_name("safari_provider.js").read_text()
    get_access = "await (await fetch('/qa/access',{method:'POST',body:location.hash.slice(1)})).json()"
    store_result = "await fetch('/qa/result',{method:'POST',body:JSON.stringify(result)})"
    assert source.count(get_access) == source.count(store_result) == 1
    source = "const wolvesProfile = arguments[0];\n" + source.replace(get_access, "wolvesProfile").replace(
        store_result, "window.wolvesPlaybackResult = result")
    directory = Path(os.environ["RUNNER_TEMP"]) / "production-safari"
    directory.mkdir(exist_ok=True)
    if platform == "iphone" and os.environ.get("WOLVES_IOS_INSPECTOR"):
        return inspect_iphone(cases, source, directory)
    if platform == "mac":
        # On a fresh hosted desktop SafariDriver can time out waiting for the first
        # Web Inspector process. Launch Safari in the logged-in GUI before creating its session.
        subprocess.run(["open", "-a", "Safari", ORIGIN], check=True, timeout=30)
        for _ in range(30):
            if subprocess.run(["pgrep", "-x", "Safari"], stdout=subprocess.DEVNULL).returncode == 0:
                break
            time.sleep(1)
    if platform != "mac":
        subprocess.run(["xcrun", "simctl", "openurl", os.environ["QA_SIMULATOR_UDID"], ORIGIN],
                       check=True, timeout=90)
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen(["/usr/bin/safaridriver", "-p", "49321"], stdout=log, stderr=log)
        try:
            start = time.monotonic()
            while True:
                if process.poll() is not None or time.monotonic() - start > 100:
                    log.seek(0)
                    raise RuntimeError("Safari driver startup failed: " + log.read().decode(errors="replace")[-600:])
                try:
                    with socket.create_connection(("127.0.0.1", 49321), timeout=1):
                        break
                except OSError:
                    time.sleep(1)
            passed = True
            for target in (("mac", "iphone") if platform == "both" else (platform,)):
                try:
                    passed = measure(target, cases, source, directory) and passed
                except (OSError, RuntimeError) as error:
                    print(target, "Safari test failed:", str(error)[:500], flush=True)
                    passed = False
            return passed
        finally:
            process.terminate()
            process.wait(timeout=10)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
