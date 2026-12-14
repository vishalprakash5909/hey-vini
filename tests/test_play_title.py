import pytest
from heyvini import intent as I
from heyvini.tv import TV

APPS = {"youtube": "x", "netflix": "y", "hotstar": "h"}
CFG = {"host": "192.168.1.50", "adb_port": 5555, "mac": "00:00:00:00:00:00", "max_volume": 20, "apps": APPS}


@pytest.mark.parametrize("text,title", [
    ("play Doctor Strange", "doctor strange"),
    ("watch Panchayat", "panchayat"),
    ("play the movie Inception", "inception"),
    ("play Doctor Strange on Netflix", "doctor strange"),
    ("find Money Heist", "money heist"),
])
def test_play_title_rule(text, title):
    assert I.parse_rules(text, APPS) == {"action": "play_title", "title": title}


def test_app_names_and_youtube_search_unchanged():
    assert I.parse_rules("play netflix", APPS) == {"action": "open_app", "app": "netflix"}
    assert I.parse_rules("play arijit singh songs on youtube", APPS)["action"] == "search"
    assert I.parse_rules("play", APPS) == {"action": "play"}


def node(cls, text="", desc="", box="[0,0][100,100]"):
    return f'<node text="{text}" content-desc="{desc}" class="android.widget.{cls}" bounds="{box}" />'


def screen(*nodes):
    return '<?xml version="1.0"?><hierarchy rotation="0">' + "".join(nodes) + "</hierarchy>"


class FakeTV:
    """Home (Gemini tab) -> search box -> results page with the given provider buttons."""
    def __init__(self, buttons):
        self.calls, self.stage, self.buttons = [], "home", buttons

    def __call__(self, argv, timeout=10):
        a = " ".join(argv)
        self.calls.append(argv)
        if "get-state" in a:
            return 0, "device"
        if "cat /sdcard/hv.xml" in a:
            if self.stage == "home":
                return 0, screen(node("TextView", text="Gemini", box="[300,84][408,132]"))
            if self.stage == "gemini":
                return 0, screen(node("EditText", box="[124,192][1796,280]"))
            return 0, screen(*[node("Button", desc=d, box=f"[116,{630+i*90}][324,{710+i*90}]") for i, d in enumerate(self.buttons)],
                             node("ToggleButton", desc="Watchlist"))
        if "tap" in argv and self.stage == "home":
            self.stage = "gemini"
        if "keyevent" in a and argv[-1] == "66":
            self.stage = "results"
        return 0, ""


def tv(buttons):
    f = FakeTV(buttons)
    return TV(CFG, runner=f, sleeper=lambda s: None, log=lambda m: None), f


def taps(f):
    return [c for c in f.calls if "tap" in c]


def test_single_provider_plays():
    t, f = tv(["JioHotstar, Watch now"])
    assert t.execute({"action": "play_title", "title": "doctor strange"}) == "Playing doctor strange on JioHotstar."
    assert any("'doctor%sstrange'" in c for c in sum(f.calls, []))
    assert len(taps(f)) == 3                      # Gemini tab, search box, Watch now


def test_two_providers_ask_then_pick():
    t, f = tv(["JioHotstar, Watch now", "Netflix, Watch now"])
    q = t.execute({"action": "play_title", "title": "money heist"})
    assert "Which one?" in q and "JioHotstar" in q and "Netflix" in q
    assert t.pick_provider("what is the weather") is None
    n = len(taps(f))
    assert t.pick_provider("netflix please") == "Playing money heist on Netflix."
    assert len(taps(f)) == n + 1 and t.pending is None


def test_pick_by_position():
    t, f = tv(["JioHotstar, Watch now", "Netflix, Watch now"])
    t.execute({"action": "play_title", "title": "x"})
    assert "Netflix" in t.pick_provider("the second one")


def test_never_presses_rent_or_buy():
    t, f = tv(["Prime Video, Rent", "Google Play Movies, Buy"])
    out = t.execute({"action": "play_title", "title": "dune"})
    assert "rent or buy" in out and "won't pay" in out
    assert len(taps(f)) == 2                      # only the Gemini tab and the search box


def test_cancel_stops_play_title_before_pressing_anything():
    import threading
    from tests.test_wake_tv import Fake
    from heyvini.tv import TV
    f = Fake(vol=12)
    t = TV(CFG, runner=f, sleeper=lambda s: None, log=lambda m: None)
    t.ui_nodes = lambda: []
    calls = {"n": 0}
    orig = t._nap

    def nap(s):
        calls["n"] += 1
        if calls["n"] == 1:
            t.cancel.set()                   # Vi says "cancel" a moment after starting
        return orig(s)
    t._nap = nap
    assert t.play_title("doctor strange") == "Cancelled."
    assert t.pending is None
