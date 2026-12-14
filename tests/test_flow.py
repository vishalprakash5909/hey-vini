from heyvini.main import Vini
from tests.test_wake_tv import Fake, CFG
import tomllib, pathlib

CONF = tomllib.loads((pathlib.Path(__file__).parents[1] / "config.example.toml").read_text())


def make(texts):
    spoken, it = [], iter(texts)
    v = Vini(CONF, dry_run=True, transcribe=lambda a: next(it), speak=spoken.append)
    f = Fake(vol=12)
    from heyvini.tv import TV
    v.tv = TV(CONF["tv"], runner=f, sleeper=lambda s: None, log=lambda m: None)
    v.cfg = {**CONF, "llm": {"enabled": False}}
    return v, spoken, f


def test_wake_then_command():
    v, spoken, f = make(["hey vini", "turn off the tv"])
    segs = iter(["seg2", None])
    assert v.on_segment("seg", lambda t: next(segs))
    assert spoken == ["Turning the TV off."]
    assert f.vol == 3 or f.vol == 12


def test_wake_with_inline_command_restores_volume():
    v, spoken, f = make(["hey vini open netflix"])
    v.on_segment("seg", lambda t: None)
    assert spoken == ["Opening netflix."] and f.vol == 12


def test_no_wake_does_nothing():
    v, spoken, f = make(["turn off the tv"])
    assert not v.on_segment("seg", lambda t: None) and spoken == [] and f.calls == []


def test_unknown_command_executes_nothing():
    v, spoken, f = make(["hey vini tell me a joke"])
    v.on_segment("seg", lambda t: None)
    assert spoken == ["Sorry, I didn't get that."]
    assert not any("keyevent" in " ".join(c) or "monkey" in " ".join(c) for c in f.calls)


def test_followup_without_wake_word_and_ignores_noise():
    v, spoken, f = make(["hey vini volume up", "some tv dialogue here", "volume down"])
    segs = iter(["a", "b", None])
    v.on_segment("seg", lambda t: next(segs))
    assert spoken == ["Volume up.", "Volume down."]


def test_followup_after_two_step_wake():
    v, spoken, f = make(["hey vini", "select", "volume up"])
    segs = iter(["cmd", "next", None])
    v.on_segment("seg", lambda t: next(segs))
    assert spoken == ["Selecting.", "Volume up."]


def test_followup_ignores_bare_direction_words_from_tv_dialogue():
    v, spoken, f = make(["hey vini volume up", "Right?", "Down.", "move right"])
    segs = iter(["a", "b", "c", None])
    v.on_segment("seg", lambda t: next(segs))
    assert spoken == ["Volume up.", "Right."]


def test_bare_direction_accepted_while_navigating():
    v, spoken, f = make(["hey vini open netflix", "Right?", "Right?", "select"])
    segs = iter(["a", "b", "c", None])
    v.on_segment("seg", lambda t: next(segs))
    assert spoken == ["Opening netflix.", "Right.", "Right.", "Selecting."]
