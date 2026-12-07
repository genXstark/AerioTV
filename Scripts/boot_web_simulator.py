"""Boot the selected iPhone before starting any per-page media clocks."""
import json
import os
from pathlib import Path
import subprocess
import tempfile


def boot_simulator(family="iPhone"):
    sim = ["xcrun", "simctl"]
    command = sim + ["list", "devices", "available", "-j"]
    try:
        inventory = subprocess.check_output(command, timeout=180)
    except subprocess.TimeoutExpired:
        if os.environ.get("GITHUB_ACTIONS") != "true":
            raise
        # On a fresh, single-use Mac this first call sometimes blocks before
        # any device is booted. Restart the runner user's simulator service once.
        import getpass
        print("Restarting this runner's stalled CoreSimulator service", flush=True)
        subprocess.run(["killall", "-TERM", "-u", getpass.getuser(),
                        "com.apple.CoreSimulator.CoreSimulatorService"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
        inventory = subprocess.check_output(command, timeout=300)
    devices = json.loads(inventory)["devices"]
    runtimes = list(reversed(devices.items()))
    preferred = os.environ.get("WOLVES_IOS_RUNTIME")
    if preferred:
        suffix = "iOS-" + preferred.replace(".", "-")
        runtimes.sort(key=lambda item: not item[0].endswith(suffix))
    for runtime, group in runtimes:
        if "iOS" in runtime:
            device = next((item for item in group if family in item["name"]), None)
            if device is not None:
                break
    else:
        raise RuntimeError(f"No installed {family} simulator")
    udid = device["udid"]
    developer = os.environ.get("DEVELOPER_DIR") or subprocess.check_output(["xcode-select", "-p"], text=True).strip()
    # Simulator.app auto-boots its selected phone. Have simctl finish booting
    # first so two services cannot race to boot the same device.
    boot = subprocess.run(sim + ["bootstatus", udid, "-b"], timeout=600,
                          stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if boot.returncode:
        if "current state: Booted" not in boot.stderr:
            raise RuntimeError("iPhone boot failed: " + boot.stderr.strip())
        subprocess.run(sim + ["bootstatus", udid], check=True, timeout=600, stdout=subprocess.DEVNULL)
    try:
        subprocess.run(["open", "-a", str(Path(developer) / "Applications/Simulator.app"),
                        "--args", "-CurrentDeviceUDID", udid], check=True, timeout=60)
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
        # The device may already be usable while macOS is still opening its window.
        # Check the actual simulator display before handing it to XCTest or Safari.
        with tempfile.TemporaryDirectory() as temp:
            frame = Path(temp) / "screen.png"
            subprocess.run(sim + ["io", udid, "screenshot", str(frame)], check=True, timeout=120)
            with frame.open("rb") as image:
                if image.read(8) != b"\x89PNG\r\n\x1a\n":
                    raise RuntimeError("The booted simulator did not provide a screen image")
        print("Confirmed the booted simulator display while its host window was opening", flush=True)
    print(f"{device['name']} booted on {runtime}", flush=True)
    return udid


if __name__ == "__main__":
    with open(os.environ["GITHUB_ENV"], "a", encoding="utf-8") as output:
        output.write(f"QA_SIMULATOR_UDID={boot_simulator()}\n")
