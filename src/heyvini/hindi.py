"""Hindi / Hinglish commands -> the English command Vini already understands (Vi, 2026-12-15).

Whisper writes Hindi in Devanagari; Vi may also say it with English letters ("light band karo"). This is a small, closed
list of everyday phrases. Anything not on the list returns None and goes to Claude as a chat question instead.
The result is an English sentence that still passes through intent.parse(), so nothing here can run anything by itself.
"""
import difflib
import re

NUKTA = "़"
OFF = r"(?:बंद|बन्द|बन्त|बंत|बंध|बन्ध|bandhi|bandhik|बुझा|बुझाओ|बुझाइए|ऑफ|ऑफ़|off|band|bandh|bujha|bujhao|बंद करो|बंद कर दो)"
ON = r"(?:चालू|चालो|चालु|जला|जलाओ|जलाइए|ऑन|on|chalu|chaalu|jala|jalao|शुरू|shuru)"
TV = r"(?:टीवी|तीवी|तिवी|टिवी|टी वी|टेलीविजन|टेलीविज़न|\btv\b|\btee vee\b|television)"
LIGHT = r"(?:लाइट|लाई|लाइ|लाईट|लैट|लाइक्ट|लाईट|लाइट्स|बत्ती|बत्तियां|बत्तियाँ|रोशनी|\blights?\b|\bbatti\b|\broshni\b)"
UP = r"(?:बढ़ा|बढा|बड़ा|बड़ाओ|बड़ाव|बढ़ाव|बढ़ाओ|ज़्यादा|ज्यादा|तेज़|तेज|badha|badhao|zyada|jyada|tez|\bup\b|ऊँचा|ऊंचा)"
DOWN = r"(?:कम|घटा|घटाओ|धीमा|धीमे|धीरे|\bkam\b|\bghata\b|\bdheema\b|\bdheere\b|\bdown\b)"
VOLUME = r"(?:आवाज|आवाज़|अवाज़|अवाज|आवास|अवास|वॉल्यूम|वोल्यूम|volume|awaaz|awaz|\bsound\b)"
APPS = {"youtube": r"(?:यूट्यूब|यूट्युब|यू ट्यूब|youtube|you tube)", "netflix": r"(?:नेटफ्लिक्स|नेटफ़्लिक्स|netflix)",
        "prime video": r"(?:प्राइम वीडियो|प्राइम|amazon prime|prime video|prime)", "hotstar": r"(?:हॉटस्टार|हॉट स्टार|hotstar|hot star)",
        "crunchyroll": r"(?:क्रंचीरोल|क्रंची रोल|crunchyroll)", "zee5": r"(?:ज़ी ?5|जी ?5|zee ?5)"}
ROOMS = {"kitchen": r"(?:रसोई|किचन|kitchen|rasoi)", "bedroom": r"(?:बेडर[ूु]\S*|बेड र[ूु]\S*|शयनकक्ष|सोने के कमरे|bedroom)",
         "living room": r"(?:लिविंग र[ूु]\S*|ड्रॉइंग र[ूु]\S*|ड्राइंग र[ूु]\S*|हॉल|बैठक|living room|drawing room|hall|\bhaal\b)"}
