import pytest
from heyvini import intent as I, lights as L


class Net:
    def __init__(self, dim=60, down=()):
        self.sent, self.dim, self.down = [], dim, set(down)

    def __call__(self, ip, payload, **k):
        self.sent.append((ip, payload))
        if ip in self.down:
            return None
        if payload["method"] == "getPilot":
            return {"result": {"state": True, "dimming": self.dim}}
        return {"result": {"success": True}}


CFG = {"bulbs": [{"ip": "10.0.0.1", "name": "bulb 1", "room": "bedroom"}, {"ip": "10.0.0.2", "name": "bulb 2", "room": "bedroom"},
                 {"ip": "10.0.0.3", "name": "bulb 3", "room": "hall"}]}


def lt(**kw):
    n = Net(**kw)
    return L.Lights(CFG, send=n), n


def test_all_lights_off_and_on():
    lg, n = lt()
    assert lg.apply({"op": "power", "value": False}) == "Lights off."
    assert len(n.sent) == 3 and all(p["params"] == {"state": False} for _, p in n.sent)


def test_room_only_touches_its_bulbs():
    lg, n = lt()
    assert lg.apply({"op": "power", "value": False, "room": "hall"}) == "Hall off."
    assert [ip for ip, _ in n.sent] == ["10.0.0.3"]
    assert "don't know" in lg.apply({"op": "power", "value": True, "room": "garage"})


def test_brightness_is_clamped_to_wiz_range():
    lg, n = lt()
    lg.apply({"op": "bright", "value": 3})
    lg.apply({"op": "bright", "value": 400})
    vals = [p["params"]["dimming"] for _, p in n.sent]
    assert set(vals) == {10, 100}


def test_relative_brightness_reads_then_sets():
    lg, n = lt(dim=60)
    assert lg.apply({"op": "bright_rel", "value": -25}) == "Lights dimmer."
    sets = [p["params"]["dimming"] for _, p in n.sent if p["method"] == "setPilot"]
    assert sets == [35, 35, 35]


def test_colour_scene_and_unknowns():
    lg, n = lt()
    assert lg.apply({"op": "color", "value": "blue"}) == "Lights blue."
    assert n.sent[-1][1]["params"] == {"state": True, "r": 0, "g": 0, "b": 255}
    assert lg.apply({"op": "scene", "value": "movie"}) == "Movie mode."
    assert n.sent[-1][1]["params"]["sceneId"] == 18
    assert "don't know" in lg.apply({"op": "color", "value": "ultraviolet"})
    assert "don't know" in lg.apply({"op": "scene", "value": "nope"})


def test_unreachable_bulbs_are_reported():
    lg, n = lt(down={"10.0.0.2"})
    assert "1 of 3 didn't answer" in lg.apply({"op": "power", "value": True})
    lg, n = lt(down={"10.0.0.1", "10.0.0.2", "10.0.0.3"})
    assert "didn't answer" in lg.apply({"op": "power", "value": True})


def test_no_bulbs_configured():
    assert "any lights set up" in L.Lights({}).apply({"op": "power", "value": True})


@pytest.mark.parametrize("text,want", [
    ("turn off the lights", {"op": "power", "value": False}), ("lights on", {"op": "power", "value": True}),
    ("switch on the lights", {"op": "power", "value": True}), ("bedroom lights off", {"op": "power", "value": False, "room": "bedroom"}),
    ("set the lights to 40 percent", {"op": "bright", "value": 40}), ("dim the lights", {"op": "bright_rel", "value": -25}),
    ("make the lights brighter", {"op": "bright_rel", "value": 25}), ("make the lights blue", {"op": "color", "value": "blue"}),
    ("warm lights", {"op": "temp", "value": 2700}), ("relax mode", {"op": "scene", "value": "relax"}),
    ("movie mode", {"op": "scene", "value": "movie"}), ("hall light off", {"op": "power", "value": False, "room": "hall"}),
])
def test_phrases(text, want):
    I.LIGHT_ROOMS.clear(); I.LIGHT_ROOMS.update({"bedroom", "hall"})
    got = I.parse_rules(text, {})
    assert got == {"action": "lights", **want}, got


@pytest.mark.parametrize("text,action", [("turn off the tv", "power_off"), ("turn off", "power_off"), ("turn on the tv", "power_on"),
                                         ("volume up", "volume_up"), ("mute", "mute")])
