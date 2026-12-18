from heyvini import hindi


def test_near_miss_spellings_snap_to_the_closed_list():
    for said, want in [("वाज़ी बढ़ाओ।", "volume up"), ("आवाज बडाओ", "volume up"), ("बढ़ाओ।", "volume up"), ("टीवी बंत करो", "turn off the tv"),
                       ("हलो वी, आवाज़ बंद करो।", "mute"), ("लाइट बढ़ाओ।", "make the lights brighter")]:
        assert hindi.to_command(hindi.strip_wake(said)) == want, said


def test_snapping_never_invents_a_command_from_chatter():
    for t in ["अप्छ़ तुव, नाची रेएज़।", "कुछ और बात", "वो आवाज़ नेटगा।", "आज मौसम कैसा है", "light"]:
        assert hindi.to_command(hindi.strip_wake(t)) is None, t


def test_multi_falls_back_to_the_smaller_model_when_the_big_one_is_missing(tmp_path):
    from heyvini import stt
    (tmp_path / "small.bin").write_bytes(b"x")
    m = stt.Multi({"multi_model": "big.bin", "multi_model_fallback": "small.bin"}, app_dir=tmp_path)
    assert m.available() and m.model.name == "small.bin"
    (tmp_path / "big.bin").write_bytes(b"x")
    assert stt.Multi({"multi_model": "big.bin", "multi_model_fallback": "small.bin"}, app_dir=tmp_path).model.name == "big.bin"


def test_tv_dialogue_and_looping_output_are_not_hindi_commands():
    assert hindi.looks_like_tv_talk("It's a little bit too late, too late.")
    assert not hindi.looks_like_tv_talk("Vazbaral.") and not hindi.looks_like_tv_talk("")
    assert hindi.looks_hallucinated("लाइट बंद करो। लाइट बंद करो।")
    assert not hindi.looks_hallucinated("लाइट बंद करो।") and not hindi.looks_hallucinated("आवाज़ बढ़ाओ। लाइट बंद करो।")


def test_a_bare_app_name_in_the_follow_up_window_is_ignored_but_a_phrase_works():
    from heyvini.main import Vini
    v = Vini.__new__(Vini)
    it = {"action": "open_app", "app": "sonyliv"}
    assert v.too_ambiguous(it, "Sony.") and v.too_ambiguous(it, "Netflix")
    assert not v.too_ambiguous(it, "open Sony Liv") and not v.too_ambiguous(it, "Open Netflix") and not v.too_ambiguous(it, "launch youtube")


def test_sound_labels_and_short_english_never_start_the_hindi_pass():
    for t in ["[Music]", "[Sigh]", "(applause)", "[whooshing]"]:
        assert hindi.is_sound_label(t), t
    assert not hindi.is_sound_label("Vazbaral.") and not hindi.is_sound_label("")
    assert hindi.looks_like_tv_talk("in the last five minutes") and not hindi.looks_like_tv_talk("excuse me")
