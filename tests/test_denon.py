"""Runs against a pretend receiver; no hardware needed. Run: python3 -m unittest discover tests"""
import base64
import os
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
os.environ.update(DENON_IP="127.0.0.1", PANEL_PASS="secret")
import fake_receiver  # noqa: E402

rx = fake_receiver.start()
os.environ["DENON_PORT"] = str(rx.server_address[1])
import denon  # noqa: E402
import panel  # noqa: E402


class Protocol(unittest.TestCase):
    def test_status(self):
        s = denon.status()
        self.assertEqual((s["power"], s["volume_max"], s["mute"]), ("on", 98.0, False))
        self.assertIn(("C", 1.5), [(c["code"], c["db"]) for c in s["channels"]])

    def test_volume_is_limited_and_keeps_half_steps(self):
        rx.log.clear()
        denon.set_volume(40.5)
        denon.set_volume(500)
        self.assertEqual(rx.log, ["MV405", "MV98"])

    def test_unknown_names_send_nothing(self):
        rx.log.clear()
        self.assertFalse(denon.set_input("toaster"))
        self.assertFalse(denon.set_channel_level("XX", 0))
        self.assertEqual(rx.log, [])


class Panel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), panel.H)
        cls.host = f"127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def req(self, path="/", data=None, password="secret", origin=True):
        r = urllib.request.Request(f"http://{self.host}{path}", data=data)
        r.add_header("Authorization", "Basic " + base64.b64encode(f"admin:{password}".encode()).decode())
        if origin:
            r.add_header("Origin", f"http://{self.host}")
        return urllib.request.urlopen(r, timeout=20).read().decode()

    def test_wrong_password_and_foreign_origin_are_refused(self):
        rx.log.clear()
        for kw, code in (({"password": "x"}, 401), ({"data": b"action=off", "origin": False}, 403)):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.req("/control" if "data" in kw else "/", **kw)
            self.assertEqual(e.exception.code, code)
        self.assertEqual(rx.log, [])

    def test_bass_kill_and_restore_return_the_old_levels(self):
        rx.cv.update(SW="53", SW2="56")
        panel.refresh()
        self.req("/control", b"action=killbass")
        self.assertEqual((rx.cv["SW"], rx.cv["SW2"]), ("38", "38"))
        self.req("/control", b"action=killbass")             # pressing twice must not lose them
        self.req("/control", b"action=normalbass")
        self.assertEqual((rx.cv["SW"], rx.cv["SW2"]), ("53", "56"))


if __name__ == "__main__":
    unittest.main()