def test_tv_commands_are_not_hijacked(text, action):
    I.LIGHT_ROOMS.clear()
    assert I.parse_rules(text, {})["action"] == action


def test_validate_rejects_bad_light_intents():
    assert I.validate({"action": "lights", "op": "power", "value": "yes"}, {}) is None
    assert I.validate({"action": "lights", "op": "format", "value": 1}, {}) is None
    assert I.validate({"action": "lights", "op": "bright", "value": 30}, {}) == {"action": "lights", "op": "bright", "value": 30}


@pytest.mark.parametrize("text,room,value", [
    ("Dining Light 30%.", "dining light", 30), ("kitchen light 50", "kitchen", 50), ("bedroom lamp 100%", "bedroom lamp", 100),
    ("dining light thirty percent", "dining light", 30), ("kitchen lights fifty", "kitchen", 50), ("dining light to 30%", "dining light", 30),
])
def test_a_number_next_to_a_light_is_a_brightness(text, room, value):
    I.LIGHT_ROOMS.clear(); I.LIGHT_ROOMS.update({"dining light", "kitchen", "bedroom lamp"})
    assert I.parse_rules(text, {}) == {"action": "lights", "op": "bright", "value": value, "room": room}


def test_on_off_still_win_over_a_number():
    I.LIGHT_ROOMS.clear(); I.LIGHT_ROOMS.update({"dining light"})
    assert I.parse_rules("dining light on", {}) == {"action": "lights", "op": "power", "value": True, "room": "dining light"}
    assert I.parse_rules("dining light off", {})["value"] is False


def _macs(tmp_path, found, **kw):
    cfg = {"bulbs": [{"ip": "10.0.0.1", "mac": "aa", "name": "lamp", "room": "bedroom"},
                     {"ip": "10.0.0.2", "mac": "bb", "name": "hall light", "room": "hall"}]}
    n = Net(**kw)
    scans = []

    def scanner(timeout=2.0):
        scans.append(1)
        return found
    t = [1000.0]
    return L.Lights(cfg, send=n, scanner=scanner, cache=tmp_path / "ips.json", clock=lambda: t[0]), n, scans, t


def test_a_bulb_that_got_a_new_address_after_a_power_cut_is_found_again_by_its_mac(tmp_path):
    lg, n, scans, t = _macs(tmp_path, {"10.0.0.9": {"mac": "aa"}, "10.0.0.2": {"mac": "bb"}}, down=["10.0.0.1"])
    assert lg.apply({"op": "power", "value": False}) == "Lights off."
    assert ("10.0.0.9", {"method": "setPilot", "params": {"state": False}}) in n.sent       # retried at the new address
    assert len(scans) == 1 and lg.ips == {"aa": "10.0.0.9"}


def test_the_new_address_is_remembered_so_the_next_command_goes_straight_there(tmp_path):
    lg, n, scans, t = _macs(tmp_path, {"10.0.0.9": {"mac": "aa"}}, down=["10.0.0.1"])
    lg.apply({"op": "power", "value": False, "room": "bedroom"})
    n.sent.clear()
    lg.apply({"op": "power", "value": True, "room": "bedroom"})
    assert [ip for ip, _ in n.sent] == ["10.0.0.9"] and len(scans) == 1
    lg2 = L.Lights({"bulbs": lg.bulbs}, send=n, scanner=lambda **k: {}, cache=tmp_path / "ips.json")      # and after Vini restarts
    assert lg2._ip(lg.bulbs[0]) == "10.0.0.9"


def test_a_bulb_that_is_really_off_does_not_cause_a_scan_storm(tmp_path):
    lg, n, scans, t = _macs(tmp_path, {}, down=["10.0.0.1"])
    lg.apply({"op": "power", "value": False}); lg.apply({"op": "power", "value": False})
    assert len(scans) == 1                                     # at most one scan every 30 s
    t[0] += 31; lg.apply({"op": "power", "value": False})
    assert len(scans) == 2


def test_bulbs_without_a_mac_behave_exactly_as_before(tmp_path):
    lg, n = lt(down=["10.0.0.1"])
    lg.apply({"op": "power", "value": False})
    assert len(n.sent) == 3
