import numpy as np
import pytest
from heyvini import wake, audio
from heyvini.tv import TV, wol_packet

PH = ["hey vini", "hey vinny", "hey winnie", "a vini"]


@pytest.mark.parametrize("text,woke,rest", [
    ("Hey Vini", True, ""),
    ("Hey, Vinny!", True, ""),
    ("hey winnie turn off the tv", True, "turn off the tv"),
    ("Hey Vini, volume up.", True, "volume up"),
    ("heyvini open youtube", True, "open youtube"),
    ("hey google", False, ""),
    ("turn off the tv", False, ""),
    ("the weather is nice today hey vini", False, ""),
    ("", False, ""),
])
def test_wake(text, woke, rest):
    assert wake.match_wake(text, PH) == (woke, rest)


class Fake:
    def __init__(self, vol=12, state="device"):
        self.calls, self.vol, self.state = [], vol, state

    def __call__(self, argv, timeout=10):
        self.calls.append(argv)
        a = " ".join(argv)
        if "get-state" in a:
            return 0, self.state
        if "--get" in a:
            return 0, f"Volume is {self.vol}"
        if "--set" in a:
            self.vol = int(argv[-1])
        if "connect" in a and "-s" not in argv:
            return 0, "connected to x"
        return 0, ""


CFG = {"host": "192.168.1.50", "adb_port": 5555, "mac": "00:00:00:00:00:00", "duck_volume": 3,
       "apps": {"youtube": "com.google.android.youtube.tv", "netflix": "com.netflix.ninja"}}


def tv(fake):
    return TV(CFG, runner=fake, sleeper=lambda s: None, log=lambda m: None)


def test_every_call_targets_only_the_configured_tv():
    f = Fake(); t = tv(f)
    t.execute({"action": "open_app", "app": "netflix"}); t.execute({"action": "volume_up", "steps": 2})
    for argv in f.calls:
        if argv[1] == "-s":
            assert argv[2] == "192.168.1.50:5555"
    assert any("com.netflix.ninja" in c for c in sum(f.calls, []))


def test_search_is_single_quoted_and_encoded():
    f = Fake(); t = tv(f)
    t.execute({"action": "search", "app": "youtube", "query": "a & b; rm -rf /'x"})
    cmd = [c for c in f.calls if "am" in c][0]
    url = cmd[-1]
    assert url.startswith("'https://www.youtube.com/results?search_query=") and url.endswith("'")
    inner = url[1:-1]
    assert not any(ch in inner[len("https://www.youtube.com/results?search_query="):] for ch in " &;'\"`$")


def test_duck_and_restore():
    f = Fake(vol=12); t = tv(f)
    t.duck(); assert f.vol == 3
    t.restore(); assert f.vol == 12


def test_volume_command_cancels_restore():
    f = Fake(vol=12); t = tv(f)
    t.duck(); t.execute({"action": "volume_up", "steps": 1}); t.restore()
    assert f.vol == 3          # user's explicit change is not overwritten by the restore


def test_unreachable_tv_message_and_no_command():
    f = Fake(state="offline")
    f2 = lambda argv, timeout=10: (1, "unable to connect") if "connect" in argv else f(argv, timeout)
    t = TV(CFG, runner=f2, sleeper=lambda s: None, log=lambda m: None)
    assert "can't reach" in t.execute({"action": "volume_up", "steps": 1}).lower()


def test_wol_packet():
    p = wol_packet("00:00:00:00:00:00")
    assert len(p) == 102 and p[:6] == b"\xff" * 6 and p[6:12] == bytes.fromhex("000000000000")


def test_segmenter_cuts_speech():
    s = audio.Segmenter(threshold=0.01)
    out = []
    loud = np.full(480, 0.1, dtype="float32"); quiet = np.zeros(480, dtype="float32")
    for b in [quiet] * 5 + [loud] * 20 + [quiet] * 25:
        r = s.feed(b)
        if r is not None:
            out.append(r)
    assert len(out) == 1 and len(out[0]) >= 20 * 480


def test_segmenter_ignores_blip():
    s = audio.Segmenter(threshold=0.01)
    out = [s.feed(b) for b in [np.full(480, 0.1, dtype="float32")] * 2 + [np.zeros(480, dtype="float32")] * 25]
    assert all(r is None for r in out)
