"""Local USB controls for the diagnostic ESP32 firmware. Requires pyserial."""

import argparse
import os
import re
import secrets
import subprocess
import time
from pathlib import Path

import serial

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument(
    "action",
    choices=[
        "status",
        "scan",
        "start",
        "stop",
        "panel",
        "configure",
        "forget-wifi",
        "listen",
        *map(str, range(1, 9)),
    ],
)
parser.add_argument("--port", default="/dev/ttyACM0")
parser.add_argument("--seconds", type=float, default=3)
parser.add_argument("--interval", type=int, default=400)
parser.add_argument("--qr", action="store_true")
parser.add_argument("--new-key", action="store_true", help="replace the portal key")
args = parser.parse_args()
commands = {
    "status": "?",
    "scan": "x",
    "start": "d",
    "stop": "h",
    "listen": "",
    "forget-wifi": "w",
}
port = serial.Serial(None, 115200, timeout=0.25, write_timeout=1, exclusive=True)
port.port = args.port
with port as link:
    link.reset_input_buffer()
    if args.action == "status":
        link.write(b"?")
        time.sleep(0.2)
    if args.action == "configure":
        tls = Path(".private/tls")
        ip = (tls / "compose.env").read_text().splitlines()[0].split("=")[1]
        token = (tls / "gateway.env").read_text().strip().split("=")[1]
        if not 100 <= args.interval <= 2000:
            raise SystemExit("Use 100–2000 ms")
        link.write(f"@{ip},{token},{time.time_ns() // 1000},{args.interval}\n".encode())
    elif args.action == "panel":
        # Keep one key so a saved phone network and the QR remain valid.
        os.umask(0o077)
        key_file = Path(".private/portal.key")
        key_file.parent.mkdir(exist_ok=True)
        if args.new_key or not key_file.exists():
            key_file.write_text(secrets.token_hex(16))
        seed = key_file.read_text().strip()
        if not re.fullmatch(r"[0-9a-f]{32}", seed):
            raise SystemExit("Invalid .private/portal.key. Use --new-key")
        ssid = "NeuralJournal-" + seed[:8]
        password = seed[8:]
        link.write(f"!{seed}\n".encode())
        deadline = time.monotonic() + 7
        while time.monotonic() < deadline:
            if link.readline(256).strip().endswith(f"NJ panel active {ssid}".encode()):
                break
        else:
            raise SystemExit("The board did not confirm the panel.")
        print(f"{ssid} · WPA2 · http://192.168.4.1")
        if args.qr:
            subprocess.run(
                ["qrencode", "-s", "10", "-o", ".private/panel.png"],
                input=f"WIFI:T:WPA;S:{ssid};P:{password};;".encode(),
                check=True,
            )
            print("QR saved to .private/panel.png")
        else:
            print("Portal Wi-Fi password", password)
    else:
        link.write(commands.get(args.action, args.action).encode())
    until = time.monotonic() + args.seconds
    while time.monotonic() < until:
        line = link.readline(256).decode(errors="replace").strip()
        if (
            line.startswith("NJ ")
            or "panic" in line
            or "abort()" in line
            or "Guru Meditation" in line
        ):
            print(line, flush=True)
