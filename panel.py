"""Web remote for a Denon AV receiver: power, volume, input, sound mode, speaker levels and a bass kill switch.

    DENON_IP=192.0.2.10 PANEL_PASS=choose-one python3 panel.py      then open http://this-computer:8102

Settings (environment): DENON_IP, PANEL_USER (default "admin"), PANEL_PASS (required), PANEL_PORT (8102),
PANEL_TITLE ("Receiver"), SUB2_LABEL ("Subwoofer 2"), POLL_S (15).
Plain HTTP: use it on a network you trust and do not expose it to the internet.
"""
from __future__ import annotations
import base64, hmac, html, json, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
import denon

PORT = int(os.environ.get("PANEL_PORT", "8102"))
USER = os.environ.get("PANEL_USER", "admin")
PASS = os.environ.get("PANEL_PASS", "")
POLL_S = int(os.environ.get("POLL_S", "15"))
DENON_IP = os.environ.get("DENON_IP", "")
TITLE = os.environ.get("PANEL_TITLE", "Receiver")
SUB2 = os.environ.get("SUB2_LABEL", "Subwoofer 2")

_state: dict = {"ts": 0}
_lock = threading.Lock()
_prekill: dict = {}   # remembers SW/SW2 levels before a Kill Bass, so Restore puts them back
_killstate: dict = {"on": False}   # True while Kill Bass is engaged (subwoofer controls locked)

# panel buttons: (friendly key for denon.set_input, label)
INPUT_BTNS = [("tv", "TV"), ("cbl", "CBL/SAT"), ("bluray", "Blu-ray"), ("media", "Media Player"),
              ("game", "Game"), ("heos", "HEOS"), ("bt", "Bluetooth"), ("tuner", "Tuner")]
MODE_BTNS = [("movie", "Movie"), ("music", "Music"), ("game", "Game"),
             ("pure", "Pure"), ("stereo", "Stereo"), ("auto", "Auto")]
VOL_PRESETS = [50, 60, 70, 80]


def refresh():
    try:
        st = denon.status(ip=DENON_IP)
        st["ts"] = int(time.time()); st.pop("error", None)
        with _lock:
            _state.clear(); _state.update(st)
    except Exception as e:
        with _lock:
            _state["error"] = str(e); _state["ts"] = int(time.time())


def poll_loop():
    while True:
        refresh(); time.sleep(POLL_S)


def _esc(s): return html.escape(str(s), quote=True)


def _form(action, value, inner, cls=""):
    return (f'<form method=post action=/control style="display:inline;margin:0">'
            f'<input type=hidden name=action value="{_esc(action)}">'
            f'<input type=hidden name=value value="{_esc(value)}">'
            f'<button class="{cls}">{inner}</button></form>')


def _level_block(icon, title, sub, db, off, setact, upact, downact):
    if off:
        dbtxt, pct = "OFF", 0
    else:
        dbtxt = ("0" if db == 0 else (f"+{db:g}" if db > 0 else f"{db:g}")) + " dB"
        pct = int(round((db + 12) / 24 * 100))
    presets = [("Min", -12), ("Low", -6), ("Normal", 0), ("High", 6), ("Max", 12)]
    pbtns = "".join(
        _form(setact, str(v), lbl,
              "io" + (" cur" if (not off and db == v) else ""))
        for lbl, v in presets)
    return (
        f'<div class=lbl>{icon} {title} <span style="text-transform:none;color:#8a909a">({sub})</span></div>'
        f'<div class=shk><div class=shkrow>{_form(downact, "", "−", "cb")}'
        f'<div class=shkmid><div class=shkval>{dbtxt}</div>'
        f'<div class=shkbar><i style="width:{pct}%"></i></div></div>'
        f'{_form(upact, "", "+", "cb")}</div>'
        f'<div class=shkpre>{pbtns}</div></div>')


