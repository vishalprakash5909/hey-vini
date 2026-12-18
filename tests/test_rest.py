import json

import pytest

from heyvini import rest
from test_flow import make, FakeMulti


SLEEP = ["Shut up Vini", "Vini, shut up.", "Good bye Vini", "Take some break Vini", "Vini go offline", "Vini chup", "विनी चुप", "Vinny so jao", "Vini, take a break"]
WAKE = ["Activate Vini", "Vini activate", "Come back Vini", "Good morning Vini", "welcome back vinny", "Wake up Vini", "Vini wake up"]
MOVIE = ["Vini, I said good bye to him at the station yesterday and he cried", "Good morning, Vinny's here", "shut up", "good bye", "come back to the house",
         "Vinny is such a good guy, activate the plan", "He told Vini to take a break from the case, sir"]


@pytest.mark.parametrize("t", SLEEP)
def test_sleep_phrases(t):
    assert rest.classify(t)[0] == "sleep", t


@pytest.mark.parametrize("t", WAKE)
def test_wake_phrases(t):
    assert rest.classify(t)[0] == "wake", t


@pytest.mark.parametrize("t", MOVIE)
def test_movie_dialogue_without_the_exact_phrase_does_nothing(t):
    assert rest.classify(t)[0] is None, t


def test_bare_phrases_need_hey_vini_first():
    assert rest.classify("good bye")[0] is None and rest.classify("good bye", named=True)[0] == "sleep"
    assert rest.classify("सो जाओ", named=True) == ("sleep", "hi") and rest.classify("सो जाओ")[0] is None


def test_replies_are_random_cute_and_in_the_language_of_the_phrase(tmp_path):
    seen = set()
    for i in range(40):
        r = rest.Rest(tmp_path / f"r{i}.json", log=lambda m: None)
        seen.add(r.check("shut up Vini"))
    assert len(seen) >= 4 and all("Vini" not in x for x in seen)               # her goodnight never contains the wake word
    assert rest.Rest(tmp_path / "h.json").check("Vini chup") in rest.SLEEP_REPLIES_HI
    r = rest.Rest(tmp_path / "w.json"); r.asleep = True
    assert r.check("activate Vini") in rest.WAKE_REPLIES_EN


def test_the_mode_is_kept_across_restarts(tmp_path):
    p = tmp_path / "rest.json"
    r = rest.Rest(p); r.check("shut up vini")
    assert json.loads(p.read_text()) == {"asleep": True} and rest.Rest(p).asleep
    r2 = rest.Rest(p); r2.check("good morning vini")
    assert not rest.Rest(p).asleep


def test_phrases_that_change_nothing_say_nothing(tmp_path):
    r = rest.Rest(tmp_path / "r.json")
    assert r.check("good morning vini") == "" and r.check("shut up vini") != "" and r.check("shut up vini") == ""


def vini(texts):
    v, spoken, f = make(texts)
    v.rest = rest.Rest(None, log=lambda m: None)
    v.rest_enabled = True
    return v, spoken, f


def test_resting_vini_acts_on_nothing_answers_nothing_but_comes_back_on_the_phrase():
    v, spoken, f = vini(["hey vini volume up", "hey vini shut up", "hey vini volume up", "[Music]", "hey vini volume up", "activate vini", "hey vini volume up"])
    v.on_segment("s", lambda t: None)
    assert spoken == ["Volume up."]
    v.on_segment("s", lambda t: None)                        # shut up
    assert v.rest.asleep and spoken[-1] in rest.SLEEP_REPLIES_EN
    n = len(spoken)
    v.on_segment("s", lambda t: None)                        # "Hey Vini volume up" while resting
    v.on_segment("s", lambda t: None)
    v.on_segment("s", lambda t: None)
    assert len(spoken) == n and v.rest.asleep
    v.on_segment("s", lambda t: None)                        # activate vini
    assert not v.rest.asleep and spoken[-1] in rest.WAKE_REPLIES_EN
    v.on_segment("s", lambda t: None)
    assert spoken[-1] == "Volume up."


