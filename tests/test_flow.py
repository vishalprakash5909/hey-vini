from heyvini.main import Vini
from tests.test_wake_tv import Fake, CFG
import tomllib, pathlib

CONF = tomllib.loads((pathlib.Path(__file__).parents[1] / "config.example.toml").read_text())


def make(texts, silent=None):
    spoken, it = [], iter(texts)
    v = Vini(CONF, dry_run=True, transcribe=lambda a: next(it), speak=spoken.append)
    f = Fake(vol=12)
    from heyvini.tv import TV
    v.tv = TV(CONF["tv"], runner=f, sleeper=lambda s: None, log=lambda m: None)
    v.cfg = {**CONF, "llm": {"enabled": False}, "reply": {**CONF["reply"], "silent_actions": silent or []}}
    v.chat = FakeChat()                       # never call the real Claude from a test
    v.multi = FakeMulti()                     # nor load the real multilingual model
    return v, spoken, f


class FakeMulti:
    """Stands in for stt.Multi: answers a clip with a scripted transcript (None = model not installed)."""

    def __init__(self, texts=None):
        self.texts, self.calls = texts, []

    def available(self):
        return self.texts is not None

    def transcribe(self, audio, rate=16000, language=None, prompt=None):
        self.calls.append((audio, language))
        return self.texts.pop(0) if self.texts else ""

    def reap(self):
        pass


class FakeChat:
    """Stands in for chat.Chat: records questions, answers from a script, and keeps the follow-up window logic."""
    enabled = True

    def __init__(self, answers=None, enabled=True):
        self.asked, self.answers, self.enabled, self._active = [], list(answers or ["Here is an answer."]), enabled, False

    def active(self):
        return self._active

    def ask(self, text):
        self.asked.append(text)
        self._active = True
        return self.answers.pop(0) if self.answers else "More."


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


def test_unknown_words_go_to_claude_and_execute_nothing():
    v, spoken, f = make(["hey vini tell me a joke"])
    v.chat = FakeChat(["Why did the chicken cross the road?"])
    v.on_segment("seg", lambda t: None)
    assert spoken == ["Why did the chicken cross the road?"] and v.chat.asked == ["tell me a joke"]
    assert not any("monkey" in " ".join(c) or " am " in " ".join(c) for c in f.calls) and f.vol == 12


def test_chat_switched_off_keeps_the_old_reply():
    v, spoken, f = make(["hey vini tell me a joke"])
    v.chat = FakeChat(enabled=False)
    v.on_segment("seg", lambda t: None)
    assert spoken == ["Sorry, I didn't get that."] and v.chat.asked == []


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


def test_followup_ignores_bare_direction_words_only_while_a_video_plays():
    v, spoken, f = make(["hey vini volume up", "Right?", "Down.", "move right"])
    v.tv.playback = lambda: ("PLAYING", 100.0, 1.0)
    segs = iter(["a", "b", "c", None])
    v.on_segment("seg", lambda t: next(segs))
    assert spoken == ["Volume up.", "Right."]               # dialogue ignored while playing; "move right" still works


def test_bare_directions_work_when_nothing_is_playing_or_paused():
    for pb in (None, ("PAUSED", 5.0, 1.0)):
        v, spoken, f = make(["hey vini volume up", "Right?", "Down."])
        v.tv.playback = lambda pb=pb: pb
        segs = iter(["a", "b", None])
        v.on_segment("seg", lambda t: next(segs))
        assert spoken == ["Volume up.", "Right.", "Down."], pb


def test_bare_direction_accepted_while_navigating():
    v, spoken, f = make(["hey vini open netflix", "Right?", "Right?", "select"])
    segs = iter(["a", "b", "c", None])
    v.on_segment("seg", lambda t: next(segs))
    assert spoken == ["Opening netflix.", "Right.", "Right.", "Selecting."]


def test_silent_actions_tick_instead_of_speaking():
    v, spoken, f = make(["hey vini volume up", "move right"], silent=["volume_up", "dpad"])
    segs = iter(["a", None])
    v.on_segment("seg", lambda t: next(segs))
    assert spoken == []
    assert any("keyevent 24" in " ".join(c) for c in f.calls) and any("keyevent 22" in " ".join(c) for c in f.calls)


