import json, struct
import pytest
from heyvini import intent as I, screen as S
from heyvini.tv import TV

CFG = {"host": "192.168.1.50", "adb_port": 5555, "mac": "00:00:00:00:00:00", "apps": {}}


def png(w=1920, h=1080):
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", w, h) + b"\x08\x02\x00\x00\x00"


def claude_says(*steps):
    it = iter(steps)

    def runner(cmd, cwd, timeout, stdin=None):
        assert stdin and "screen.png" in stdin
        assert "--strict-mcp-config" in cmd and cmd[cmd.index("--allowedTools") + 1] == "Read"
        return 0, json.dumps({"result": json.dumps(next(it))})
    return runner


class FakeTV:
    def __init__(self):
        self.keys, self.taps = [], []

    def screenshot(self):
        return 0, png()

    def ui_nodes(self):
        return [{"text": "Settings", "desc": "", "cls": "View", "box": (1618, 76, 1666, 124)}]

    def key(self, k):
        self.keys.append(k)

    def tap(self, x, y):
        self.taps.append((x, y))


def make(tmp_path, *steps):
    return S.Screen(FakeTV(), tmp_path, {"max_steps": 5}, runner=claude_says(*steps), log=lambda m: None)


def test_walks_to_done(tmp_path):
    sc = make(tmp_path,
              {"say": "Opening the menu.", "do": {"type": "key", "key": "select"}},
              {"say": "Choosing Hindi.", "do": {"type": "tap", "x": 900, "y": 500}},
              {"say": "Audio is Hindi now.", "do": {"type": "done"}})
    assert sc.run("Change audio to Hindi", lambda s: None) == "Audio is Hindi now."
    assert sc.tv.keys == ["select"] and sc.tv.taps == [(900, 500)]


@pytest.mark.parametrize("bad", [
    {"say": "x", "do": {"type": "tap", "x": 5000, "y": 10}},          # outside the screen
    {"say": "x", "do": {"type": "key", "key": "power"}},               # not in the closed key list
    {"say": "x", "do": {"type": "type", "text": "rm -rf /"}},          # typing is not allowed
    {"say": "x", "do": {"type": "shell", "cmd": "ls"}},
    {"say": "x"},
])
def test_invalid_steps_are_rejected_and_nothing_is_pressed(tmp_path, bad):
    sc = make(tmp_path, bad)
    out = sc.run("goal", lambda s: None)
    assert sc.tv.keys == [] and sc.tv.taps == []
    assert "didn't answer" in out


def test_gives_up_after_max_steps(tmp_path):
    sc = make(tmp_path, *[{"say": "Trying.", "do": {"type": "key", "key": "down"}}] * 10)
    sc.run("goal", lambda s: None)
    assert len(sc.tv.keys) == 5


def test_cannot_is_reported(tmp_path):
    sc = make(tmp_path, {"say": "No audio menu here.", "do": {"type": "cannot"}})
    assert sc.run("goal", lambda s: None) == "No audio menu here."


def test_cancel_stops_before_pressing(tmp_path):
    sc = make(tmp_path, {"say": "x", "do": {"type": "key", "key": "select"}})
    assert sc.run("goal", lambda s: None, cancelled=lambda: True) == "Cancelled."
    assert sc.tv.keys == []


def test_goal_text_is_sanitised():
    assert S.clean_goal("hindi; rm -rf / $(x) `y`") == "hindi  rm -rf     x   y"


def test_no_picture_no_claude_call(tmp_path):
    called = []
    sc = S.Screen(FakeTV(), tmp_path, {}, runner=lambda *a, **k: called.append(1) or (0, "{}"), log=lambda m: None)
    sc.tv.screenshot = lambda: (1, b"")
    assert "couldn't take a picture" in sc.run("goal", lambda s: None) and not called


@pytest.mark.parametrize("text,lang", [("change audio to hindi", "Hindi"), ("switch the language to english", "English"),
                                       ("play in hindi", "Hindi"), ("hindi audio", "Hindi"), ("switch to tamil", "Tamil"),
                                       ("set audio language to japanese", "Japanese")])
def test_audio_language_rules(text, lang):
    it = I.parse_rules(text, {"netflix": "x"})
    assert it["action"] == "screen_task" and lang in it["goal"]


def test_what_language_is_a_question():
    it = I.parse_rules("what language is this", {})
    assert it["action"] == "screen_task" and it.get("ask")


def test_play_title_not_hijacked():
    assert I.parse_rules("play doctor strange", {})["action"] == "play_title"
    assert I.parse_rules("switch to netflix", {"netflix": "x"})["action"] == "open_app"


def test_expired_login_is_reported_clearly(tmp_path):
    sc = S.Screen(FakeTV(), tmp_path, {}, runner=lambda *a, **k: (1, json.dumps({"is_error": True, "result": "Failed to authenticate: OAuth session expired"})), log=lambda m: None)
    assert "log in again" in sc.run("goal", lambda s: None)


def test_type_query_types_only_vis_words_and_presses_enter(tmp_path):
    sc = make(tmp_path,
              {"say": "Typing.", "do": {"type": "type_query"}},
              {"say": "Done.", "do": {"type": "done"}})
    typed = []
    sc.tv.type_text = typed.append
    sc.run("search", lambda s: None, query="solo leveling; rm -rf /")
    assert typed == ["solo leveling  rm -rf"]          # ; and / were stripped
    assert "enter" in sc.tv.keys


def test_type_query_without_query_types_nothing(tmp_path):
    sc = make(tmp_path, {"say": "x", "do": {"type": "type_query"}}, {"say": "k", "do": {"type": "done"}})
    typed = []
    sc.tv.type_text = typed.append
    sc.run("goal", lambda s: None)
    assert typed == []


def test_strict_raises_when_claude_cannot_be_asked(tmp_path):
    sc = S.Screen(FakeTV(), tmp_path, {}, runner=lambda *a, **k: (1, "OAuth expired"), log=lambda m: None)
    with pytest.raises(S.Unavailable):
        sc.run("goal", lambda s: None, strict=True)


@pytest.mark.parametrize("text,needle", [
    ("next episode", "NEXT"), ("play the next episode please", "NEXT"), ("previous episode", "PREVIOUS"), ("last episode", "PREVIOUS"),
    ("season 2 episode 5", "season 2 episode 5"), ("play season two episode three", "season 2 episode 3"),
    ("s2 e5", "season 2 episode 5"), ("episode 5", "episode 5"), ("skip to episode ten", "episode 10"),
    ("go to season 3", "season 3"), ("watch season 1 episode 12", "season 1 episode 12"),
])
def test_series_navigation_goes_to_claude(text, needle):
    it = I.parse_rules(text, {})
    assert it["action"] == "screen_task" and needle in it["goal"], it


@pytest.mark.parametrize("text", ["next", "season", "episode", "play doctor strange", "the next big thing", "open netflix"])
def test_series_words_alone_do_nothing(text):
    it = I.parse_rules(text, {"netflix": "x"})
    assert it is None or it["action"] != "screen_task"


def test_back_cannot_be_the_first_step_or_repeated(tmp_path):
    sc = make(tmp_path, {"say": "x", "do": {"type": "key", "key": "back"}},
              {"say": "x", "do": {"type": "key", "key": "select"}},
              {"say": "x", "do": {"type": "key", "key": "back"}},
              {"say": "x", "do": {"type": "key", "key": "back"}},
              {"say": "x", "do": {"type": "done"}})
    out = sc.run("goal", lambda s: None)
    assert sc.tv.keys == ["select", "back"]              # first back refused, one back allowed, the second stops the run
    assert "Back again" in out or "stopped" in out
