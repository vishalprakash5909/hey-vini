import pytest
from heyvini import intent as I

APPS = {"youtube": "x", "netflix": "y", "prime": "z", "hotstar": "h", "spotify": "s", "crunchyroll": "c", "zee5": "z5", "sonyliv": "sl"}


@pytest.mark.parametrize("text,want", [
    ("turn off the TV", {"action": "power_off"}),
    ("Please switch the television off", {"action": "power_off"}),
    ("tv off", {"action": "power_off"}),
    ("turn on the tv", {"action": "power_on"}),
    ("switch on the TV", {"action": "power_on"}),
    ("open Crunchyroll", {"action": "open_app", "app": "crunchyroll"}),
    ("open crunchy roll", {"action": "open_app", "app": "crunchyroll"}),
    ("open Prime Video", {"action": "open_app", "app": "prime"}),
    ("open Zee 5", {"action": "open_app", "app": "zee5"}),
    ("open Sony LIV", {"action": "open_app", "app": "sonyliv"}),
    ("open YouTube", {"action": "open_app", "app": "youtube"}),
    ("Open YouTube homepage.", {"action": "open_app", "app": "youtube"}),
    ("YouTube homepage", {"action": "open_app", "app": "youtube"}),
    ("YouTube.", {"action": "open_app", "app": "youtube"}),
    ("go to the netflix home screen", {"action": "open_app", "app": "netflix"}),
    ("open the Netflix app", {"action": "open_app", "app": "netflix"}),
    ("launch Prime Video", {"action": "open_app", "app": "prime"}),
    ("search YouTube for cricket highlights", {"action": "search", "app": "youtube", "query": "cricket highlights"}),
    ("search for lo-fi beats", {"action": "search", "app": "youtube", "query": "lo fi beats"}),
    ("play arijit singh songs on YouTube", {"action": "search", "app": "youtube", "query": "arijit singh songs"}),
    ("volume up", {"action": "volume_up", "steps": 1}),
    ("turn the volume down", {"action": "volume_down", "steps": 1}),
    ("volume up 3", {"action": "volume_up", "steps": 3}),
    ("set volume to 20", {"action": "volume_set", "level": 20}),
    ("make it louder", {"action": "volume_up", "steps": 1}),
    ("mute", {"action": "mute"}),
    ("unmute the tv", {"action": "unmute"}),
    ("pause", {"action": "pause"}),
    ("resume", {"action": "select"}),
    ("okay", {"action": "select"}),
    ("press select", {"action": "select"}),
    ("continue watching", {"action": "select"}),
    ("move right", {"action": "dpad", "dir": "right", "steps": 1}),
    ("go down 3", {"action": "dpad", "dir": "down", "steps": 3}),
    ("scroll left two", {"action": "dpad", "dir": "left", "steps": 2}),
    ("play", {"action": "play"}),
    ("go home", {"action": "home"}),
    ("go back", {"action": "back"}),
    ("what can you do", {"action": "help"}),
])
def test_rules(text, want):
    assert I.parse_rules(text, APPS) == want


@pytest.mark.parametrize("text", ["", "what's the weather", "open banking app", "tell me a joke"])
def test_rules_reject(text):
    assert I.parse_rules(text, APPS) is None


def test_validate_rejects_unknown():
    assert I.validate({"action": "rm -rf"}, APPS) is None
    assert I.validate({"action": "open_app", "app": "evil"}, APPS) is None
    assert I.validate({"action": "volume_set", "level": "x"}, APPS) is None
    assert I.validate({"action": "volume_set", "level": 500}, APPS) == {"action": "volume_set", "level": 100}
    assert I.validate({"action": "search", "query": ""}, APPS) is None


def test_llm_fallback_validated():
    import io, json

    class R(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): pass

    def opener(req, timeout=0):
        return R(json.dumps({"message": {"content": json.dumps({"action": "open_app", "app": "netflix"})}}).encode())

    assert I.parse("could you get netflix going", APPS, {"enabled": True, "model": "m", "url": "http://127.0.0.1:1/x"}, opener) == \
        {"action": "open_app", "app": "netflix"}

    def bad(req, timeout=0):
        return R(json.dumps({"message": {"content": json.dumps({"action": "format_disk"})}}).encode())

    assert I.parse("do something odd", APPS, {"enabled": True, "model": "m", "url": "http://127.0.0.1:1/x"}, bad) is None

    def boom(req, timeout=0):
        raise OSError("down")

    assert I.parse("do something odd", APPS, {"enabled": True, "model": "m", "url": "http://127.0.0.1:1/x"}, boom) is None


def test_misheard_volume_number_refused():
    assert I.parse_rules("set volume 215", APPS) is None
    assert I.parse_rules("set volume to 15", APPS) == {"action": "volume_set", "level": 15}


@pytest.mark.parametrize("text,want", [
    ("type Arijit Singh songs", {"action": "type", "text": "Arijit Singh songs"}),
    ("write hello world.", {"action": "type", "text": "hello world"}),
    ("type in cricket highlights", {"action": "type", "text": "cricket highlights"}),
    ("type my$(rm -rf /)name; `id`", {"action": "type", "text": "myrm -rf /name id"}),
    ("delete", {"action": "backspace", "steps": 1}),
    ("backspace 5", {"action": "backspace", "steps": 5}),
    ("press enter", {"action": "enter"}),
    ("submit", {"action": "enter"}),
])
def test_typing(text, want):
    assert I.parse_rules(text, APPS) == want


def test_multiword_app_names_from_sync():
    apps = {**APPS, "youtube music": "ym", "play store": "ps", "live tv": "tv"}
    assert I.parse_rules("open YouTube Music", apps) == {"action": "open_app", "app": "youtube music"}
    assert I.parse_rules("open the play store", apps) == {"action": "open_app", "app": "play store"}
    assert I.parse_rules("open YouTube", apps) == {"action": "open_app", "app": "youtube"}


@pytest.mark.parametrize("text,app", [("open kranci roll", "crunchyroll"), ("open nettflix", "netflix"), ("launch hot star", "hotstar"),
                                       ("open sony lib", "sonyliv")])
def test_garbled_app_names(text, app):
    assert I.parse_rules(text, APPS) == {"action": "open_app", "app": app}


def test_fuzzy_does_not_open_random_things():
    for t in ("open banking app", "open the window", "open my mail", "start cooking"):
        assert I.parse_rules(t, APPS) is None, t
