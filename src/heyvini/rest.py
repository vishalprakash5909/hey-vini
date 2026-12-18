"""Rest mode (Vi, 2026-12-18): "shut up Vini" puts Vini to rest; "activate Vini" brings her back.

While resting Vini still listens and still logs everything (heard / said, 7-day retention) but acts on nothing and answers nothing,
except the activate phrases. The mode is kept in state/rest.json so a reload (or a self-fix reload) does not wake her in the middle of a movie.
Phrases need the NAME ("Vini") unless Vini was just woken with "Hey Vini": movie dialogue seldom has both the name and the phrase.
"""
import json
import random
import re
from pathlib import Path

NAME = r"(?:v[iey]+n+[iey]+|w[iey]+n+[iey]+|veeni|विनी|वीनी|विन्नी|वीनि|विनि)"
SLEEP_EN = (r"(?:shut\s?up|be quiet|quiet down|good\s?bye|bye bye|take (?:a |some )?(?:break|rest)|go (?:offline|to sleep|silent)|"
            r"stop listening|go to rest|sleep now|rest now|mute yourself)")
SLEEP_HI = r"(?:chup|choop|chhup|chup\s?ho|chup\s?raho|chup\s?karo|चुप|चुप\s?हो|चुप\s?रहो|चुप\s?करो|so\s?ja+o|so\s?ja+|सो\s?जाओ|सो\s?जा|आराम\s?करो|aaraam\s?karo|aram\s?karo)"
WAKE_EN = (r"(?:activate|activated|reactivate|come(?:s)? (?:on )?back|good morning|welcome back|w[ae]ke? ?up|wake|v[ie]kk?op|vekk?op|go online|back online|online|"
           r"i'?m back|are you there|hello again|rise and shine|you can (?:talk|speak) now)")
WAKE_HI = r"(?:वापस\s?आओ|उठो|उठ\s?जाओ|उठ\s?जा|जागो|जाग\s?जाओ|जाग\s?जा|वापस\s?आ\s?जाओ|wapas\s?aa?o|uth\s?ja+o|uth\s?ja|utho|jaa?go|jag\s?ja+o|jag\s?ja|सुप्रभात|suprabhat|नमस्ते|namaste|namaskar|नमस्कार)"

SLEEP_REPLIES_EN = [
    "Alright Vi, I am going to take some rest now. I'll be back whenever you need me.",
    "Okay Vi, I'm tiptoeing away. Say the word and I'll be right back.",
    "Going quiet now. I'll still be here if you need me, just sleepy.",
    "Nighty night, Vi. Wake me when you want me.",
    "Okay okay, shushing now. Call me when you miss me.",
    "Resting mode on. Enjoy your show, Vi.",
    "Taking a little nap. I'm only a hello away.",
    "Sure Vi, off I go for a cosy break.",
    "Zipping my lips. Wake me up whenever.",
    "Got it, I'll be quiet as a mouse. See you soon, Vi.",
]
SLEEP_REPLIES_HI = [
    "ठीक है Vi, मैं थोड़ा आराम करती हूँ। जब ज़रूरत हो, बुला लेना।",
    "अच्छा Vi, मैं चुप हो गई। जब मन करे, आवाज़ दे देना।",
    "चलो, मैं थोड़ी देर सो जाती हूँ। मुझे जगा देना।",
    "ठीक है, शुभ रात्रि Vi। जब चाहो वापस बुला लेना।",
]
WAKE_REPLIES_EN = [
    "I'm back, Vi! Did you miss me?",
    "Good to be back, Vi. What shall we do?",
    "Ta-da, I'm awake and ready when you are.",
    "Hello again, Vi. All rested and listening.",
    "Back on duty, Vi. Tell me what you need.",
    "Rise and shine, I'm here. How can I help?",
    "I'm back with fresh energy, Vi. Ready!",
    "There you are! I'm all yours again, Vi.",
    "Miss me? I'm back and ready to help.",
    "Welcome back to me, Vi! What's up?",
]
WAKE_REPLIES_HI = [
    "मैं वापस आ गई Vi! बताओ, क्या करना है?",
    "नमस्ते Vi, मैं जाग गई हूँ। अब बताओ।",
    "वापस आ गई, Vi। मुझे याद किया?",
    "मैं तैयार हूँ Vi, बोलो क्या चाहिए।",
]


