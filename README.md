# Denon receiver web panel

A phone-friendly remote for a network-connected Denon AV receiver, plus a small Python module and command line tool.
It talks to the receiver directly on your own network and needs only Python's standard library.

<img src="images/receiver.jpg" alt="Denon AV receiver front panel" width="640">

<img src="images/panel.jpg" alt="The web panel" width="380">

*The panel is shown with the pretend receiver from `tests/`.*

## What it does

- Power, volume, mute, input and sound mode
- The level of every speaker, in dB
- **A bass kill switch** for late nights. One tap drops both subwoofers to their minimum, and Restore puts back the
  exact levels you had.

It was built for and used with one model, the **AVR-X3700H**. Other Denon receivers with the same network protocol
may work, but none have been tried.

## Try it without a receiver

```sh
python3 tests/fake_receiver.py 2323 &
DENON_IP=127.0.0.1 DENON_PORT=2323 PANEL_PASS=test python3 panel.py
```

Open http://localhost:8102 and sign in as `admin` with the password `test`.

## Use it with yours

```sh
export DENON_IP=192.0.2.10          # your receiver's address
python3 denon.py status
PANEL_PASS=choose-one python3 panel.py
```

To switch the receiver on from standby, its network control setting has to be **Always On**. The other settings are
listed at the top of `panel.py`.

**Security:** the panel is protected by a password but uses plain HTTP. The receiver itself has no password on its
control port. Keep both on a network you trust.

## Protocol notes

- Commands are short text lines on TCP port 23, ending in a carriage return: `PWON`, `MV50`, `SITV`.
- Volume has half steps as a third digit: `MV505` means 50.5.
- Speaker levels are centred on 50: `CVC 515` puts the center speaker at +1.5 dB.
- On the AVR-X3700H, switching a subwoofer fully off with `CVSW 00` was ignored in surround mode. The kill switch
  therefore uses -12 dB, which is very quiet but not silent.
- The old web address `/goform/formMainZone_MainZoneXmlStatus.xml` returned 403 on this model.

## Tests

`python3 -m unittest discover tests` runs everything against the pretend receiver.

## License

[MIT](LICENSE). Denon is a trademark of its owner. This project is not affiliated with Denon.