def page() -> str:
    with _lock:
        st = dict(_state); ts = st.get("ts", 0); err = st.get("error")
    on = st.get("power") == "on"
    vol = st.get("volume"); vmax = st.get("volume_max")
    muted = st.get("mute") is True
    inp = st.get("input"); inp_lbl = st.get("input_label") or inp or "—"
    mode = st.get("mode") or "—"
    dot = "#2ee6a6" if on else "#d2415c"
    pw = _form("off" if on else "on", "", ("Standby" if on else "Power On"), "p " + ("on" if on else ""))
    voltxt = (f"{vol:g}" if isinstance(vol, (int, float)) else "—")
    volmax = (f" / {vmax:g}" if isinstance(vmax, (int, float)) else "")
    volrow = (
        _form("voldown", "", "−", "vb") +
        f'<span class="vol">{voltxt}<small>{volmax}</small></span>' +
        _form("volup", "", "+", "vb") +
        _form("mute" if not muted else "unmute", "", ("Unmute" if muted else "Mute"),
              "mt " + ("muted" if muted else "")))
    vpre = "".join(_form("vol", str(v), str(v), "vp" + (" cur" if vol == v else "")) for v in VOL_PRESETS)
    inbtns = "".join(
        _form("input", k, _esc(lbl), "io" + (" cur" if denon.INPUTS.get(k) == inp else ""))
        for k, lbl in INPUT_BTNS)
    mdbtns = "".join(
        _form("mode", k, _esc(lbl), "md" + (" cur" if (mode or "").upper().startswith(
            k.upper()[:4]) else "")) for k, lbl in MODE_BTNS)
    # speaker levels (7.2 etc.)
    chans = st.get("channels") or []
    nspk = len([c for c in chans if not c["code"].startswith("SW")])
    nsub = len([c for c in chans if c["code"].startswith("SW")])
    cfg = f"{nspk}.{nsub}" if chans else "—"
    chrows = ""
    for c in chans:
        db = c["db"]
        dbtxt = ("0" if db == 0 else (f"+{db:g}" if db > 0 else f"{db:g}")) + " dB"
        chrows += (
            f'<div class=chrow><span class=cn>{_esc(c["name"])}</span>'
            f'{_form("chdown", c["code"], "−", "cb")}'
            f'<span class=cv>{dbtxt}</span>'
            f'{_form("chup", c["code"], "+", "cb")}</div>')
    spk = (f'<div class=lbl>Speakers &amp; Levels · {cfg}</div><div class=spk>{chrows}</div>'
           if chans else "")
    # Main Subwoofer (SW1) (SW) and the second subwoofer output (SW2)
    sw1 = next((c for c in chans if c["code"] == "SW"), None)
    sw2 = next((c for c in chans if c["code"] == "SW2"), None)
    killed = _killstate["on"]
    killrow = (
        '<div class=lbl>Bass Kill Switch</div>'
        '<div class=killrow>'
        + _form("killbass", "", ("🔇 Bass Killed" if killed else "🔇 Kill Bass"), "kill" + (" on" if killed else ""))
        + _form("normalbass", "", "Restore", "krest" + (" hot" if killed else ""))
        + '</div><div class=mut style="margin:4px 0 2px">'
        + ("⚠️ Bass killed — both subwoofers are locked. Tap Restore to bring them back to your levels."
           if killed else
           "Drops both subwoofers to minimum (−12 dB) in one tap; Restore returns your previous levels. "
           "Full silence needs the sub\'s power switch.")
        + '</div>')
    mainsub = (_level_block("🔊", "Main Subwoofer", "SW", sw1.get("db"), sw1.get("off"),
                            "mainsub", "mainsubup", "mainsubdown") if sw1 is not None else "")
    sub2 = (_level_block("🔊", _esc(SUB2), "SW2", sw2.get("db"), sw2.get("off"),
                           "sub2", "sub2up", "sub2down") if sw2 is not None else "")
    subwrap = f'<div class="subs{" locked" if killed else ""}">{mainsub}{sub2}</div>'
    note = (f'<p class=mut>error: {_esc(err)}</p>' if err else
            f'<p class=mut>{"on" if on else "standby"} · updated {time.strftime("%I:%M:%S %p", time.localtime(ts)) if ts else "—"}</p>')
    return f"""<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<meta http-equiv=refresh content=20><title>{_esc(TITLE)}</title><style>
body{{margin:0;background:#0d1117;color:#e6edf3;font:16px/1.5 system-ui,sans-serif}}
.w{{max-width:620px;margin:0 auto;padding:18px 14px 44px}}h1{{font-size:20px;margin:0 0 4px}}
.card{{background:#161b22;border:1px solid #21262d;border-radius:14px;padding:16px;margin:0 0 14px}}
.hd{{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:6px}}
.dot{{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:6px}}
.sub{{font-size:13px;color:#8a909a}}
button{{background:#21262d;color:#e6edf3;border:1px solid #30363d;border-radius:10px;padding:10px 14px;cursor:pointer;font-size:15px}}
button.on{{background:#143d2a;border-color:#1a7f44}}button.p{{min-width:110px;font-weight:600}}
.volrow{{display:flex;align-items:center;gap:10px;margin:10px 0}}
.vb{{font-size:22px;min-width:54px;font-weight:700}}.vol{{flex:1;text-align:center;font-size:34px;font-weight:800}}
.vol small{{font-size:15px;color:#8a909a;font-weight:500}}
.grid button,.shkpre button,.killrow button{{width:100%}}
.mt.muted{{background:#5a1f2a;border-color:#d2415c}}
.grid{{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-top:6px}}
.grid button{{padding:11px 6px;font-size:13px}}
.grid button.cur{{background:#143d2a;border-color:#1a7f44;font-weight:700}}
.lbl{{font-size:12px;color:#8a909a;text-transform:uppercase;letter-spacing:.5px;margin:14px 0 4px}}
.vp{{min-width:52px}}.mut{{color:#8a909a;font-size:12px;margin-top:10px}}
h2{{font-size:15px;margin:0}}.big{{font-size:19px;font-weight:700}}
.spk{{display:grid;gap:6px}}
.chrow{{display:flex;align-items:center;gap:10px;background:#0d1117;border:1px solid #21262d;border-radius:10px;padding:6px 10px}}
.chrow .cn{{flex:1;font-size:14px}}.chrow .cv{{min-width:64px;text-align:center;font-weight:700;font-variant-numeric:tabular-nums}}
.chrow .cb{{min-width:44px;font-size:18px;font-weight:700;padding:6px 10px}}
.shk{{background:#0d1117;border:1px solid #21262d;border-radius:12px;padding:12px}}
.shkrow{{display:flex;align-items:center;gap:12px}}
.shkrow .cb{{min-width:52px;font-size:22px;font-weight:700;padding:8px 12px}}
.shkmid{{flex:1}}.shkval{{text-align:center;font-size:26px;font-weight:800;margin-bottom:6px}}
.shkbar{{height:10px;background:#21262d;border-radius:6px;overflow:hidden}}
.shkbar i{{display:block;height:100%;background:linear-gradient(90deg,#ffb020,#d2415c)}}
.shkpre{{display:grid;grid-template-columns:repeat(5,1fr);gap:8px;margin-top:10px}}
.shkpre button{{padding:9px 4px;font-size:13px}}.shkpre button.cur{{background:#143d2a;border-color:#1a7f44;font-weight:700}}
.killrow{{display:grid;grid-template-columns:2fr 1fr;gap:8px}}
.kill{{background:#5a1f2a;border-color:#d2415c;font-weight:700}}.kill.on{{background:#d2415c;border-color:#d2415c}}
.krest{{background:#143d2a;border-color:#1a7f44}}.krest.hot{{background:#1a7f44;border-color:#2ee6a6;font-weight:700}}
.subs.locked{{opacity:.4;pointer-events:none;filter:grayscale(1)}}
</style></head><body><div class=w>
<h1>{_esc(TITLE)}</h1>
<div class=card>
 <div class=hd><div><span class=dot style="background:{dot}"></span><span class=big>{"On" if on else "Standby"}</span></div><div>{pw}</div></div>
 <div class=sub>Input: <b>{_esc(inp_lbl)}</b> · Mode: <b>{_esc(mode)}</b></div>
 <div class=volrow>{volrow}</div>
 <div style="display:flex;gap:8px">{vpre}</div>
 <div class=lbl>Input</div><div class=grid>{inbtns}</div>
 <div class=lbl>Sound Mode</div><div class=grid>{mdbtns}</div>
 {killrow}
 {subwrap}
 {spk}
 {note}
</div></div></body></html>"""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _send(self, code, body, ct="text/html; charset=utf-8", extra=None):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code); self.send_header("Content-Type", ct)
        self.send_header("Content-Length", str(len(b)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(b)

    def _authed(self):
        if not PASS:
            self._send(503, "auth not configured"); return False
        h = self.headers.get("Authorization", "")
        if h.startswith("Basic "):
            try:
                u, p = base64.b64decode(h[6:]).decode().split(":", 1)
                if hmac.compare_digest(u.encode(), USER.encode()) and hmac.compare_digest(p.encode(), PASS.encode()):
                    return True
            except Exception:
                pass
        self._send(401, "auth required", extra={"WWW-Authenticate": 'Basic realm="receiver"'}); return False

    def _same_origin(self):
        host = self.headers.get("Host", "")
        for hdr in ("Origin", "Referer"):
            v = self.headers.get(hdr)
            if v and f"//{host}" in v:
                return True
        return False

    def do_GET(self):
        p = urlparse(self.path).path
        if p == "/healthz":
            return self._send(200, "ok", "text/plain")
        if not self._authed():
            return
        if p == "/":
            return self._send(200, page())
        if p == "/status.json":
            with _lock:
                data = dict(_state); data["killed"] = _killstate["on"]
                return self._send(200, json.dumps(data), "application/json")
        self._send(404, "not found", "text/plain")

    def do_POST(self):
        if not self._authed():
            return
        if not self._same_origin():
            return self._send(403, "bad origin", "text/plain")
        if urlparse(self.path).path != "/control":
            return self._send(404, "not found", "text/plain")
        n = int(self.headers.get("Content-Length") or 0)
        q = parse_qs(self.rfile.read(n).decode("utf-8", "replace"))
        action = q.get("action", [""])[0]; value = q.get("value", [""])[0]
        try:
            if action == "on":
                denon.power(True, ip=DENON_IP)
            elif action == "off":
                denon.power(False, ip=DENON_IP)
            elif action == "volup":
                denon.vol_step(True, ip=DENON_IP)
            elif action == "voldown":
                denon.vol_step(False, ip=DENON_IP)
            elif action == "vol":
                denon.set_volume(float(value), ip=DENON_IP)
            elif action == "mute":
                denon.mute(True, ip=DENON_IP)
            elif action == "unmute":
                denon.mute(False, ip=DENON_IP)
            elif action == "input":
                denon.set_input(value, ip=DENON_IP)
            elif action == "mode":
                denon.set_mode(value, ip=DENON_IP)
            elif action in ("chup", "chdown"):
                denon.channel_step(value, action == "chup", ip=DENON_IP)
            elif action == "sub2":            # second subwoofer (SW2): absolute dB
                _killstate["on"] = False        # manual change releases the kill lock
                denon.set_channel_level("SW2", float(value), ip=DENON_IP)
            elif action == "sub2up":
                _killstate["on"] = False
                denon.channel_step("SW2", True, ip=DENON_IP)
            elif action == "sub2down":
                _killstate["on"] = False
                denon.channel_step("SW2", False, ip=DENON_IP)
            elif action == "mainsub":           # main subwoofer (SW): absolute dB
                _killstate["on"] = False
                denon.set_channel_level("SW", float(value), ip=DENON_IP)
            elif action == "mainsubup":
                _killstate["on"] = False
                denon.channel_step("SW", True, ip=DENON_IP)
            elif action == "mainsubdown":
                _killstate["on"] = False
                denon.channel_step("SW", False, ip=DENON_IP)
            elif action == "killbass":          # remember current levels, then drop both subs to min
                with _lock:
                    cur = {c["code"]: c.get("db") for c in (_state.get("channels") or [])
                           if c["code"] in ("SW", "SW2")}
                if not _killstate["on"] and not (cur.get("SW") == -12 and cur.get("SW2") == -12):
                    _prekill.update(cur)        # save previous (don't clobber when already killed)
                denon.set_channel_level("SW", -12, ip=DENON_IP)
                denon.set_channel_level("SW2", -12, ip=DENON_IP)
                _killstate["on"] = True
            elif action == "normalbass":        # restore the pre-kill levels (fall back to 0 dB)
                denon.set_channel_level("SW", _prekill.get("SW", 0) if _prekill.get("SW") is not None else 0, ip=DENON_IP)
                denon.set_channel_level("SW2", _prekill.get("SW2", 0) if _prekill.get("SW2") is not None else 0, ip=DENON_IP)
                _killstate["on"] = False
            time.sleep(0.4)
            refresh()
        except Exception as e:
            with _lock:
                _state["error"] = str(e)
        self._send(303, "", "text/plain", extra={"Location": "/"})


if __name__ == "__main__":
    if not (DENON_IP and PASS):
        sys.exit("set DENON_IP and PANEL_PASS first (see the top of this file)")
    threading.Thread(target=poll_loop, daemon=True).start()
    print(f"panel on port {PORT}")
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
