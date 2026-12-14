import re
from difflib import SequenceMatcher

from .intent import normalize  # noqa: F401  (re-exported for callers)

_HEY = r"(?:hey|hay|hi|a|okay|ok)"


def _clean(t):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z' ]", " ", t.lower())).strip()


def match_wake(text, phrases, threshold=0.8):
    """Return (woke, remainder). `remainder` is whatever was said after the wake phrase (may be '')."""
    t = _clean(text)
    if not t:
        return False, ""
    words = t.split()
    ph = [p.split() for p in phrases]
    for p in ph:
        n = len(p)
        for i in range(0, max(1, len(words) - n + 1)):
            if i > 3:        # the wake phrase must be at the start of the utterance
                break
            cand = " ".join(words[i:i + n])
            if SequenceMatcher(None, cand, " ".join(p)).ratio() >= threshold:
                return True, " ".join(words[i + n:])
    # whisper often fuses it: "heyvini", "hey, winnie"
    m = re.match(r"^(?:\w+ )?(?:hey|hay)\s?(?:vini|vinny|vinnie|winnie|veeni|vinee|vinni)\b(.*)$", t)
    if m:
        return True, m.group(1).strip()
    return False, ""
