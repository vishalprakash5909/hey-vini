"""Talk to Claude like a friend: any question that is not a TV / lights command (Vi, 2026-12-15).

Runs `claude -p` on the Mac with Vi's own login. Claude gets NO tools (no files, no shell, no TV buttons), no MCP servers,
no settings or CLAUDE.md of this drive, and nothing is saved to disk by Claude: Vini keeps the last few turns itself
and sends them with each question, so follow-ups ("and how far is it?") make sense. Its answer is only ever spoken.
"""
import json
import pathlib
import re
import subprocess
import time

SYSTEM = (
    "You are Vini, a warm, quick-witted voice assistant in Vi's home in Bangalore, talking out loud. "
    "Answer like a thoughtful friend would: natural spoken sentences, usually one or two, three at most unless Vi asks for more. "
    "Plain text only: no markdown, lists, headings, emoji, links or code, because your words are read aloud by a speech engine. "
    "Spell out numbers and symbols the way you would say them. Reply in the language Vi used: if Vi speaks Hindi (Devanagari), reply in simple everyday Hindi written in Devanagari script; if Vi speaks English, reply in English. Never mix scripts in one answer. "
    "You cannot look things up live yet (news, weather, scores, prices): say so briefly instead of guessing. "
    "You cannot control the TV or lights in this conversation; Vi does that with short commands. Never claim you did something you did not. "
    "If you are unsure, say so. If the words look like TV dialogue or noise rather than a question for you, reply with exactly: IGNORE"
)

NOISE = re.compile(r"^\W*(?:thank you|thanks for watching|thanks|you|bye|okay|ok|yeah|yes|no|hmm+|uh+|um+|oh|so|the end)\W*$", re.I)


def default_runner(cmd, cwd, timeout, stdin):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, input=stdin)
    return p.returncode, (p.stdout or "") + ("" if p.returncode == 0 else (p.stderr or ""))


def clean_question(text, limit=400):
    t = re.sub(r"[\x00-\x1f]", " ", text or "")
    return re.sub(r"\s+", " ", t).strip()[:limit]


def looks_like_speech(text, after_wake):
    """True if the words are worth sending to Claude. Right after "Hey Vini" anything goes; in a running conversation
    (no wake word) short fragments, bracketed sound labels and the usual whisper hallucinations are dropped."""
    t = clean_question(text)
    if not t or re.fullmatch(r"[\[\(][^\]\)]*[\]\)]\W*", t) or NOISE.match(t):
        return False
    return after_wake or len(t.split()) >= 3


def clean_reply(text, max_chars=500):
    """Make Claude's answer safe and pleasant to speak: strip markup, links and symbols, cap the length at a sentence."""
    t = str(text or "")
    t = re.sub(r"```.*?```", " ", t, flags=re.S)
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"[*_`#>~|\[\]{}<]", "", t)
    t = re.sub(r"^[\-•]\s+", "", t, flags=re.M)
    t = re.sub(r"[^\w\u0900-\u097F\s.,;:!?'’\"()%&/+\-–—$₹@\u0964]", "", t)    # keep Hindi letters, matras and the danda
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) > max_chars:
        cut = t[:max_chars]
        end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "), cut.rfind("\u0964 "))
        t = cut[:end + 1] if end > 80 else cut.rsplit(" ", 1)[0] + "."
    return t


class Chat:
    def __init__(self, cfg, runner=default_runner, log=lambda m: None, clock=time.time):
        self.cfg, self.runner, self.log, self.clock = cfg, runner, log, clock
        self.history = []                      # [(time, question, answer)]
        self.last_error = ""
        self.folder = pathlib.Path(cfg.get("folder") or pathlib.Path.home() / "Library" / "Caches" / "hey-vini" / "chat")

    @property
    def enabled(self):
        return bool(self.cfg.get("enabled", True))

    def active(self):
        """A conversation is running: Vini answered within the follow-up window, so Vi can keep talking without the wake word."""
        return bool(self.history) and self.clock() - self.history[-1][0] <= float(self.cfg.get("followup_s", 30))

    def _recent(self):
        keep = float(self.cfg.get("memory_s", 600))
        now = self.clock()
        self.history = [h for h in self.history if now - h[0] <= keep][-6:]
        return self.history

    def _prompt(self, q):
        lines = []
        for _, hq, ha in self._recent():
            lines += [f"Vi: {hq}", f"Vini: {ha}"]
        lines += [f"Vi: {q}", "Vini:"]
        return "\n".join(lines)

    def ask(self, text):
        """Returns what to say. Never raises. Claude's answer is plain text and nothing in it is ever executed."""
        q = clean_question(text)
        self.last_error = ""
        cmd = [self.cfg.get("bin", "claude"), "-p", "--output-format", "json", "--strict-mcp-config",
               "--mcp-config", '{"mcpServers":{}}', "--tools", "", "--disable-slash-commands", "--no-session-persistence",
               "--setting-sources", "", "--system-prompt", SYSTEM]
        if self.cfg.get("model"):
            cmd += ["--model", self.cfg["model"]]
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            code, out = self.runner(cmd, str(self.folder), int(self.cfg.get("timeout_s", 40)), self._prompt(q))
        except subprocess.TimeoutExpired:
            self.last_error = "timeout"
            return "That took too long. Is the internet working?"
        except OSError:
            self.last_error = "missing"
            return "I can't find Claude on this Mac."
        if code != 0:
            self.last_error = "login" if re.search(r"authenticat|OAuth|log ?in|expired", out or "", re.I) else "other"
            return ("Claude needs you to log in again on the Mac. Run claude, then slash login."
                    if self.last_error == "login" else "I couldn't reach Claude. Is the internet working?")
        try:
            data = json.loads(out)
            if data.get("is_error"):
                raise ValueError("error result")
            raw = data.get("result", "")
        except (ValueError, TypeError, AttributeError):
            self.last_error = "other"
            return "I couldn't reach Claude. Is the internet working?"
        if re.fullmatch(r"\W*IGNORE\W*", str(raw)):
            self.last_error = "ignored"
            return ""
        reply = clean_reply(raw, int(self.cfg.get("max_chars", 500)))
        if not reply:
            self.last_error = "empty"
            return "Sorry, I don't have an answer for that."
        self.history.append((self.clock(), q, reply))
        self._recent()                          # keep only the last six turns
        return reply