def test_rate_limit_allows_normal_chaining():
    v, spoken, f = make(["hey vini volume up"] + ["volume up"] * 25, silent=["volume_up"])
    segs = iter(["a"] * 25 + [None])
    v.on_segment("seg", lambda t: next(segs))
    assert "Slow down a little." not in spoken


def test_ambient_playback_commands_work_without_wake_word():
    v, spoken, f = make(["start from beginning"])
    assert v.on_segment("seg", lambda t: None) and spoken        # restart ran (answered), no wake word needed
    v2, spoken2, f2 = make(["go to 30 minutes"])
    assert v2.on_segment("seg", lambda t: None) and spoken2


def test_other_commands_still_need_wake_word():
    for t in ("volume up", "turn off the tv", "pause", "open netflix"):
        v, spoken, f = make([t])
        assert not v.on_segment("seg", lambda t: None) and spoken == [], t


def test_ok_and_play_without_wake_only_while_paused():
    for state, want in (("PAUSED", True), ("PLAYING", False)):
        v, spoken, f = make(["play"])
        v.tv.playback = lambda s=state: (s, 100.0, 1.0)
        assert bool(v.on_segment("seg", lambda t: None)) is want, state
    v, spoken, f = make(["okay"])
    v.tv.playback = lambda: ("PAUSED", 5.0, 1.0)
    assert v.on_segment("seg", lambda t: None)
    v, spoken, f = make(["click on it"])
    v.tv.playback = lambda: ("PAUSED", 5.0, 1.0)
    assert v.on_segment("seg", lambda t: None)
    v, spoken, f = make(["turn off the tv"])
    v.tv.playback = lambda: ("PAUSED", 5.0, 1.0)
    assert not v.on_segment("seg", lambda t: None)


def test_cancel_word_interrupts_running_background_action():
    import threading, time as _t
    v, spoken, f = make(["cancel"])
    started = threading.Event()

    def slow():
        started.set()
        while not v.tv.cancel.is_set():
            _t.sleep(0.01)
    v.bg = threading.Thread(target=slow, daemon=True); v.bg.start(); started.wait(1)
    assert v.on_segment("seg", lambda t: None)
    assert v.tv.cancel.is_set() and spoken == ["Okay, cancelled."]


def test_cancel_word_ignored_when_nothing_is_running():
    v, spoken, f = make(["cancel"])
    assert not v.on_segment("seg", lambda t: None) and spoken == []


def test_own_voice_is_ignored():
    v, spoken, f = make(["Looking for solo leveling.", "Opening netflix."])
    v.speak("Looking for solo leveling.")
    v.speak("Opening netflix.")
    assert not v.on_segment("seg", lambda t: None) and not v.on_segment("seg", lambda t: None)
    v2, sp, f2 = make(["open netflix"])
    assert v2.on_segment("seg", lambda t: None) is False       # no wake word, not ambient: ignored for the usual reason


def test_navigating_window_is_30s_and_repeats_are_steps():
    from heyvini import intent as I
    assert I.parse_rules("right right right", {}) == {"action": "dpad", "dir": "right", "steps": 3}
    assert I.parse_rules("down down", {}) == {"action": "dpad", "dir": "down", "steps": 2}
    assert I.parse_rules("right left", {}) is None                     # mixed words are not one command
    v, spoken, f = make(["hey vini open netflix", "Right?"])
    v.tv.playback = lambda: ("PLAYING", 1.0, 1.0)
    v.last_action, v.last_time = "dpad", __import__("time").time() - 25
    assert v.too_ambiguous({"action": "dpad"}, "right") is False
    v.last_time = __import__("time").time() - 40
    assert v.too_ambiguous({"action": "dpad"}, "right") is True
    assert v.too_ambiguous({"action": "dpad"}, "right right right") is False



def test_conversation_continues_without_wake_word_but_ignores_noise():
    v, spoken, f = make(["hey vini why is the sky blue", "and how far is the sun", "[Music]", "thank you", "volume up"])
    v.chat = FakeChat(["Because of scattering.", "About ninety three million miles."])
    segs = iter(["a", "b", "c", "d", None])
    v.on_segment("seg", lambda t: next(segs))
    assert v.chat.asked == ["why is the sky blue", "and how far is the sun"]
    assert spoken == ["Because of scattering.", "About ninety three million miles.", "Volume up."]


