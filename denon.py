"""Control a network-connected Denon AV receiver from Python or the command line. Standard library only.

Uses the receiver's own text protocol on TCP port 23. Tested on one model, the AVR-X3700H; other models that speak
the same protocol may work but have not been tried.

Protocol notes (absolute volume scale, matches the front-panel number):
  PW?  -> PWON | PWSTANDBY          PWON / PWSTANDBY           (system power)
  MV?  -> MVxxx (+ MVMAX xxx)       MVxx / MVxxx / MVUP / MVDOWN  (xx=whole, xxx=half: 805 = 80.5)
  MU?  -> MUON | MUOFF              MUON / MUOFF
  SI?  -> SI<src>                   SI<src>   (TV, BD, SAT/CBL, MPLAY, GAME, AUX1, CD, TUNER, NET, BT, PHONO)
  MS?  -> MS<mode...>               MS<mode>  (MOVIE, MUSIC, GAME, DIRECT, PURE DIRECT, STEREO, AUTO)

Set DENON_IP to the receiver's address.

  python3 denon.py status
  python3 denon.py on | off
  python3 denon.py vol <0-98[.5]> | volup | voldown | mute | unmute
  python3 denon.py input <tv|cbl|bluray|media|game|aux|cd|tuner|heos|bt|phono>
  python3 denon.py mode <movie|music|game|pure|stereo|auto>
  python3 denon.py raw <CMD>          (for example: raw MV50)
"""
from __future__ import annotations
import os, socket, sys, time, urllib.request

IP = os.environ.get("DENON_IP", "")
PORT = int(os.environ.get("DENON_PORT", "23"))          # only the tests change this

# friendly input name -> Denon SI source code
INPUTS = {
    "tv": "TV", "cbl": "SAT/CBL", "sat": "SAT/CBL", "cablesat": "SAT/CBL",
    "bluray": "BD", "bd": "BD", "media": "MPLAY", "mediaplayer": "MPLAY",
    "game": "GAME", "aux": "AUX1", "aux1": "AUX1", "cd": "CD",
    "tuner": "TUNER", "heos": "NET", "net": "NET", "bt": "BT",
    "bluetooth": "BT", "phono": "PHONO",
}
INPUT_LABELS = {  # SI code -> display label
    "TV": "TV Audio", "SAT/CBL": "CBL/SAT", "BD": "Blu-ray", "MPLAY": "Media Player",
    "GAME": "Game", "AUX1": "Aux", "CD": "CD", "TUNER": "Tuner", "NET": "HEOS/Net",
    "BT": "Bluetooth", "PHONO": "Phono", "AUXA": "Aux",
}
MODES = {
    "movie": "MSMOVIE", "music": "MSMUSIC", "game": "MSGAME",
    "pure": "MSPURE DIRECT", "direct": "MSDIRECT", "stereo": "MSSTEREO", "auto": "MSAUTO",
}

# channel code -> display name (CV? enumerates the ACTIVE amp channels = the configured speakers)
CH_NAMES = {
    "FL": "Front Left", "FR": "Front Right", "C": "Center", "SW": "Subwoofer 1", "SW2": "Subwoofer 2",
    "SL": "Surround Left", "SR": "Surround Right", "SBL": "Surround Back L", "SBR": "Surround Back R",
    "SB": "Surround Back", "FHL": "Front Height L", "FHR": "Front Height R",
    "TFL": "Top Front L", "TFR": "Top Front R", "TML": "Top Middle L", "TMR": "Top Middle R",
    "TRL": "Top Rear L", "TRR": "Top Rear R", "FDL": "Front Dolby L", "FDR": "Front Dolby R",
    "SDL": "Surr Dolby L", "SDR": "Surr Dolby R",
}


def _cv_db(raw: str):
    # CV level: 50 = 0 dB, 0.5 dB steps, 3-digit = half step (515 = +1.5, 495 = -0.5)
    if not raw.isdigit():
        return None
    base = int(raw[:2])
    half = 0.5 if (len(raw) == 3 and raw[2] == "5") else 0.0
    return round(base + half - 50.0, 1)


def _talk(cmds: list[bytes], read_s: float = 1.2, ip: str | None = None) -> list[str]:
    """Send command(s), collect every status line the receiver emits for read_s seconds."""
    ip = ip or IP
    if not ip:
        raise RuntimeError("set DENON_IP to the receiver's address")
    s = socket.create_connection((ip, PORT), timeout=5)
    s.settimeout(0.4)
    try:
        for c in cmds:
            s.sendall(c if c.endswith(b"\r") else c + b"\r")
            time.sleep(0.15)
        buf, end = b"", time.time() + read_s
        while time.time() < end:
            try:
                chunk = s.recv(2048)
                if not chunk:
                    break
                buf += chunk
            except socket.timeout:
                continue
    finally:
        s.close()
    return [x.strip() for x in buf.decode("ascii", "replace").split("\r") if x.strip()]


def _vol_cmd(v: float) -> bytes:
    whole = int(v)
    half = (v - whole) >= 0.5
    s = f"{whole:02d}" + ("5" if half else "")
    return f"MV{s}".encode()


def _parse_vol(tok: str):
    # MV805 -> 80.5 ; MV80 -> 80.0 ; ignore MVMAX
    n = tok[2:]
    if not n.isdigit():
        return None
    return int(n[:2]) + (0.5 if len(n) == 3 and n[2] == "5" else 0.0)


