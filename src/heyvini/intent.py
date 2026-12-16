"""Rules-first intent parser, local LLM fallback. Pure functions: easy to test.

An intent is a dict {"action": str, ...args}. Allowed actions are in ACTIONS; anything else is rejected,
so neither a rule bug nor the LLM can make the TV do something outside this list.
"""
import json
import re
import urllib.request

ACTIONS = {"power_on", "power_off", "open_app", "search", "volume_up", "volume_down", "volume_set",
           "mute", "unmute", "pause", "play", "home", "back", "help", "select", "dpad", "type", "backspace", "enter", "play_title", "restart", "seek", "seek_to", "screen_task", "lights", "fix_request"}

_NUM = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
        "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
        "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80,
        "ninety": 90, "hundred": 100}


def normalize(text):
    t = text.lower().strip()
    t = re.sub(r"[^a-z0-9 ']", " ", t)
    t = re.sub(r"\b(please|vini|vinny|winnie|hey|ok|okay)\b", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _number(s):
    m = re.search(r"\b(\d{1,3})\b", s)
    if m:
        return int(m.group(1))
    total, seen = 0, False
    for w in s.split():
        if w in _NUM:
            total += _NUM[w]; seen = True
    return total if seen else None


def _vol_set(n):
    """A level above 100 is a mis-heard number ("to fifteen" -> "215"): refuse instead of blasting the TV."""
    return {"action": "volume_set", "level": n} if n is not None and 0 <= n <= 100 else None


_SAFE_TEXT = re.compile(r"[^A-Za-z0-9 .,@_+:/'?!#-]")


def clean_typed(text):
    """Only plain characters go to `adb shell input text` (it re-parses its argument; other scripts do not type anyway)."""
    t = _SAFE_TEXT.sub("", text).strip()
    t = re.sub(r"\s+", " ", t)
    return t[:120]


def parse_typing(text):
    m = re.match(r"^\s*(?:please\s+)?(?:type|write|enter text|enter|input|spell)\s+(?:in\s+|the text\s+)?(.+?)\s*$", text, re.I)
    if m:
        q = clean_typed(m.group(1).rstrip(".!? "))
        if q and q.lower() not in ("ok", "okay", "select"):
            return {"action": "type", "text": q}
    return None


_UNIT = {"hour": 3600, "hours": 3600, "hr": 3600, "hrs": 3600, "minute": 60, "minutes": 60, "min": 60, "mins": 60,
         "second": 1, "seconds": 1, "sec": 1, "secs": 1}


def parse_duration(t):
    """'1 hour 5 minutes', 'ten minutes', 'half an hour', 'a minute', 'minute 30', 'the 45 minute mark' -> seconds."""
    t = t.lower().replace("-", " ")
    if re.search(r"\bhalf an? hour\b", t):
        return 1800
    total, found = 0, False
    for m in re.finditer(r"\b(\d+(?:\.\d+)?|an?|" + "|".join(_NUM) + r")\s*(hours?|hrs?|minutes?|mins?|seconds?|secs?)\b", t):
        q = m.group(1)
        n = 1 if q in ("a", "an") else float(q) if q[0].isdigit() else _NUM[q]
        total += n * _UNIT[m.group(2)]
        found = True
    if not found:                                   # "minute 30", "minute mark 45", "second 90"
        m = re.search(r"\b(minute|min|second|sec|hour)\s+(?:mark\s+)?(\d+)\b", t)
        if m:
            return int(m.group(2)) * _UNIT[m.group(1)]
    return int(total) if found else None


# Many ways to say the same thing (Vi: "for every command have options").
_ABS = r"(?:go|jump|skip|seek|move|play|start|resume|forward|fast forward|advance|take me|continue|watch|begin|wind|rewind|back)"
_REL_FWD = r"(?:skip|forward|fast forward|go forward|move forward|jump forward|skip forward|ahead|skip ahead|go ahead|advance|fast forward by|forward by)"
_REL_BACK = r"(?:rewind|go back|skip back|move back|backward|backwards|back|jump back|skip backward|go backward|reverse|rewind by)"


_N = r"(\d{1,3}|" + "|".join(k for k in _NUM if k != "hundred") + r")"


def _n(tok):
    return int(tok) if tok.isdigit() else _NUM[tok]


LIGHT_ROOMS = set()          # filled from config at startup (names/rooms of the bulbs): "bedroom lights off"


TENS_WORDS = {"ten": 10, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100, "one hundred": 100}


def parse_lights(raw):
    """"turn off the lights", "bedroom lights to 40 percent", "make the lights blue", "movie mode", "dim the lights"."""
    from .lights import SCENES, COLORS, TEMPS
    words = set(raw.split())
    has_light = bool(words & {"light", "lights", "lamp", "lamps", "bulb", "bulbs"}) or bool(re.search(r"\blights? (on|off)\b", raw))
    room = next((r for r in sorted(LIGHT_ROOMS, key=len, reverse=True) if re.search(rf"\b{re.escape(r)}\b", raw)), None)
    if room and not has_light and not re.search(r"\b(on|off|dim|bright|brighter|dimmer|warm|cool|red|green|blue|yellow|orange|purple|pink|cyan|magenta|white|mode)\b", raw):
        return None
    scene = next((k for k in sorted(SCENES, key=len, reverse=True) if re.search(rf"\b{k}\b", raw)), None)
    mode_words = bool(re.search(r"\b(mode|scene|lights?|lighting|ambience|vibe)\b", raw))
    if scene and mode_words and (has_light or re.search(r"\bmode\b|\bscene\b", raw)) and not re.search(r"\b(play|open|watch)\b", raw):
        return {"action": "lights", "op": "scene", "value": scene, **({"room": room} if room else {})}
    if not (has_light or room):
        return None
    r = {"room": room} if room else {}
    if re.search(r"\b(off|out)\b", raw) and not re.search(r"\bturn (it )?on\b", raw):
        return {"action": "lights", "op": "power", "value": False, **r}
    if re.search(r"\bon\b", raw) and not re.search(r"\b(percent|%)\b|\bto \d", raw):
        return {"action": "lights", "op": "power", "value": True, **r}
    # "dining light 30%" arrives as "dining light 30" (the % sign is stripped), so a bare number next to a light is a brightness too
    m = re.search(r"\b(\d{1,3})\b", raw)
    if m:
        return {"action": "lights", "op": "bright", "value": min(100, int(m.group(1))), **r}
    wm = re.search(r"\b(" + "|".join(sorted(TENS_WORDS, key=len, reverse=True)) + r")\b(?: (percent|per cent))?", raw)
    if wm:
        return {"action": "lights", "op": "bright", "value": TENS_WORDS[wm.group(1)], **r}
    if re.search(r"\b(half)\b", raw):
        return {"action": "lights", "op": "bright", "value": 50, **r}
    if re.search(r"\b(full|max|maximum|brightest)\b", raw):
        return {"action": "lights", "op": "bright", "value": 100, **r}
    if re.search(r"\b(dim|dimmer|lower|darker|reduce|decrease)\b", raw):
        return {"action": "lights", "op": "bright_rel", "value": -25, **r}
    if re.search(r"\b(bright|brighter|brighten|increase|raise|higher)\b", raw):
        return {"action": "lights", "op": "bright_rel", "value": 25, **r}
    for k in sorted(TEMPS, key=len, reverse=True):
        if re.search(rf"\b{k}\b", raw):
            return {"action": "lights", "op": "temp", "value": TEMPS[k], **r}
    for c in COLORS:
        if re.search(rf"\b{c}\b", raw):
            return {"action": "lights", "op": "color", "value": c, **r}
    return None


def parse_series(raw):
    """Series navigation (Vi: "how do I navigate what season and episode"): next/previous episode, episode N, season N."""
    if re.fullmatch(r"(?:play |go to |watch |skip to |put on )?(?:the )?next (?:episode|ep|one)(?: please)?", raw):
        return ("NEXT: Go to the NEXT episode of the series that is playing: show the player controls (press select once if none are visible), "
                "then press the Next Episode button. Stop when the next episode has started.")
    if re.fullmatch(r"(?:play |go to |watch |go back to )?(?:the )?(?:previous|last|prior|earlier) (?:episode|ep)(?: please)?", raw):
        return ("Go to the PREVIOUS episode of the series that is playing: open the series episode list from the player controls or the "
                "series page, choose the episode just before the current one and play it.")
    season = episode = None
    m = re.search(rf"\bs(?:eason)? ?{_N}\b", raw)
    if m:
        season = _n(m.group(1))
    m = re.search(rf"\be(?:pisode|p)? ?{_N}\b", raw)
    if m:
        episode = _n(m.group(1))
    if season is None and episode is None:
        return None
    if not re.search(r"\b(season|episode|ep|s\d|e\d)", raw):
        return None
    if not re.match(r"(?:play|watch|go to|open|start|put on|skip to|jump to|switch to|take me to|show)?\s*(?:me )?(?:the )?(?:s ?\d+|e ?\d+|season|episode|ep)\b", raw):
        return None
    what = (f"season {season} episode {episode}" if season and episode else f"episode {episode}" if episode else f"season {season}")
    return (f"In the series that is playing or whose page is open, play {what}: open the episode list (player controls or the series page), "
            f"choose {'season ' + str(season) + ' if needed, then ' if season else ''}{'episode ' + str(episode) + ', ' if episode else 'the first episode, '}and start playing it. "
            "Stop (done) when it is playing; if it does not exist say so (cannot).")


def parse_media_seek(raw):
    if re.match(r"(?:play|watch|put on)\s+(?!it\b|this\b|that\b|from\b|the (?:movie|show|video|episode)\b)\w+", raw) and \
            re.search(r"\bfrom (?:the )?(?:beginning|start|top)$", raw):
        return None                       # "play Doctor Strange from the beginning" is a title search with restart
    if re.search(r"\b(from (?:the )?(?:beginning|start|top)|start over|restart|play again|from scratch|beginning of|the beginning|go to (?:the )?(?:start|top))\b", raw):
        return {"action": "restart"}
    d = parse_duration(raw)
    if d is None:
        return None
    # Vi's rule: "forward/back ..." always move FROM THE CURRENT POINT, "go to / play from ..." is an ABSOLUTE time.
    absolute = (r"\b(go to|go at|jump to|jump at|seek|play from|play at|start from|start at|take me to|resume from|continue from|"
                r"move to|skip to|go back to|wind to|begin at|begin from|watch from)\b")
    if re.search(absolute, raw) or re.match(r"(?:at|from|to)\b", raw):
        return {"action": "seek_to", "seconds": d}
    if re.search(rf"\b{_REL_BACK}\b", raw) and not re.search(r"\b(forward|ahead)\b", raw):
        return {"action": "seek", "seconds": -d}
    if re.search(rf"\b{_REL_FWD}\b", raw):
        return {"action": "seek", "seconds": d}
    if re.search(r"\b(minute|min|second|sec|hour)\s+(?:mark\s+)?\d+\b", raw):
        return {"action": "seek_to", "seconds": d}
    return None


LANGS = "hindi|english|tamil|telugu|kannada|malayalam|bengali|marathi|gujarati|punjabi|urdu|japanese|korean|spanish|french|german|chinese|original"
_TV = r"(?:the )?(?:tv|television)"
# (regex that must match the WHOLE phrase, action). Several ways to say each command (Vi: "options for every command").
VARIANTS = [
    (rf"(?:turn|switch) (?:it )?(?:off|on) (?:the )?sound|turn (?:the )?sound (?:off|on)|sound (?:off|on)|no sound|be quiet|silence|mute(?: {_TV})?", None),
    (rf"unmute(?: {_TV})?|sound back(?: on)?|bring (?:back )?(?:the )?sound(?: back)?|restore (?:the )?sound|turn (?:on )?(?:the )?sound(?: back)?(?: on)?", "unmute"),
    (rf"shut ?down(?: {_TV})?|(?:put )?{_TV} (?:to )?sleep|sleep(?: {_TV}| mode)?|power off(?: {_TV})?|{_TV} off|(?:turn|switch) (?:{_TV} |it )?off(?: {_TV})?", "power_off"),
    (rf"wake(?: up)?(?: {_TV})?|start {_TV}|power on(?: {_TV})?|{_TV} on|(?:turn|switch) (?:{_TV} |it )?on(?: {_TV})?", "power_on"),
    (r"turn (?:it )?up|more volume|bump(?: up)? (?:the )?volume|(?:make it )?louder|up (?:the )?volume|volume (?:up|higher|increase)", "volume_up"),
    (r"turn (?:it )?down|less volume|(?:make it )?(?:quieter|softer)|down (?:the )?volume|volume (?:down|lower|decrease)", "volume_down"),
    (r"pause(?: it| (?:the )?(?:video|movie|show))?|stop(?: it)?|hold on|wait|freeze", "pause"),
    (r"play(?: it| (?:the )?(?:video|movie|show))?|unpause|keep playing|start playing|resume playing|go on|continue(?: playing)?", "play"),
    (r"home(?: screen)?|main screen|go (?:to )?(?:the )?home(?: screen)?|take me home|back to (?:the )?home(?: screen)?", "home"),
    (r"back|go back|previous screen|go (?:to )?(?:the )?previous(?: screen)?|return|step back|go one step back", "back"),
    (r"confirm|choose|accept", "select"),
]


def parse_variants(raw):
    for pat, action in VARIANTS:
        if re.fullmatch(pat, raw):
            if action is None:                       # the first row: mute family; "sound on"/"turn on the sound" are unmute
                return {"action": "unmute"} if re.search(r"\bon\b", raw) else {"action": "mute"}
            return {"action": action, **({"steps": 1} if action in ("volume_up", "volume_down") else {})}
    return None


def parse_rules(text, apps):
    typed = parse_typing(text)
    if typed:
        return typed
    raw = re.sub(r"[^a-z0-9 ]", " ", text.lower())
    raw = re.sub(r"\b(please|vini|vinny|winnie|hey)\b", " ", raw)
    raw = re.sub(r"\s+", " ", raw).strip()
    if re.fullmatch(r"(?:(?:please )?fix (?:this|that|it|yourself)(?: now)?|(?:that|it) (?:did not|didn t|didnt|does not|doesn t|doesnt) work|(?:that|it) was wrong|you got (?:that|it) wrong|that s not what i asked|that is not what i asked|report (?:this|a problem|a bug|an issue|that)|something (?:is|went) wrong)", raw):
        return {"action": "fix_request"}              # saved for Claude to fix (see fixreq.py)
    # on-screen navigation (normalize() drops "ok"/"okay", so look at the raw words first)
    lights = parse_lights(raw)
    if lights:
        return lights
    seek = parse_media_seek(raw)
    if seek:
        return seek
    series = parse_series(raw)
    if series:
        return {"action": "screen_task", "goal": series, **({"fast": "next"} if series.startswith("NEXT:") else {})}
    if re.fullmatch(r"(?:press |hit )?(?:backspace|delete|delete that|erase|clear)(?: (\w+))?(?: letters?| characters?)?", raw):
        n = _number(raw) or 1
        return {"action": "backspace", "steps": max(1, min(40, n))}
    if re.fullmatch(r"(?:press |hit )?(?:enter|submit|search it|go|done|send it)", raw):
        return {"action": "enter"}
    if re.fullmatch(r"(?:press |hit |click )?(?:ok|okay|select|enter|click|choose this|choose it|this one|resume|continue watching|resume watching)(?: it| this| that| here| on it| on this| button)?", raw):
        return {"action": "select"}
    rep = re.fullmatch(r"(?:move |go |scroll |swipe )?((?:up|down|left|right)(?: (?:up|down|left|right))+)", raw)
    if rep:                                   # "right right right" = 3 steps, only when all words are the same direction
        words = rep.group(1).split()
        if len(set(words)) == 1 and len(words) <= 10:
            return {"action": "dpad", "dir": words[0], "steps": len(words)}
    m = re.fullmatch(r"(?:move |go |scroll |swipe )?(up|down|left|right)(?: (\w+))?(?: times?)?", raw)
    if m and m.group(2) not in ("up", "down", "left", "right"):
        n = _number(m.group(2) or "") or 1
        return {"action": "dpad", "dir": m.group(1), "steps": max(1, min(10, n))}
    var = parse_variants(raw)
    if var:
        return var
    t = normalize(text)
    if not t:
        return None
    # power
    if re.search(r"\b(turn|switch|power|shut)\b.*\boff\b|\b(off|shut down|shutdown)\b.*\b(tv|television)\b|\b(tv|television) off\b|\bgo to sleep\b", t):
        return {"action": "power_off"}
    if re.search(r"\b(turn|switch|power)\b.*\bon\b|\b(wake up|start)\b.*\b(tv|television)\b|\b(tv|television) on\b", t) \
            and "volume" not in t and "mute" not in t:
        return {"action": "power_on"}
    # search (before open-app, so "search youtube for x" is not just "open youtube")
    m = re.search(r"\b(?:search|look up|find|play)\b (?:for )?(.+?)(?: (?:on|in) (youtube))?$", t)
    if m and (m.group(2) or t.startswith("search")):
        q = m.group(1).strip()
        q = re.sub(r"^(?:youtube )?(?:for )", "", q).strip()
        q = re.sub(r" on youtube$", "", q).strip()
        if q and q not in ("youtube",):
            return {"action": "search", "app": "youtube", "query": q}
    # volume
    if re.search(r"\bunmute\b", t):
        return {"action": "unmute"}
    if re.search(r"\bmute\b|\bsilence\b", t):
        return {"action": "mute"}
    if re.search(r"\bvolume\b", t) or re.search(r"\b(louder|quieter|softer)\b", t):
        if re.search(r"\b(set|to|at)\b", t) and _number(t) is not None and not re.search(r"\b(up|down)\b", t):
            return _vol_set(_number(t))
        if re.search(r"\b(up|raise|increase|louder|higher)\b", t):
            return {"action": "volume_up", "steps": _number(t) if _number(t) and _number(t) <= 10 else 1}
        if re.search(r"\b(down|lower|decrease|quieter|softer|reduce)\b", t):
            return {"action": "volume_down", "steps": _number(t) if _number(t) and _number(t) <= 10 else 1}
        if _number(t) is not None:
            return _vol_set(_number(t))
    # media
    if re.search(r"\b(pause|stop)\b", t):
        return {"action": "pause"}
    if re.search(r"\b(continue|play|unpause)\b$", t) or t == "play":
        return {"action": "play"}
    if re.search(r"\b(go )?home\b", t) and not any(a in t.split() for a in apps):
        return {"action": "home"}
    if re.search(r"\bgo back\b|^back$", t):
        return {"action": "back"}
    if re.search(r"\bwhat can you do\b|\bhelp\b", t):
        return {"action": "help"}
    # things that need Claude to look at the TV screen (audio language, "what language is this")
    m = re.search(r"\b(?:change|switch|set|put|make|use|play|go)\b.*\b(?:audio|language|dub(?:bed|bing)?|sound ?track)\b.*?\b(?:to|in)\b (?:the )?([a-z]+)(?: language| audio)?$", raw) \
        or re.search(r"\b(?:audio|language|dub(?:bed|bing)?)\b (?:to |in )?(?:the )?(" + LANGS + r")(?: language| audio)?$", raw) \
        or re.search(r"\b(" + LANGS + r") (?:audio|language|dub(?:bed|bing)?)$", raw) \
        or re.match(r"(?:play|watch|put it|switch|change|make it|set it|set|go|speak)(?: it)?(?: to| in)? (" + LANGS + r")(?: please)?$", raw)
    if m and m.group(1) in LANGS.split("|"):
        return {"action": "screen_task", "goal": f"Change the audio language of the video that is playing to {m.group(1).capitalize()}. "
                                                 f"Use the player's Audio or Language menu, choose {m.group(1).capitalize()}, then close the menu."}
    if re.search(r"\bwhat(?:'s| is)? (?:the )?(?:audio )?language\b.*\b(this|it|playing|now)\b|\bwhich language\b|\bwhat language\b", raw):
        return {"action": "screen_task", "goal": "Tell the user which audio language the video seems to be playing, and which other audio languages are offered, if the player menu shows them. If you cannot tell from the screen, say so. Do not press anything unless needed to show the menu; then use done.", "ask": True}
    # open app: "open youtube", "open the youtube homepage", "go to netflix app", or just "youtube"
    alias = {"you tube": "youtube", "net flix": "netflix", "prime video": "prime", "amazon prime video": "prime",
             "amazon prime": "prime", "amazon": "prime", "hot star": "hotstar", "disney plus": "hotstar", "disney": "hotstar",
             "jio hotstar": "hotstar", "crunchy roll": "crunchyroll", "crunchyroll": "crunchyroll", "crunchy": "crunchyroll",
             "zee five": "zee5", "zee 5": "zee5", "zee": "zee5", "sony liv": "sonyliv", "sony lib": "sonyliv", "sony": "sonyliv",
             "sun nxt": "sunnxt", "sun next": "sunnxt", "jio tv": "jiotv", "jio": "jiotv", "apple tv": "appletv",
             "apple tv plus": "appletv", "mx player": "mxplayer", "m x player": "mxplayer"}
    name = t
    m = re.search(r"\b(open|launch|start|go to|show|put on|watch|play|switch to)\b (?:the )?(.+)$", t)
    if m:
        name = m.group(2)
    elif len(t.split()) > 3:
        name = ""
    # one pass, longest alias first, whole words only ("zee 5" must not become "zee55")
    pat = r"\b(" + "|".join(re.escape(k) for k in sorted(alias, key=len, reverse=True)) + r")\b"
    name = re.sub(pat, lambda m_: alias[m_.group(1)], name)
    words = [w for w in name.split() if w not in ("app", "the", "homepage", "home", "page", "screen", "channel", "website", "please", "on", "tv")]
    full = " ".join(words)
    if full in apps and (m or len(words) <= 2):
        return {"action": "open_app", "app": full}
    if len(words) == 1 and words[0] in apps:
        return {"action": "open_app", "app": words[0]}
    if m and m.group(1) in ("open", "launch", "start", "go to", "switch to") and any(w in apps for w in words) and len(words) <= 3:
        return {"action": "open_app", "app": next(w for w in words if w in apps)}
    # speech often garbles app names ("kranci roll" for Crunchyroll): close spelling of a known app after open/launch
    if m and m.group(1) in ("open", "launch", "start", "go to", "switch to") and words:
        import difflib
        squashed = "".join(words)
        keys = {k.replace(" ", ""): k for k in apps}
        hit = difflib.get_close_matches(squashed, list(keys), n=1, cutoff=0.65)
        if hit:
            return {"action": "open_app", "app": keys[hit[0]]}
    # "play Doctor Strange" / "watch Panchayat": hand the title to Google TV's own search
    m2 = re.match(r"^(?:play|watch|find|put on|show me)\s+(?:me\s+)?(?:the\s+)?(?:movie\s+|show\s+|series\s+)?(.+)$", t)
    if m2:
        title = clean_typed(m2.group(1))
        restart = bool(re.search(r"\s+from (?:the )?(?:beginning|start|top)$", title))
        title = re.sub(r"\s+from (?:the )?(?:beginning|start|top)$", "", title)
        prov = re.search(r"\s+(?:on|in|using|with|from)\s+(?:the\s+)?(?:amazon\s+)?(netflix|jio ?hotstar|hot ?star|prime(?: video)?|zee ?5|sony ?liv|crunchy ?roll|apple ?tv|jio ?cinema)(?: app)?$", title)
        provider = None
        if prov:
            provider = re.sub(r"[^a-z0-9]", "", prov.group(1)).replace("video", "").replace("hotstar", "hotstar")
            title = title[:prov.start()].strip()
        if title and len(title.split()) <= 8:
            return {"action": "play_title", "title": title, **({"restart": True} if restart else {}), **({"provider": provider} if provider else {})}
    return None


def validate(intent, apps):
    if not isinstance(intent, dict) or intent.get("action") not in ACTIONS:
        return None
    a = intent["action"]
    if a == "open_app":
        return intent if intent.get("app") in apps else None
    if a == "search":
        q = str(intent.get("query", "")).strip()[:120]
        return {"action": "search", "app": "youtube", "query": q} if q else None
    if a == "play_title":
        t = clean_typed(str(intent.get("title", "")))
        prov = re.sub(r"[^a-z0-9]", "", str(intent.get("provider", "")).lower())[:20]
        return {"action": "play_title", "title": t, **({"restart": True} if intent.get("restart") else {}), **({"provider": prov} if prov else {})} if t else None
    if a == "lights":
        op, val, room = intent.get("op"), intent.get("value"), str(intent.get("room") or "")[:30]
        ok = (op == "power" and isinstance(val, bool)) or (op in ("bright", "bright_rel", "temp") and isinstance(val, int)) \
            or (op == "color" and isinstance(val, str)) or (op == "scene" and isinstance(val, str))
        return {"action": a, "op": op, "value": val, **({"room": room} if room else {})} if ok else None
    if a == "screen_task":
        g = clean_typed(str(intent.get("goal", "")))[:200]
        return {"action": a, "goal": g, **({"ask": True} if intent.get("ask") else {}), **({"fast": "next"} if intent.get("fast") == "next" else {})} if g else None
    if a == "restart":
        return {"action": a}
    if a in ("seek", "seek_to"):
        try:
            sec = int(intent["seconds"])
        except (KeyError, TypeError, ValueError):
            return None
        return {"action": a, "seconds": max(-7200, min(14400, sec))} if (a == "seek" and sec) or (a == "seek_to" and sec >= 0) else None
    if a == "type":
        t = clean_typed(str(intent.get("text", "")))
        return {"action": "type", "text": t} if t else None
    if a == "backspace":
        return {"action": a, "steps": max(1, min(40, int(intent.get("steps", 1) or 1)))}
    if a == "dpad":
        if intent.get("dir") not in ("up", "down", "left", "right"):
            return None
        try:
            return {"action": a, "dir": intent["dir"], "steps": max(1, min(10, int(intent.get("steps", 1))))}
        except (TypeError, ValueError):
            return None
    if a == "volume_set":
        try:
            return {"action": a, "level": max(0, min(100, int(intent["level"])))}
        except (KeyError, TypeError, ValueError):
            return None
    if a in ("volume_up", "volume_down"):
        try:
            return {"action": a, "steps": max(1, min(10, int(intent.get("steps", 1))))}
        except (TypeError, ValueError):
            return {"action": a, "steps": 1}
    return {"action": a}


def parse_llm(text, apps, cfg, opener=urllib.request.urlopen):
    """Ask the local model for ONE intent as JSON. Output is validated; anything odd returns None."""
    if not cfg.get("enabled"):
        return None
    sys_prompt = ("You convert a spoken TV command into JSON. Reply with JSON only. Schema: "
                  '{"action": one of ' + json.dumps(sorted(ACTIONS)) + ', "app": one of ' + json.dumps(sorted(apps)) +
                  ' (for open_app), "query": text (for search), "level": 0-100 (volume_set), "steps": 1-10}. '
                  'If the command is not about controlling the TV reply {"action":"none"}.')
    body = json.dumps({"model": cfg["model"], "stream": False, "think": False, "keep_alive": "30m", "format": "json",
                       "options": {"temperature": 0},
                       "messages": [{"role": "system", "content": sys_prompt}, {"role": "user", "content": text[:300]}]}).encode()
    req = urllib.request.Request(cfg["url"], data=body, headers={"Content-Type": "application/json"})
    try:
        with opener(req, timeout=10) as r:
            msg = json.load(r)["message"]["content"]
        return validate(json.loads(msg), apps)
    except Exception:
        return None


def parse(text, apps, llm_cfg=None, opener=urllib.request.urlopen):
    return parse_rules(text, apps) or (parse_llm(text, apps, llm_cfg, opener) if llm_cfg else None)
