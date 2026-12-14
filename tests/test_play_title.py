import pytest
from heyvini import intent as I
from heyvini.tv import TV

APPS = {"youtube": "x", "netflix": "y", "hotstar": "h"}
CFG = {"host": "192.168.1.50", "adb_port": 5555, "mac": "00:00:00:00:00:00", "max_volume": 20, "apps": APPS}


@pytest.mark.parametrize("text,title", [
    ("play Doctor Strange", "doctor strange"),
    ("watch Panchayat", "panchayat"),
    ("play the movie Inception", "inception"),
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


@pytest.mark.parametrize("text,title,prov", [
    ("play doctor strange on prime video", "doctor strange", "prime"),
    ("play panchayat on prime", "panchayat", "prime"),
    ("watch money heist on netflix", "money heist", "netflix"),
    ("play dune on hotstar", "dune", "hotstar"),
    ("play oppenheimer on amazon prime video", "oppenheimer", "prime"),
    ("play one piece on crunchyroll", "one piece", "crunchyroll"),
    ("play jawan on zee 5", "jawan", "zee5"),
])
def test_play_title_with_provider(text, title, prov):
    got = I.parse_rules(text, APPS)
    assert got == {"action": "play_title", "title": title, "provider": prov}, got


def test_provider_picks_that_app_even_when_two_offer_it():
    t, f = tv(["JioHotstar, Watch now", "Prime Video, Watch now"])
    assert t.execute({"action": "play_title", "title": "dune", "provider": "prime"}) == "Playing dune on Prime Video."
    t, f = tv(["JioHotstar, Watch now", "Prime Video, Watch now"])
    assert t.execute({"action": "play_title", "title": "dune", "provider": "hotstar"}) == "Playing dune on JioHotstar."


def test_provider_not_offering_it_says_so_and_asks():
    t, f = tv(["JioHotstar, Watch now"])
    q = t.execute({"action": "play_title", "title": "dune", "provider": "prime"})
    assert "isn't free on prime" in q and "JioHotstar" in q and t.pending
    t, f = tv([])
    assert "couldn't find dune on prime" in t.execute({"action": "play_title", "title": "dune", "provider": "prime"})


def test_crunchyroll_uses_its_own_search_not_gemini():
    t, f = tv([])
    calls = []
    screens = iter([
        [{"text": "", "desc": "Item 2 of 7.\nSearch. Button.", "cls": "android.view.View", "box": (0, 282, 160, 386)}],      # home
        [{"text": "", "desc": "", "cls": "android.widget.EditText", "box": (438, 64, 1546, 160)}],                           # search page
        [{"text": "", "desc": "Solo Leveling, .\n, item 1 of 10.", "cls": "android.view.View", "box": (160, 464, 496, 800)}],  # results
        [{"text": "CONTINUE: ", "desc": "", "cls": "android.widget.TextView", "box": (171, 785, 354, 824)}],                   # series page
    ])
    t.ui_nodes = lambda: next(screens)
    t.apps = {"crunchyroll": "com.crunchyroll.crunchyroid"}
    out = t.execute({"action": "play_title", "title": "solo leveling", "provider": "crunchyroll"})
    assert out == "Playing solo leveling on Crunchyroll."
    flat = " ".join(" ".join(c) for c in f.calls)
    assert "Gemini" not in flat and "com.crunchyroll.crunchyroid" in flat and "'solo%sleveling'" in flat
    assert len(taps(f)) == 4                       # Search button, search box, first result, Continue


def test_unreadable_app_falls_back_to_google_tv_search():
    t, f = tv(["Prime Video, Watch now"])
    assert t.execute({"action": "play_title", "title": "dune", "provider": "prime"}) == "Playing dune on Prime Video."


def test_other_apps_are_driven_by_claude_looking_at_the_screen():
    t, f = tv(["Netflix, Watch now"])
    t.apps = {"netflix": "com.netflix.ninja"}
    seen = []
    t.agent = lambda goal, query: seen.append((goal, query)) or "Playing dune."
    assert t.execute({"action": "play_title", "title": "dune", "provider": "netflix"}) == "Playing dune."
    assert seen and seen[0][1] == "dune" and "netflix" in seen[0][0] and "com.netflix.ninja" in " ".join(" ".join(c) for c in f.calls)


def test_when_claude_is_unavailable_it_falls_back_to_google_tv_search():
    t, f = tv(["Netflix, Watch now"])
    t.apps = {"netflix": "com.netflix.ninja"}
    t.agent = lambda goal, query: None
    assert t.execute({"action": "play_title", "title": "dune", "provider": "netflix"}) == "Playing dune on Netflix."


def test_next_episode_checks_the_position_reset():
    t, f = tv([])
    t.ui_nodes = lambda: [{"text": "", "desc": "Next Episode", "cls": "View", "box": (1734, 76, 1782, 124), "click": False, "focusable": False}]
    pos = iter([("PLAYING", 539.0, 1.0), ("PLAYING", 3.0, 1.0)])
    t.playback = lambda: next(pos)
    assert t.next_episode() == "Playing the next episode."
    t2, f2 = tv([])
    t2.ui_nodes = t.ui_nodes
    pos2 = iter([("PLAYING", 539.0, 1.0), ("PAUSED", 539.3, 0.0)])
    t2.playback = lambda: next(pos2)
    assert "didn't change" in t2.next_episode()
    assert any("126" in " ".join(c) for c in f2.calls)       # it pressed play again to undo the pause