def status(ip: str | None = None) -> dict:
    lines = _talk([b"PW?", b"MV?", b"MU?", b"SI?", b"MS?", b"CV?"], read_s=1.8, ip=ip)
    st: dict = {"ip": ip or IP, "power": None, "volume": None, "volume_max": None,
               "mute": None, "input": None, "input_label": None, "mode": None,
               "channels": [], "raw_lines": len(lines)}
    seen = set()
    for ln in lines:
        if ln.startswith("CV") and ln not in ("CVEND",) and " " in ln and not ln.startswith("CVEND"):
            code, _, raw = ln[2:].partition(" ")
            if code and code not in seen and code in CH_NAMES:
                if raw == "00":                      # subwoofers: 00 = OFF
                    seen.add(code)
                    st["channels"].append({"code": code, "name": CH_NAMES[code], "db": None, "off": True})
                else:
                    db = _cv_db(raw)
                    if db is not None:
                        seen.add(code)
                        st["channels"].append({"code": code, "name": CH_NAMES[code], "db": db, "off": False})
    for ln in lines:
        if ln in ("PWON", "PWSTANDBY"):
            st["power"] = "on" if ln == "PWON" else "standby"
        elif ln.startswith("MVMAX"):
            v = _parse_vol("MV" + ln.split()[-1]) if ln.split()[-1].isdigit() else None
            if v is not None:
                st["volume_max"] = v
        elif ln.startswith("MV") and ln[2:].isdigit():
            v = _parse_vol(ln)
            if v is not None:
                st["volume"] = v
        elif ln in ("MUON", "MUOFF"):
            st["mute"] = ln == "MUON"
        elif ln.startswith("SI"):
            code = ln[2:]
            if code in INPUT_LABELS or code in INPUT_LABELS.values() or code.isalnum() or "/" in code:
                st["input"] = code
                st["input_label"] = INPUT_LABELS.get(code, code)
        elif ln.startswith("MS"):
            st["mode"] = ln[2:]
    return st


def power(on: bool, ip: str | None = None):
    _talk([b"PWON" if on else b"PWSTANDBY"], read_s=0.6, ip=ip)


def set_volume(v: float, ip: str | None = None):
    v = max(0.0, min(98.0, float(v)))
    _talk([_vol_cmd(v)], read_s=0.6, ip=ip)


def vol_step(up: bool, ip: str | None = None):
    _talk([b"MVUP" if up else b"MVDOWN"], read_s=0.6, ip=ip)


def mute(on: bool, ip: str | None = None):
    _talk([b"MUON" if on else b"MUOFF"], read_s=0.6, ip=ip)


def set_input(name: str, ip: str | None = None) -> bool:
    code = INPUTS.get(name.strip().lower())
    if not code:
        return False
    _talk([f"SI{code}".encode()], read_s=0.6, ip=ip)
    return True


def set_mode(name: str, ip: str | None = None) -> bool:
    cmd = MODES.get(name.strip().lower())
    if not cmd:
        return False
    _talk([cmd.encode()], read_s=0.6, ip=ip)
    return True


def channel_step(code: str, up: bool, ip: str | None = None) -> bool:
    code = code.strip().upper()
    if code not in CH_NAMES:
        return False
    _talk([f"CV{code} {'UP' if up else 'DOWN'}".encode()], read_s=0.6, ip=ip)
    return True


def set_channel_level(code: str, db: float, ip: str | None = None) -> bool:
    """Set a channel's level to an absolute dB (-12..+12, 0.5 steps). CV value 50 = 0 dB."""
    code = code.strip().upper()
    if code not in CH_NAMES:
        return False
    db = max(-12.0, min(12.0, round(float(db) * 2) / 2))
    val = 50.0 + db
    whole = int(val)
    half = (val - whole) >= 0.5
    s = f"{whole:02d}" + ("5" if half else "")
    _talk([f"CV{code} {s}".encode()], read_s=0.6, ip=ip)
    return True


def device_info(ip: str | None = None) -> dict:
    ip = ip or IP
    try:
        b = urllib.request.urlopen(f"http://{ip}:8080/goform/Deviceinfo.xml", timeout=5).read().decode("utf-8", "replace")
        import re
        g = lambda t: (re.search(fr"<{t}>(.*?)</{t}>", b) or [None, None])[1]
        return {"model": g("ModelName"), "mac": g("MacAddress"), "zones": g("DeviceZones")}
    except Exception as e:
        return {"error": str(e)}


def main(argv=None) -> int:
    a = argv if argv is not None else sys.argv[1:]
    if not a:
        print(__doc__); return 2
    c = a[0].lower()
    try:
        if c == "status":
            import json; print(json.dumps(status(), indent=2))
        elif c == "info":
            import json; print(json.dumps(device_info(), indent=2))
        elif c == "on":
            power(True); print("power on")
        elif c == "off":
            power(False); print("standby")
        elif c == "vol":
            set_volume(float(a[1])); print(f"volume -> {a[1]}")
        elif c == "volup":
            vol_step(True); print("vol +")
        elif c == "voldown":
            vol_step(False); print("vol -")
        elif c == "mute":
            mute(True); print("muted")
        elif c == "unmute":
            mute(False); print("unmuted")
        elif c == "input":
            print("input -> " + a[1] if set_input(a[1]) else f"unknown input {a[1]!r}; {sorted(INPUTS)}")
        elif c == "mode":
            print("mode -> " + a[1] if set_mode(a[1]) else f"unknown mode {a[1]!r}; {sorted(MODES)}")
        elif c == "raw":
            for ln in _talk([a[1].encode()], read_s=1.0):
                print(ln)
        else:
            print(__doc__); return 2
    except Exception as e:
        print(f"error: {e}"); return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