def _norm(text):
    t = (text or "").lower()
    t = re.sub(r"[.,!?।\"'’()\[\]\-]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def classify(text, named=False):
    """-> ("sleep"|"wake"|None, "en"|"hi"). `named` = Vini was just woken with "Hey Vini", so the name need not be said again."""
    t = _norm(text)
    if not t or len(t.split()) > 8:                    # a command is short; a film sentence that happens to include the words is not
        return None, "en"
    has_name = bool(re.search(rf"(?<![a-zऀ-ॿ]){NAME}(?![a-zऀ-ॿ])", t))
    if not (has_name or named):
        return None, "en"
    # the phrase and the name must be neighbours-ish: only 'Vini' + the phrase (+ at most two filler words) make up the sentence
    stripped = re.sub(NAME, " ", t)
    stripped = re.sub(r"\b(?:hey|ok|okay|hi|hello|please|now|a|some|for|me|to|you|vi)\b", " ", stripped)
    stripped = re.sub(r"\s+", " ", stripped).strip()
    for kind, en, hi in (("sleep", SLEEP_EN, SLEEP_HI), ("wake", WAKE_EN, WAKE_HI)):
        for lang, pat in (("en", en), ("hi", hi)):
            m = re.fullmatch(rf"(?:\w+ )?{pat}(?: \w+)?", stripped) or re.fullmatch(pat, stripped)
            if m:
                return kind, lang
    return None, "en"


def _near_wake(text):
    """The activate side is forgiving (Vi, 2026-12-19: "I hope that comes back, Vini" and "Have a good work. Come back Vini" were not enough):
    waking her wrongly costs nothing, a missed wake leaves Vi talking to a silent assistant. The phrase and the name must be within 3 words."""
    t = _norm(text)
    if not t or len(t.split()) > 12:
        return None
    for lang, pat in (("en", WAKE_EN), ("hi", WAKE_HI)):
        gap = r"(?:\s+\S+){0,3}?\s+"
        if re.search(rf"(?<!\S){NAME}(?!\S){gap}{pat}(?!\S)|(?<!\S){pat}(?!\S){gap}{NAME}(?!\S)|(?<!\S){NAME}\s+{pat}|{pat}\s+{NAME}", t):
            return lang
    return None


class Rest:
    def __init__(self, path, log=print, rng=None):
        self.path, self.log, self.rng = (Path(path) if path else None), log, rng or random.Random()
        self.asleep = False
        try:
            if self.path:
                self.asleep = bool(json.loads(self.path.read_text()).get("asleep"))
        except (OSError, ValueError):
            pass

    def _save(self):
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"asleep": self.asleep}))
        except OSError:
            pass

    def check(self, text, named=False):
        """Handle `text`. Returns the line to speak when the mode changed, "" if it was an activate/rest phrase that changes nothing,
        or None when the text is not a rest/activate phrase at all."""
        kind, lang = classify(text, named)
        if self.asleep and kind is None:
            near = _near_wake(text)
            if near:
                kind, lang = "wake", near
        if kind == "sleep" and not self.asleep:
            self.asleep = True
            self._save()
            self.log("mode=rest (Vini is resting: listening and logging, no actions)")
            return self.rng.choice(SLEEP_REPLIES_HI if lang == "hi" else SLEEP_REPLIES_EN)
        if kind == "wake" and self.asleep:
            self.asleep = False
            self._save()
            self.log("mode=active (Vini is back)")
            return self.rng.choice(WAKE_REPLIES_HI if lang == "hi" else WAKE_REPLIES_EN)
        if kind:
            return ""                                   # "good morning Vini" while awake, or "shut up Vini" while already resting: nothing to do
        return None


def hears_name(text):
    """True when the sentence contains her name (used for a soft 'I am resting' sound)."""
    return bool(re.search(rf"(?<![a-z\u0900-\u097F]){NAME}(?![a-z\u0900-\u097F])", _norm(text)))
