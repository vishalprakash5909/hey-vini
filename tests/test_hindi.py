import pytest
from heyvini import hindi as H, speak as S, chat as C, stt as T, intent as I


@pytest.mark.parametrize("text,want", [
    ("टीवी बंद करो", "turn off the tv"), ("टीवी चालू करो", "turn on the tv"), ("tv band karo", "turn off the tv"),
    ("लाइट बंद करो", "turn off the lights"), ("बत्ती जलाओ", "turn on the lights"), ("light band karo", "turn off the lights"),
    ("किचन की लाइट बंद करो", "kitchen lights off"), ("बेडरूम की लाइट चालू करो", "bedroom lights on"),
    ("हॉल की लाइट बंद करो", "living room lights off"), ("लिविंग रून लाइट बंद करो", "living room lights off"), ("बेडरुम की लाइट बंद करो", "bedroom lights off"), ("लाइट धीमी करो", "dim the lights"),
    ("आवाज़ बढ़ाओ", "volume up"), ("आवाज कम करो", "volume down"), ("awaaz badhao", "volume up"), ("volume kam karo", "volume down"),
    ("आवाज़ 10 करो", "volume 10"), ("आवाज़ पांच करो", "volume 5"), ("म्यूट करो", "mute"), ("आवाज़ बंद करो", "mute"), ("अनम्यूट", "unmute"),
    ("यूट्यूब खोलो", "open youtube"), ("नेटफ्लिक्स चलाओ", "open netflix"), ("netflix kholo", "open netflix"),
    ("रोको", "pause"), ("पॉज़ करो", "pause"), ("चलाओ", "play"), ("शुरू करो", "play"),
    ("ऊपर", "move up"), ("नीचे 3", "move down 3"), ("दाएं", "move right"), ("बाएं दो", "move left 2"),
    ("लाई बन्त करो", "turn off the lights"), ("भी बन्त करो", None), ("तीवी बंद करो", "turn off the tv"), ("अवाज़ बढ़ाओ", "volume up"),
    ("वापस", "go back"), ("होम", "go home"), ("अगला एपिसोड", "next episode"), ("सेलेक्ट", "select"),
])
def test_hindi_phrases(text, want):
    assert H.to_command(text) == want


@pytest.mark.parametrize("text", ["आसमान नीला क्यों है", "आज मौसम कैसा है", "भारत की राजधानी क्या है", "tell me a joke", "", "kya haal hai"])
def test_questions_are_not_commands(text):
    assert H.to_command(text) is None


def test_lights_win_over_the_tv_and_long_sentences_are_not_commands():
    assert H.to_command("टीवी की लाइट बंद करो") == "turn off the lights"
    assert H.to_command("मुझे लगता है कि आज टीवी बंद करो या नहीं करो यह तय करना है") is None


@pytest.mark.parametrize("text", ["टीवी बंद करो", "लाइट बंद करो", "आवाज़ बढ़ाओ", "किचन की लाइट बंद करो", "यूट्यूब खोलो", "ऊपर", "रोको"])
def test_every_hindi_command_becomes_a_real_english_intent(text):
    I.LIGHT_ROOMS.clear(); I.LIGHT_ROOMS.update({"kitchen", "bedroom", "living room"})
    assert I.parse(H.to_command(text), {"youtube": "x"}, None)


def test_hindi_text_gets_the_hindi_voice():
    assert S.pick_voice("नमस्ते वीनी, कैसे हैं आप", "", "Lekha") == "Lekha"
    assert S.pick_voice("Hello there", "", "Lekha") == ""
    assert S.pick_voice("Hello there", "Daniel", "Lekha") == "Daniel"
    assert S.pick_voice("मैं TV", "Daniel", "") == "Daniel"


def test_hindi_reply_survives_cleaning_and_is_cut_at_a_danda():
    t = "आसमान नीला दिखता है क्योंकि हवा नीली रोशनी को ज़्यादा बिखेरती है।"
    assert C.clean_reply(t) == t
    long = ("यह एक वाक्य है जो चलता रहता है। " * 30).strip()
    out = C.clean_reply(long, 120)
    assert len(out) <= 120 and out.endswith("।") and "आ" not in "" 


def test_hindi_words_count_as_speech():
    assert C.looks_like_speech("आसमान नीला क्यों है", False)
    assert not C.looks_like_speech("[संगीत]", True)


class FakeServer:
    def __init__(self, ok=True):
        self.ok, self.started, self.stopped, self.alive_ = ok, 0, 0, False

    def start(self):
        self.started += 1
        self.alive_ = self.ok
        return self.ok

    def alive(self):
        return self.alive_

    def transcribe(self, audio, rate=16000):
        return "नमस्ते"

    def stop(self):
        self.stopped += 1
        self.alive_ = False


def test_multi_model_missing_means_unavailable_and_never_starts_a_server(tmp_path):
    made = []
    m = T.Multi({"multi_model": "models/ggml-small.bin"}, factory=lambda: made.append(1), app_dir=tmp_path)
    assert not m.available() and m.transcribe(b"x") == "" and made == []
    assert not T.Multi({}, app_dir=tmp_path).available()


def test_multi_starts_on_demand_and_unloads_when_idle(tmp_path):
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "ggml-small.bin").write_bytes(b"x")
    t, srv = [100.0], FakeServer()
    m = T.Multi({"multi_model": "models/ggml-small.bin", "multi_idle_s": 300}, clock=lambda: t[0], factory=lambda: srv, app_dir=tmp_path)
    assert m.available() and m.transcribe(b"a") == "नमस्ते" and srv.started == 1
    t[0] += 100; m.reap(); assert srv.stopped == 0
    t[0] += 250; m.reap(); assert srv.stopped == 1 and m.srv is None
    assert m.transcribe(b"a") == "नमस्ते" and srv.started == 2            # loads again on the next question


def test_multi_server_failure_falls_back_quietly(tmp_path):
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "ggml-small.bin").write_bytes(b"x")
    m = T.Multi({"multi_model": "models/ggml-small.bin"}, factory=lambda: FakeServer(ok=False), app_dir=tmp_path)
    assert m.transcribe(b"a") == "" and m.srv is None


@pytest.mark.parametrize("text,want", [("हे विनी, आवाज़ बढ़ाओ", "आवाज़ बढ़ाओ"), ("विनी आसमान नीला क्यों है", "आसमान नीला क्यों है"),
                                       ("हे वीनी! टीवी बंद करो", "टीवी बंद करो"), ("आसमान नीला क्यों है", "आसमान नीला क्यों है"),
                                       ("हे विनी", "")])
def test_devanagari_wake_word_is_stripped(text, want):
    assert H.strip_wake(text) == want