def test_no_conversation_means_unknown_followup_words_are_ignored():
    v, spoken, f = make(["hey vini volume up", "this is some tv dialogue about nothing"])
    segs = iter(["a", None])
    v.on_segment("seg", lambda t: next(segs))
    assert v.chat.asked == [] and spoken == ["Volume up."]


def test_chat_ignore_reply_is_silent():
    v, spoken, f = make(["hey vini", "some random line from the tv show"])
    v.chat = FakeChat([""])
    segs = iter(["a", None])
    v.on_segment("seg", lambda t: next(segs))
    assert v.chat.asked == ["some random line from the tv show"] and spoken == []


def test_vini_alone_inside_the_window_arms_the_next_sentence_for_chat():
    # the real log: "Vini." then, a few seconds later, "What is 6+6 divided by 6?" was ignored
    v, spoken, f = make(["hey vini volume up", "Vini.", "What is 6+6 divided by 6?"])
    v.chat = FakeChat(["Two."])
    segs = iter(["a", "b", None])
    v.on_segment("seg", lambda t: next(segs))
    assert v.chat.asked == ["What is 6+6 divided by 6?"] and spoken == ["Volume up.", "Two."]


def test_vini_with_a_question_inside_the_window_goes_to_chat_and_noise_after_it_does_not():
    v, spoken, f = make(["hey vini volume up", "Vini how far is the moon", "[Music]", "TV."])
    v.chat = FakeChat(["Far."])
    segs = iter(["a", "b", "c", None])
    v.on_segment("seg", lambda t: next(segs))
    assert v.chat.asked == ["how far is the moon"] and spoken == ["Volume up.", "Far."]


def test_armed_by_vini_alone_still_ignores_bracketed_noise_and_expires_after_one_use():
    v, spoken, f = make(["hey vini volume up", "Vini", "[Music]", "what is the capital of france", "some other tv talk here"])
    v.chat = FakeChat(["Paris."])
    segs = iter(["a", "b", "c", "d", None])
    v.on_segment("seg", lambda t: next(segs))
    assert v.chat.asked[0] == "what is the capital of france"
    assert spoken[:2] == ["Volume up.", "Paris."]



def test_hindi_command_is_heard_again_and_runs_the_english_command():
    v, spoken, f = make(["hey vini garbled english words"])
    v.multi = FakeMulti(["हे विनी, आवाज़ बढ़ाओ"])
    v.on_segment("seg", lambda t: None)
    assert spoken == ["Volume up."] and v.chat.asked == [] and v.multi.calls == [("seg", "hi")]


def test_hindi_question_goes_to_claude_with_the_better_transcript():
    v, spoken, f = make(["hey vini garbled words here"])
    v.multi = FakeMulti(["आसमान नीला क्यों", "हे विनी आसमान नीला क्यों है"])           # Hindi pass is not a command, so the auto pass is used
    v.chat = FakeChat(["क्योंकि हवा नीली रोशनी बिखेरती है।"])
    v.on_segment("seg", lambda t: None)
    assert v.chat.asked == ["आसमान नीला क्यों है"] and spoken == ["क्योंकि हवा नीली रोशनी बिखेरती है।"]


def test_without_the_big_model_nothing_changes():
    v, spoken, f = make(["hey vini tell me a joke"])
    v.multi = FakeMulti(None)
    v.on_segment("seg", lambda t: None)
    assert v.chat.asked == ["tell me a joke"] and v.multi.calls == []


def test_hindi_command_said_without_the_wake_word_inside_the_followup_window():
    # the real log: "Lights Bandhguru." (Vi said "light band karo") was ignored in the follow-up window
    v, spoken, f = make(["hey vini volume up", "Aavaz kam karo."])         # (a lights command would try the real bulbs' network, so use volume)
    v.multi = FakeMulti(["आवाज़ कम करो"])
    v.cfg["stt"]["hindi_followup"] = True                       # off by default since 2026-12-18 (movie sound made it act by itself)
    segs = iter(["a", None])
    v.on_segment("seg", lambda t: next(segs))
    assert spoken == ["Volume up.", "Volume down."] and v.chat.asked == []