def test_hey_vini_then_good_bye_in_the_command_window_rests_too():
    v, spoken, f = vini(["hey vini", "good bye"])
    segs = iter(["seg2"])
    v.on_segment("s", lambda t: next(segs, None))
    assert v.rest.asleep and spoken[-1] in rest.SLEEP_REPLIES_EN


def test_hindi_after_hey_vini_rests_instead_of_muting():
    v, spoken, f = vini(["hey vini garbled words"])
    v.multi = FakeMulti(["हे विनी, चुप"])
    v.on_segment("s", lambda t: None)
    assert v.rest.asleep and spoken[-1] in rest.SLEEP_REPLIES_HI


def test_late_answers_are_not_spoken_while_resting_but_the_phone_still_works():
    v, spoken, f = vini(["x"])
    v.rest.asleep = True
    v.speak("a background answer")
    assert spoken == []
    said, it = v.phone_say("volume up")
    assert said == "Volume up."


def test_no_follow_up_window_stays_open_after_going_to_rest():
    # the real log (23:25): "Vini" ... "Go offline." rested, but the 30 s window kept listening; a command in it would have run
    v, spoken, f = vini(["hey vini", "go offline", "volume up", "volume up"])
    segs = iter(["seg2", "seg3", "seg4"])
    v.on_segment("s", lambda t: next(segs, None))
    assert v.rest.asleep and spoken == [spoken[0]] and spoken[0] in rest.SLEEP_REPLIES_EN


@pytest.mark.parametrize("t", ["I hope that comes back, Vini.", "Have a good work. Come back Vini.", "Vini Vekkop.", "Vikkop Vini.", "Vini Namaste.", "Come on back Vini please", "Vini, wake up"])
def test_a_resting_vini_wakes_on_the_real_mis_hearings_from_the_log(t, tmp_path):
    r = rest.Rest(None, log=lambda m: None); r.asleep = True
    assert r.check(t) and not r.asleep, t


@pytest.mark.parametrize("t", ["Stop it, Vini.", "Vini.", "I think it's a little dark area.", "Vini, what is the weather like today in the city of London tomorrow"])
def test_a_resting_vini_stays_asleep_for_other_talk(t):
    r = rest.Rest(None, log=lambda m: None); r.asleep = True
    assert r.check(t) is None and r.asleep


def test_awake_vini_does_not_react_to_the_forgiving_wake_phrases():
    r = rest.Rest(None, log=lambda m: None)
    assert r.check("I hope that comes back, Vini.") is None


def test_resting_vini_beeps_softly_when_she_hears_her_name_but_never_speaks():
    v, spoken, f = vini(["Vini, what time is it", "Vini hello"])
    sounds = []
    v.sound = sounds.append
    v.rest.asleep = True
    v.on_segment("s", lambda t: None); v.on_segment("s", lambda t: None)
    assert sounds == ["rest"] and spoken == []          # one soft sound (rate-limited), no speech, no action


@pytest.mark.parametrize("t", ["Vini jago", "Vini uth jao", "Vini utho", "Vini uthjao", "Vini online", "Namaste Vini", "Vini namaste", "जागो विनी", "उठो विनी", "विनी जागो", "विनी उठो", "Vini jaago", "Vinny jag jao"])
def test_the_easy_wake_phrases_wake_a_resting_vini(t):
    r = rest.Rest(None, log=lambda m: None); r.asleep = True
    assert r.check(t) and not r.asleep, t


@pytest.mark.parametrize("t", ["Vini jago", "Namaste Vini", "विनी जागो", "Vini online"])
def test_the_easy_wake_phrases_never_put_her_to_rest(t):
    r = rest.Rest(None, log=lambda m: None)
    assert r.check(t) in ("", None) and not r.asleep


@pytest.mark.parametrize("t", ["Vini go online please", "good bye", "he went online yesterday"])
def test_rest_phrases_stay_strict(t):
    r = rest.Rest(None, log=lambda m: None)
    assert r.check(t) in ("", None) and not r.asleep
