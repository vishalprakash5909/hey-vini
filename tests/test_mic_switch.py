from heyvini import audio

NAMES_BOTH = ["Vishal iPhone Microphone", "EMEET OfficeCore M0 Plus", "MacBook Air Microphone"]
NAMES_MAC = ["Vishal iPhone Microphone", "MacBook Air Microphone"]


def test_the_right_mic_is_chosen_from_what_is_connected():
    assert audio.wanted_input("EMEET", "MacBook Air Microphone", NAMES_BOTH) == "EMEET"
    assert audio.wanted_input("EMEET", "MacBook Air Microphone", NAMES_MAC) == "MacBook Air Microphone"
    assert audio.wanted_input("EMEET", "MacBook Air Microphone", ["Other"]) is None


def test_vini_restarts_when_the_speakerphone_leaves_and_when_it_returns():
    assert audio.input_changed("EMEET", "EMEET", "MacBook Air Microphone", NAMES_MAC)             # taken away: go to the Mac mic
    assert audio.input_changed("MacBook Air Microphone", "EMEET", "MacBook Air Microphone", NAMES_BOTH)   # back: return to it
    assert not audio.input_changed("EMEET", "EMEET", "MacBook Air Microphone", NAMES_BOTH)
    assert not audio.input_changed("MacBook Air Microphone", "EMEET", "MacBook Air Microphone", NAMES_MAC)


def test_a_failed_device_check_never_restarts_vini():
    assert not audio.input_changed("EMEET", "EMEET", "MacBook Air Microphone", None)


def test_pick_input_falls_back_to_the_mac_mic(monkeypatch):
    monkeypatch.setattr(audio, "list_devices", lambda: [(0, "iPhone Microphone", 1), (3, "MacBook Air Microphone", 1)])
    logs = []
    assert audio.pick_input("EMEET", logs.append, "MacBook Air Microphone") == 3 and "not found" in logs[0]
    monkeypatch.setattr(audio, "list_devices", lambda: [(1, "EMEET OfficeCore M0 Plus", 1), (3, "MacBook Air Microphone", 1)])
    assert audio.pick_input("EMEET", print, "MacBook Air Microphone") == 1