OPEN = r"(?:खोलो|खोल दो|खोलिए|खोलें|चलाओ|लगाओ|लगा दो|kholo|khol do|open|chalao|lagao)"
NUM = {"एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "छः": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10}


def normalize(text):
    t = (text or "").lower().replace(NUKTA, "")
    t = re.sub(r"[.,!?।\"'()\[\]]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _num(t):
    m = re.search(r"\b(\d{1,3})\b", t)
    if m:
        return int(m.group(1))
    for w, n in NUM.items():
        if re.search(rf"(?<!\S){w}(?!\S)", t):             # \b breaks on Devanagari vowel signs, so match whole words by spaces
            return n
    return None


# Whisper small often writes a Hindi word almost right ("वाज़ी" for "आवाज़", "बड़ाओ" for "बढ़ाओ"). Words that are close to a key word are
# snapped to it (spelling only, never a new meaning), then the normal closed list decides. Vi, 2026-12-16: "i have to speak very very clearly".
KEYWORDS = ["आवाज", "बढ़ाओ", "कम", "घटाओ", "बंद", "चालू", "लाइट", "टीवी", "म्यूट", "यूट्यूब", "नेटफ्लिक्स", "करो", "खोलो", "चलाओ", "रोको", "वापस", "बत्ती",
            "किचन", "बेडरूम", "हॉल", "अगला", "पिछला", "एपिसोड", "धीमा", "तेज", "शुरू", "होम", "ऊपर", "नीचे", "प्राइम", "हॉटस्टार"]
_KEYMAP = {normalize(k): k for k in KEYWORDS}


def snap(text, cutoff=0.74):
    """Replace near-miss spellings of key Hindi words (one word at a time); words with no close match stay as they are."""
    out = []
    for w in normalize(text).split():
        if len(w) >= 3 and w not in _KEYMAP and re.search(r"[\u0900-\u097F]", w):
            m = difflib.get_close_matches(w, list(_KEYMAP), n=1, cutoff=cutoff)
            if m:
                w = _KEYMAP[m[0]]
        out.append(w)
    return " ".join(out)


def to_command(text):
    """A Hindi/Hinglish sentence -> an English command string, or None. Tries the exact words first, then with near-miss spellings snapped."""
    cmd = _to_command(text)
    if cmd:
        return cmd
    snapped = snap(text)
    return _to_command(snapped) if snapped != normalize(text) else None


def _to_command(text):
    t = normalize(text)
    if not t or len(t.split()) > 9:
        return None
    # lights first, so "लाइट बंद करो" never turns the TV off
    if re.search(LIGHT, t):
        room = next((name for name, pat in ROOMS.items() if re.search(pat, t)), "")
        if re.search(OFF, t):
            return f"{room} lights off".strip() if room else "turn off the lights"
        if re.search(ON, t):
            return f"{room} lights on".strip() if room else "turn on the lights"
        if re.search(r"(?:कम|घटा|धीमा|dim|\bkam\b)", t):
            return f"dim the {room} lights" if room else "dim the lights"
        if re.search(r"(?:तेज|ज्यादा|ज़्यादा|बढ़ा|बढा|बड़ा|bright|\btez\b|\bbadha)", t):
            return f"make the {room} lights brighter" if room else "make the lights brighter"
        return None
    if re.search(TV, t):
        if re.search(OFF, t):
            return "turn off the tv"
        if re.search(ON, t):
            return "turn on the tv"
    if re.search(r"(?:अनम्यूट|अन म्यूट|unmute)", t) or re.search(VOLUME + r".*" + ON, t):
        return "unmute"
    if re.search(r"(?:म्यूट|mute|\bchup\b|चुप)", t) or re.search(VOLUME + r".*" + OFF, t):
        return "mute"
    if re.search(VOLUME, t):
        n = _num(t)
        if n is not None and re.search(r"(?:करो|कर दो|\bkaro\b|\bkar do\b|\bset\b|पर)", t):
            return f"volume {n}"
        if re.search(UP, t):
            return "volume up"
        if re.search(DOWN, t):
            return "volume down"
        return None
    for name, pat in APPS.items():
        if re.search(pat, t) and re.search(OPEN, t):
            return f"open {name}"
    if re.search(r"(?:अगला एपिसोड|अगला एपीसोड|next episode|agla episode)", t):
        return "next episode"
    if re.search(r"(?:पिछला एपिसोड|previous episode|pichla episode)", t):
        return "previous episode"
    words = t.split()
    if len(words) <= 3 and not re.search(LIGHT + "|" + TV, t):
        if re.search(UP, t):                                    # a bare "बढ़ाओ" after the wake word means louder
            return "volume up"
        if re.search(r"(?:घटा|घटाओ|धीमा)", t):
            return "volume down"
    if len(words) <= 4:
        if re.search(r"(?:रोको|रुको|ठहरो|पॉज|पॉज़|pause|\broko\b|\bruko\b)", t):
            return "pause"
        if re.search(r"(?:चलाओ|प्ले|\bplay\b|\bchalao\b|शुरू करो|शुरू कर दो|जारी रखो|\bshuru karo\b|\bresume\b)", t):
            return "play"
        if re.search(r"(?:सेलेक्ट|चुनो|चुनिए|क्लिक|\bselect\b|\bclick\b|\bchuno\b)", t):
            return "select"
        if re.search(r"(?:होम|\bhome\b|घर जाओ)", t):
            return "go home"
        if re.search(r"(?:वापस|पीछे|बैक|\bback\b|\bwapas\b|\bpeeche\b)", t):
            return "go back"
        for pat, word in ((r"(?:ऊपर|\bupar\b|\bup\b)", "up"), (r"(?:नीचे|\bneeche\b|\bniche\b|\bdown\b)", "down"),
                          (r"(?:दाएं|दाएँ|दाहिने|दायीं|दाईं|\bdaayein\b|\bdayen\b|\bright\b)", "right"),
                          (r"(?:बाएं|बाएँ|बायीं|बाईं|\bbaayein\b|\bbayen\b|\bleft\b)", "left")):
            if re.search(pat, t):
                n = _num(t)
                return f"move {word} {n}" if n else f"move {word}"
    return None


WAKE_DEVANAGARI = re.compile(r"^\W*(?:(?:हे|हेय|हेई|हैलो|हेलो|हलो|हल्लो|ओके|ऐ|ए|अरे)\s+)?(?:विनी|वीनी|विन्नी|वीनि|विनि|वीनिए|वी|वीनी,|वीनि)\W*", re.U)


def strip_wake(text):
    """Whisper writes "Hey Vini" in Devanagari when it hears Hindi ("हे विनी"): take that off the front of the sentence."""
    return WAKE_DEVANAGARI.sub("", (text or "").strip(), count=1).strip()


# Whisper is told what Hindi to expect: with this prompt it writes "लाइट बंद करो" instead of "लाई बन्त करो" (measured, 2026-12-15).
HINDI_PROMPT = "हे विनी, टीवी बंद करो। लाइट बंद करो। किचन की लाइट चालू करो। आवाज़ बढ़ाओ। आवाज़ कम करो। यूट्यूब खोलो। नेटफ्लिक्स चलाओ।"


def is_sound_label(text):
    """"[Music]", "[Sigh]", "(applause)": Whisper's label for non-speech. The Hindi prompt turns such noise into "आवाज़ बंद करो" (2026-12-18)."""
    return bool(re.fullmatch(r"\s*[\[\(][^\]\)]*[\]\)]\W*", text or ""))


def looks_like_tv_talk(english, min_words=4):
    """True when the quick English pass heard a real English sentence (4+ plain words): that is TV dialogue, not a mis-heard Hindi command
    (the English model turns a Hindi command into 1-3 odd words, e.g. "Vazbaral")."""
    words = re.findall(r"[A-Za-z']+", english or "")
    return len(words) >= min_words


def looks_hallucinated(hindi_text):
    """Whisper loops on noise and repeats one sentence ("लाइट बंद करो। लाइट बंद करो।"); a spoken command is said once."""
    parts = [normalize(x) for x in re.split(r"[।.!?]+", hindi_text or "")]
    parts = [x for x in parts if x]
    return len(parts) >= 2 and len(set(parts)) < len(parts)


ROMAN_HINDI = re.compile(r"\b(karo|kar do|kardo|band|bandh|bund|chalu|chaalu|bujha|bujhao|batti|awaaz|awaz|aawaz|badhao|badha|kam karo|kholo|khol do|chalao|lagao|roko|ruko|wapas|agla|pichla|tez|dheema|zyada|jyada|kya|kyun|kaise|mujhe|batao|bata do|hai|nahi|haan|acha|accha|theek|thik)\b", re.I)


def clearly_english(text):
    """A plain English sentence (4+ English words, no Devanagari, no romanised Hindi words): the quick English model got it right, so the big
    multilingual model need not hear it again. Hindi said in Roman letters ("light band karo") is NOT clearly English."""
    t = text or ""
    if re.search(r"[\u0900-\u097F]", t) or ROMAN_HINDI.search(t):
        return False
    return len(re.findall(r"[A-Za-z']+", t)) >= 4
