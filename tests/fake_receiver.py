"""A pretend receiver that speaks enough of the Denon text protocol for the tests and for trying the panel.

    python3 tests/fake_receiver.py 2323      then run panel.py with DENON_IP=127.0.0.1 DENON_PORT=2323
"""
import socketserver
import sys
import threading


class Receiver(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True

    def __init__(self, port=0):
        super().__init__(("127.0.0.1", port), Handler)
        self.log = []
        self.st = {"PW": "ON", "MV": "505", "MU": "OFF", "SI": "BD", "MS": "MOVIE"}
        self.cv = {"FL": "50", "FR": "50", "C": "515", "SW": "53", "SW2": "56", "SL": "50", "SR": "50"}

    def answer(self, cmd):
        self.log.append(cmd)
        if cmd == "CV?":
            return [f"CV{k} {v}" for k, v in self.cv.items()] + ["CVEND"]
        if cmd.startswith("CV"):
            ch, _, val = cmd[2:].partition(" ")
            if val.isdigit():
                self.cv[ch] = val
            return [f"CV{ch} {self.cv[ch]}"]
        key, val = cmd[:2], cmd[2:]
        if val != "?":
            self.st[key] = val
        return [key + self.st[key]] + (["MVMAX 98"] if key == "MV" else [])


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        buf = b""
        while chunk := self.connection.recv(1024):
            buf += chunk
            while b"\r" in buf:
                cmd, buf = buf.split(b"\r", 1)
                for line in self.server.answer(cmd.decode()):
                    self.wfile.write(line.encode() + b"\r")


def start(port=0):
    r = Receiver(port)
    threading.Thread(target=r.serve_forever, daemon=True).start()
    return r


if __name__ == "__main__":
    Receiver(int(sys.argv[1]) if len(sys.argv) > 1 else 2323).serve_forever()