def test_followup_noise_that_is_not_a_hindi_command_does_nothing():
    v, spoken, f = make(["hey vini volume up", "some tv talk"])
    v.multi = FakeMulti(["यह कोई आदेश नहीं है"])
    segs = iter(["a", None])
    v.on_segment("seg", lambda t: next(segs))
    assert spoken == ["Volume up."] and v.chat.asked == []


def test_two_half_right_listens_together_make_a_hindi_command():
    # live: Hindi pass heard "अपने बंद करो", auto pass heard "TV." for "टीवी बंद करो"
    v, spoken, f = make(["hey vini garbled"])
    v.multi = FakeMulti(["अपने बंद करो", "TV."])
    v.on_segment("seg", lambda t: None)
    assert spoken == ["Turning the TV off."]


def test_music_label_after_the_wake_is_skipped_and_the_real_command_still_runs():
    # the real log: wake, then "[Music]" (the chime), and the command said a moment later was lost
    v, spoken, f = make(["Vini.", "[Music]", "volume up"])
    segs = iter(["a", "b", None])
    v.on_segment("seg", lambda t: next(segs))
    assert spoken[:1] == ["Volume up."]


def test_the_log_keeps_what_vini_did_and_answered_when_debug_transcripts_are_on(capsys):
    v, spoken, f = make(["unused"])
    v.cfg = {**v.cfg, "debug": {"log_transcripts": True}}
    v.handle_command("volume up")
    v.phone_say("mute")
    out = capsys.readouterr().out
    assert "action=volume_up {'steps': 1}" in out and "said[mac]: " in out and "said[phone]: " in out
    v.cfg = {**v.cfg, "debug": {"log_transcripts": False}}
    v.handle_command("volume up")
    out = capsys.readouterr().out
    assert "action=volume_up" in out and "{'steps'" not in out and "said[" not in out


def test_hindi_in_the_followup_window_is_off_by_default_so_movie_sound_cannot_act():
    v, spoken, f = make(["hey vini volume up", "[Music]"])
    v.multi = FakeMulti(["आवाज़ बंद करो।"])                      # what Whisper invents from music when primed with Hindi commands
    segs = iter(["a", None])
    v.on_segment("seg", lambda t: next(segs))
    assert spoken == ["Volume up."] and v.multi.calls == []


# ---- listen modes (2026-12-18): replay of what movie sound did, with the "Hey Vini only while the TV plays" and "always" modes

def _mode(mode, media):
    v, spoken, f = make(["hey vini volume up", "Aavaz kam karo.", "volume up"])
    v.cfg["wake"] = {**v.cfg["wake"], "mode": mode}
    v.tv.media_state = lambda: media
    return v, spoken


def test_default_mode_keeps_the_followup_window():
    v, spoken = _mode("default", "PLAYING")
    assert v.ambient_ok()


def test_tv_playing_mode_needs_the_wake_word_while_the_movie_plays():
    for media in ("PLAYING", "BUFFERING", "UNKNOWN"):
        v, spoken = _mode("tv_playing", media)
        assert not v.ambient_ok(), media
    for media in ("PAUSED", "IDLE"):
        v, spoken = _mode("tv_playing", media)
        assert v.ambient_ok(), media


def test_strict_mode_always_needs_the_wake_word():
    for media in ("PLAYING", "PAUSED", "IDLE"):
        v, spoken = _mode("strict", media)
        assert not v.ambient_ok()


def test_movie_dialogue_without_the_wake_word_does_nothing_while_the_movie_plays():
    for mode in ("tv_playing", "strict"):
        v, spoken = _mode(mode, "PLAYING")
        v.transcribe = lambda a: "skip back thirty seconds"           # an ambient command in dialogue ("seek")
        assert v.on_segment("seg", lambda t: None) is False and spoken == []


def test_after_a_command_there_is_no_followup_window_while_the_movie_plays():
    v, spoken = _mode("tv_playing", "PLAYING")
    segs = iter(["a"])
    v.on_segment("seg", lambda t: next(segs, None))
    assert spoken == ["Volume up."]                                   # the follow-up clip "Aavaz kam karo." was never listened to
