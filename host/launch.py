import json, signal, subprocess, sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
manifest = root / "backups/manifest.json"

extra_args = list(sys.argv[1:])
enable_mobile = True
if "--no-mobile" in extra_args:
    enable_mobile = False
    extra_args.remove("--no-mobile")

bridge_cmd = [sys.executable, str(root / "host/bridge.py"), "--wireless"]
if manifest.is_file():
    m = json.loads(manifest.read_text())
    mac = m.get("usb_serial")
    if mac:
        bridge_cmd.extend(["--device-mac", mac])
bridge_cmd.extend(extra_args)

mobile_proc = None
if enable_mobile and (root / "host/mobile_server.py").is_file():
    mobile_cmd = [sys.executable, "-u", str(root / "host/mobile_server.py")]
    mobile_proc = subprocess.Popen(mobile_cmd, cwd=str(root))

bridge_proc = subprocess.Popen(bridge_cmd, cwd=str(root))


def _shutdown(signum, _frame):
    for p in (bridge_proc, mobile_proc):
        if p is not None and p.poll() is None:
            p.terminate()


signal.signal(signal.SIGTERM, _shutdown)
signal.signal(signal.SIGINT, _shutdown)

try:
    code = bridge_proc.wait()
finally:
    if mobile_proc is not None and mobile_proc.poll() is None:
        mobile_proc.terminate()
        try:
            mobile_proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            mobile_proc.kill()

raise SystemExit(code)
