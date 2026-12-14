import pytest
from heyvini import intent as I
from heyvini.tv import TV

APPS = {"youtube": "x", "netflix": "y"}


@pytest.mark.parametrize("text,want", [
    ("start from the beginning", {"action": "restart"}),
    ("restart", {"action": "restart"}),
    ("Start from beginning.", {"action": "restart"}),
    ("Fast forward 30 minutes.", {"action": "seek", "seconds": 1800}),
    ("Go to 30 minute.", {"action": "seek_to", "seconds": 1800}),
    ("play it from the start", {"action": "restart"}),
    ("skip forward 10 minutes", {"action": "seek", "seconds": 600}),
    ("rewind 30 seconds", {"action": "seek", "seconds": -30}),
    ("go back two minutes", {"action": "seek", "seconds": -120}),
    ("forward one minute", {"action": "seek", "seconds": 60}),
    ("skip ahead half an hour", {"action": "seek", "seconds": 1800}),
    ("go to 1 hour 5 minutes", {"action": "seek_to", "seconds": 3900}),
    ("start from 20 minutes", {"action": "seek_to", "seconds": 1200}),
    ("jump to minute 45", None),
    ("go back", {"action": "back"}),
    ("pause", {"action": "pause"}),
])
def test_rules(text, want):
    got = I.parse_rules(text, APPS)
    if want is None:
        assert got is None or got["action"] not in ("seek", "seek_to")
    else:
        assert got == want


def test_play_title_restart_flag():
    assert I.parse_rules("play doctor strange from the beginning", APPS) == \
        {"action": "play_title", "title": "doctor strange", "restart": True}


class Player:
    """Fake TV player: position advances only on keys (10 s per left/right, 'previous' = 0)."""
    def __init__(self, pos=6400.0):
        self.pos, self.calls = pos, []

    def __call__(self, argv, timeout=10):
        a = " ".join(argv)
        self.calls.append(argv)
        if "get-state" in a:
            return 0, "device"
        if "dumpsys media_session" in a:
            ms = int(self.pos * 1000)
            return 0, f"1000.00 2000.0\nstate=PLAYING(3), position={ms}, buffered position={ms}, speed=1.0, updated=1000000"
        if "keyevent" in a:
            for code in argv[argv.index("keyevent") + 1:]:
                self.pos = {"21": self.pos - 10, "22": self.pos + 10, "88": 0.0}.get(code, self.pos)
        return 0, ""


CFG = {"host": "192.168.1.50", "adb_port": 5555, "mac": "00:00:00:00:00:00", "apps": APPS}


def tv(p):
    return TV(CFG, runner=p, sleeper=lambda s: None, log=lambda m: None)


def test_restart_uses_previous_key_and_verifies():
    p = Player(); t = tv(p)
    assert t.execute({"action": "restart"}) == "Starting over."
    assert p.pos == 0


def test_seek_relative_presses_keys():
    p = Player(1000); t = tv(p)
    assert "forward 10 minutes" in t.execute({"action": "seek", "seconds": 600})
    assert p.pos == 1600
    t.execute({"action": "seek", "seconds": -30})
    assert p.pos == 1570


def test_seek_to_absolute():
    p = Player(6400); t = tv(p)
    assert t.execute({"action": "seek_to", "seconds": 1200}).startswith("Jumping")
    assert abs(p.pos - 1200) <= 10


def test_nothing_playing():
    t = tv(lambda argv, timeout=10: (0, "device") if "get-state" in " ".join(argv) else (0, "1.0 2.0\nstate=STOPPED(1), position=0"))
    assert t.execute({"action": "seek", "seconds": 60}) == "Nothing seems to be playing."
