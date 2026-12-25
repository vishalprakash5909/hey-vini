"""Hey Vini main loop. `python -m heyvini.main [--dry-run] [--config path]`; CLI helper: bin/heyvini."""
import argparse
import queue
import os
import pathlib
import re
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path

from . import appsync, audio, config, fixreq, hindi, intent as intents, logtrim, phone, rest as restmode, selffix, stt, wake
from .chat import Chat, looks_like_speech
from .screen import Screen, Unavailable
from .lights import Lights
from .speak import say
from .tv import TV


def log(msg):
    print(time.strftime("%Y-%m-%d %H:%M:%S ") + msg, flush=True)


NAV_ACTIONS = {"open_app", "select", "dpad", "home", "back", "search"}


def timed(stage, fn):
    """Log how long a stage took, in ms (Vi, 2026-12-19: "it feels slow today": every stage is now measured in the log as timing[stage])."""
    def wrapper(*a, **k):
        t0 = time.time()
        try:
            return fn(*a, **k)
        finally:
            log(f"timing[{stage}]: {int((time.time() - t0) * 1000)}ms")
    return wrapper


class Vini:
    def __init__(self, cfg, dry_run=False, transcribe=None, speak=None):
        self.cfg, self.dry = cfg, dry_run
        cfg["tv"].setdefault("host_file", str(pathlib.Path(__file__).resolve().parents[2] / "state" / "tv-host.txt"))
        self.tv = TV(cfg["tv"], dry_run=dry_run, log=log)
        self.apps = self.tv.apps            # one shared dict: the sync thread adds apps found on the TV
        self.transcribe = timed("stt-quick", transcribe or (lambda a: stt.transcribe(a, cfg["stt"], cfg["audio"]["sample_rate"])))
        raw_speak = timed("say", speak or (lambda t: say(t, cfg["reply"].get("voice", ""), dry_run, log, cfg["reply"].get("hindi_voice", "Lekha"))))
        self.said = deque(maxlen=12)            # what Vini said recently, to ignore its own voice picked up by the mic

        self.cap = None                         # while the phone app asks something, answers are collected here, not spoken on the Mac

        rcfg = cfg.get("rest", {})
        self.rest = restmode.Rest(None if dry_run or not rcfg.get("enabled", True) else Path(rcfg.get("state", config.APP_DIR / "state" / "rest.json")), log)
        self.rest_enabled = bool(rcfg.get("enabled", True))
        self.rest_speaking = False

        def speak_and_remember(t):
            if self.cap is None and self.rest.asleep and not self.rest_speaking:     # resting: no answers on the Mac, only the log
                self.dbg_said("suppressed-rest", t)
                return
            if self.cap is not None:
                self.cap.append(t)
                self.dbg_said("phone", t)
                return
            self.dbg_said("mac", t)
            self.said.append((time.time(), re.sub(r"[^a-z0-9\u0900-\u097F ]", "", t.lower()).strip()))
            return raw_speak(t)
        self.speak = speak_and_remember
        self.recent = deque(maxlen=64)
        self.background = not dry_run          # slow actions (play <title>) run in a thread so "cancel" can interrupt
        self.bg = None
        self.screen = None
        self.tv.agent = self.agent
        self.lights = Lights(cfg.get("lights", {}))
        self.multi = stt.Multi(cfg["stt"], log=log, app_dir=config.APP_DIR)      # Hindi + better questions, loaded on demand
        self.selffix = selffix.SelfFix(cfg.get("selffix", {}), config.APP_DIR, log=log, speak=lambda t: self.speak(t),
                                       changelog=config.APP_DIR.parents[1] / "claude" / "memory" / "server" / "CHANGELOG.md")
        self.chat = Chat(cfg.get("chat", {}), log=log)      # "ask me anything": Claude with no tools, answers are only spoken
        self.chat.ask = timed("claude", self.chat.ask)
        intents.LIGHT_ROOMS.clear()
        intents.LIGHT_ROOMS.update(self.lights.rooms())
        self.last_action, self.last_time = None, 0.0

    def sync_apps(self):
        """Learn the TV's installed apps. Hand-written names in config.toml always win."""
        found = appsync.sync(self.tv, config.APP_DIR / "state" / "tv-apps.json", log)
        if found:
            hand = dict(self.cfg["tv"]["apps"])
            for k, v in found.items():
                self.apps.setdefault(k, v)
            self.apps.update(hand)

    def rate_ok(self):
        now, lim = time.time(), int(self.cfg["reply"].get("max_commands_per_minute", 10))
        while self.recent and now - self.recent[0] > 60:
            self.recent.popleft()
        if len(self.recent) >= lim:
            return False
        self.recent.append(now)
        return True

    def too_ambiguous(self, it, text):
        """In follow-up mode there is no wake word, so a bare "right" or "down" could be TV dialogue. Vi wants bare
        directions to just work, so they are accepted when (a) a count or verb is said, (b) Vi was navigating within
        the last 30 s (open / select / move / home / back / search), or (c) nothing is playing right now (paused or
        a menu). Only while a video is actually playing, right after a non-navigation command, is a bare direction
        ignored; "move right" always works."""
        if it.get("action") == "open_app":                         # a bare "Sony." from the TV opened SonyLiv (Vi, 2026-12-16): need a verb without the wake word
            return not re.search(r"\b(open|launch|start|go to|switch to|play|put on|turn on|show|watch|खोलो|चलाओ)\b", text.lower())
        if it.get("action") != "dpad":
            return False
        if re.search(r"\b(move|go|scroll|swipe)\b|\d|\b(two|three|four|five|six|seven|eight|nine|ten)\b", text.lower()):
            return False
        if len(text.split()) > 1:                                  # "right right right": deliberate, not dialogue
            return False
        if self.last_action in NAV_ACTIONS and time.time() - self.last_time <= 30:
            return False
        try:
            pb = self.tv.playback()
        except Exception:
            pb = None
        return bool(pb and pb[0] == "PLAYING")

    def sound(self, kind):
        """Short system sounds are instant: wake = 'listening', ack = 'done', end = 'stopped listening'."""
        name = self.cfg.get("sounds", {}).get(kind, {"wake": "Tink", "ack": "Pop", "end": "Submarine", "rest": "Funk"}[kind])
        if not name or self.cap is not None:
            return
        if self.dry:
            log(f"SOUND {kind}"); return
        if name.endswith((".wav", ".aiff", ".mp3", ".m4a")):          # a file of our own (relative to the app folder)
            path = name if os.path.isabs(name) else str(pathlib.Path(__file__).resolve().parents[2] / name)
        else:
            path = f"/System/Library/Sounds/{name}.aiff"
        vol = float(self.cfg.get("sounds", {}).get("volume", 1.0))
        subprocess.Popen(["/usr/bin/afplay", "-v", str(max(0.1, min(2.0, vol))), path])

    def phone_say(self, text, audio=None):
        """A request from the phone app: same brain as the microphone, but the answer comes back as text for the phone to
        speak, nothing is said on the Mac, and slow actions finish before the answer (no background threads).
        The caller holds the phone lock, so only one phone request runs at a time."""
        self.cap = []
        old_bg, self.background = self.background, False
        try:
            it = self.handle_command(text, after_wake=True, audio=audio)
        finally:
            self.background = old_bg
            said, self.cap = self.cap, None
        return " ".join(said).strip(), it

    def chime(self):
        self.sound("wake")

    def dbg_said(self, where, text):
        """What Vini answered (Vi, 2026-12-16: keep it next to what was heard, so a missed command can be checked and fixed)."""
        if self.cfg.get("debug", {}).get("log_transcripts"):
            log(f"said[{where}]: {text}")

    def dbg_action(self, it):
        """The action Vini decided on, with its settings, e.g. `action=lights {'op': 'power', 'value': False}`."""
        extra = {k: v for k, v in it.items() if k != "action"}
        return "action=" + it["action"] + (f" {extra}" if extra and self.cfg.get("debug", {}).get("log_transcripts") else "")

    def dbg(self, label, text):
        if self.cfg.get("debug", {}).get("log_transcripts"):    # off by default: words are never logged normally
            log(f"heard[{label}]: {text}")

    def hear_again(self, audio, text):
        t0 = time.time()
        try:
            return self._hear_again(audio, text)
        finally:
            log(f"timing[multi]: {int((time.time() - t0) * 1000)}ms")

    def _hear_again(self, audio, text):
        """Listen to the same clip again with the bigger multilingual model. Returns better words, or `text`.
        Short clips are tried as Hindi first (language hi + a Hindi prompt: measured to turn "light band karo" into "लाइट बंद करो");
        if that is not a known Hindi command, the clip is heard again with the language auto-detected (questions, English)."""
        if audio is None or not self.multi.available():
            return text
        if hindi.clearly_english(text):                      # a plain English sentence is already right: skip the big model (saves 1-8 s)
            return text
        rate = int(self.cfg["audio"]["sample_rate"])
        try:
            secs = len(audio) / float(rate)
        except TypeError:
            secs = 0.0
        hi = ""
        if secs <= float(self.cfg["stt"].get("hindi_pass_max_s", 10)) and not hindi.looks_like_tv_talk(text) and not hindi.is_sound_label(text):
            hi = hindi.strip_wake(self.multi.transcribe(audio, rate, language="hi", prompt=hindi.HINDI_PROMPT))
            if hi:
                self.dbg("multi-hi", hi)
                if hindi.to_command(hi):
                    return hi
        heard = self.multi.transcribe(audio, rate)
        if not heard.strip():
            return text
        self.dbg("multi", heard)
        woke, rest = wake.match_wake(heard, self.cfg["wake"]["phrases"])
        best = (rest if woke else hindi.strip_wake(heard)).strip() or text
        # each pass often gets half of a Hindi command right ("अपने बंद करो" + "TV."): the two together are still a closed-list command
        if hi and not hindi.to_command(best) and hindi.to_command(hi + " " + best):
            return hi + " " + best
        return best

    def hindi_followup(self, audio, english=""):
        """A short unknown clip inside the follow-up window might be a Hindi command ("light band karo"): listen again as Hindi.
        Only a known Hindi command is ever acted on, so TV chatter does nothing. Returns the English command or None."""
        if audio is None or not self.multi.available():
            return None
        if hindi.looks_like_tv_talk(english) or hindi.is_sound_label(english):                # a real English sentence is TV dialogue (Vi, 2026-12-16: "lights off without my saying")
            return None
        rate = int(self.cfg["audio"]["sample_rate"])
        if len(audio) / float(rate) > float(self.cfg["stt"].get("hindi_pass_max_s", 10)):
            return None
        hi = hindi.strip_wake(self.multi.transcribe(audio, rate, language="hi", prompt=hindi.HINDI_PROMPT))
        self.dbg("multi-hi", hi)
        if hindi.looks_hallucinated(hi):                     # the Hindi prompt makes Whisper invent "लाइट बंद करो" from noise: it repeats itself
            return None
        cmd = hindi.to_command(hi) if hi else None
        return cmd if cmd and intents.parse(cmd, self.apps, None) else None

    def answer(self, text, after_wake=True, audio=None):
        """Not a TV / lights command: talk to Claude like a friend and speak the answer (Vi, 2026-12-15).
        Hindi commands are recognised first ("light band karo"); everything else is a question for Claude."""
        if not self.chat.enabled or not looks_like_speech(text, after_wake):
            if after_wake:
                log("action=none")
                self.speak("Sorry, I didn't get that.")
            return None
        text = self.hear_again(audio, text)
        if after_wake and self.cap is None and self.rest_gate(text, named=True):      # said in Hindi: "विनी चुप", "सो जाओ"
            return {"action": "rest"}
        cmd = hindi.to_command(text)
        if cmd and intents.parse(cmd, self.apps, None):
            log("hindi command")
            return self.handle_command(cmd, after_wake, audio=None)
        if not looks_like_speech(text, after_wake):
            return None
        if not self.rate_ok():
            self.speak("Slow down a little.")
            return None
        log("action=chat")
        self.sound("ack")                                   # "heard you, thinking": the answer takes a few seconds
        reply = self.chat.ask(text)
        if not reply:                                       # Claude judged it was TV dialogue, not a question for Vini
            return None
        self.speak(reply)
        self.last_action, self.last_time = "chat", time.time()
        return {"action": "chat"}

    def handle_command(self, text, after_wake=True, audio=None):
        self.dbg("command", text)
        if after_wake and self.cap is None and self.rest_gate(text, named=True):      # "Hey Vini" ... "good bye" / "chup" / "so jao"
            return {"action": "rest"}
        if self.tv.pending:                                 # "Which one?" is waiting for an answer
            reply = self.tv.pick_provider(text)
            if reply:
                log("action=choose")
                self.speak(reply)
                self.last_action, self.last_time = "select", time.time()
                return {"action": "choose"}
        it = intents.parse(text, self.apps, self.cfg.get("llm"))
        if not it:
            return self.answer(text, after_wake, audio)
        if not self.rate_ok():
            self.speak("Slow down a little.")
            return None
        log(self.dbg_action(it))                   # the action and its settings (settings only when debug transcripts are on)
        if it["action"] == "play_title":                     # the search takes ~15 s: say so right away
            threading.Thread(target=self.speak, args=(f"Looking for {it['title']}.",), daemon=True).start()
        if it["action"] == "fix_request":
            if self.dry:
                reply = "Noted (test run)."
            else:
                reply = fixreq.save(text, config.APP_DIR / "state" / "fix-requests.md")
                if self.selffix.enabled():
                    reply = self.selffix.start(text)
            self.speak(reply)
            return it
        if it["action"] == "lights":
            self.speak(self.lights.apply(it))
            self.last_action, self.last_time = "lights", time.time()
            return it
        if it["action"] == "screen_task":
            if not self.cfg.get("claude", {}).get("enabled", True):
                self.speak("Claude is switched off in my settings.")
                return it
            threading.Thread(target=self.speak, args=("Let me look at the screen.",), daemon=True).start()
            it = {**it, "action": "screen_task"}
            if self.background:
                self.start_bg(it)
                self.last_action, self.last_time = "screen_task", time.time()
                return it
            self.speak(self.run_screen(it))
            return it
        if it["action"] == "play_title" and self.background:
            self.start_bg(it)
            self.last_action, self.last_time = it["action"], time.time()
            return it
        said = self.tv.execute(it)
        if it["action"] in self.cfg["reply"].get("silent_actions", []) and not said.startswith(("I can't", "That didn't", "I couldn't")):
            self.sound("ack")                       # a quick tick instead of speaking: much faster to chain commands
        else:
            self.speak(said)
        self.last_action, self.last_time = it["action"], time.time()
        return it

    CANCEL = re.compile(r"\b(cancel|never ?mind|abort|stop|wrong|not that|no)\b")

    def start_bg(self, it):
        if self.bg and self.bg.is_alive():
            self.tv.cancel.set(); self.bg.join(5)

        def work():
            said = self.run_screen(it) if it["action"] == "screen_task" else self.tv.execute(it)
            self.speak(said)
        self.tv.cancel.clear()
        self.bg = threading.Thread(target=work, daemon=True)
        self.bg.start()

    def get_screen(self):
        if self.screen is None:
            self.screen = Screen(self.tv, config.APP_DIR / "state" / "screen", self.cfg.get("claude", {}), log=log)
        return self.screen

    def agent(self, goal, query):
        """TV.play_title hands the open app to Claude: it looks at the screen, finds the search, and plays the title."""
        if not self.cfg.get("claude", {}).get("enabled", True):
            return None
        try:
            said = self.get_screen().run(goal, self.tv._nap, cancelled=self.tv.cancel.is_set, query=query, strict=True)
        except Unavailable:
            log("claude unavailable, using Google TV search")
            return None
        finally:
            (config.APP_DIR / "state" / "screen" / "screen.png").unlink(missing_ok=True)
        return said

    def run_screen(self, it):
        if it.get("fast") == "next":                 # exposed Next Episode button: no need to ask Claude
            self.tv.cancel.clear()
            try:
                quick = self.tv.next_episode()
            except Exception as e:
                quick = None
            if quick:
                return quick
        self.get_screen()
        self.tv.cancel.clear()
        try:
            return self.screen.run(it["goal"], self.tv._nap, cancelled=self.tv.cancel.is_set)
        except Exception as e:                       # Cancelled from _nap, or anything unexpected: never crash the loop
            return "Cancelled." if type(e).__name__ == "Cancelled" else "Something went wrong while looking at the screen."
        finally:
            (config.APP_DIR / "state" / "screen" / "screen.png").unlink(missing_ok=True)   # don't keep pictures of the TV

    def is_own_voice(self, text):
        """True if the mic just heard Vini itself ("Looking for solo leveling." / "Playing X on Crunchyroll.")."""
        import difflib
        t = re.sub(r"[^a-z0-9\u0900-\u097F ]", "", text.lower()).strip()
        if len(t) < 6:
            return False
        now = time.time()
        return any(now - ts < 40 and (t == w or (len(w) > 6 and difflib.SequenceMatcher(None, t, w).ratio() > 0.8))
                   for ts, w in self.said)

    def maybe_cancel(self, text):
        """While a slow action runs, 'cancel' / 'stop' / 'never mind' / 'not that' abandons it right away."""
        if not (self.bg and self.bg.is_alive()) or not text.strip() or len(text.split()) > 6:
            return False
        if not self.CANCEL.search(text.lower()):
            return False
        log("action=cancel")
        self.tv.cancel.set()
        self.speak("Okay, cancelled.")
        return True

    def rest_gate(self, text, named=False):
        """Rest mode (rest.py). True when `text` was a rest/activate phrase (the reply is spoken); False when it is something else."""
        if not self.rest_enabled:
            return False
        reply = self.rest.check(text, named)
        if reply is None:
            return False
        if reply:
            self.rest_speaking = True
            try:
                self.speak(reply)
            finally:
                self.rest_speaking = False
        return True

    def listen_mode(self):
        """[wake] mode (2026-12-18, after movie sound muted the TV and switched the lights by itself):
        "default"     follow-up window and ambient commands as before;
        "tv_playing"  while the TV is PLAYING every command needs "Hey Vini": no follow-up window, no ambient seek/restart; when the TV is
                      paused, idle or off the follow-up and ambient commands work (a failed TV check counts as playing: safe side);
        "strict"      "Hey Vini" before every command, always."""
        return str(self.cfg.get("wake", {}).get("mode", "default"))

    def ambient_ok(self):
        """May a command without the wake word act right now? (Unknown TV state counts as playing: the safe side.)"""
        mode = self.listen_mode()
        if mode == "strict":
            return False
        if mode == "tv_playing":
            try:
                return self.tv.media_state() in ("PAUSED", "IDLE")
            except Exception:
                return False
        return True

    def on_segment(self, seg, next_segment):
        """next_segment(timeout_s) -> audio or None; used to wait for the command after the wake phrase."""
        self.multi.reap()                           # unload the big model after a quiet spell
        heard = self.transcribe(seg)
        self.dbg("segment", heard)
        if self.is_own_voice(heard):
            return False
        if self.rest_gate(heard):
            return True
        if self.rest_enabled and self.rest.asleep:
            if restmode.hears_name(heard) and time.time() - getattr(self, "rest_beep", 0) > 20:
                self.rest_beep = time.time()
                self.sound("rest")                  # a soft "Funk": she heard her name but is resting (say "activate Vini"); not spoken, so no sound loop
            return False                            # resting: heard and logged above, nothing else happens (no wake chime, no TV ducking, no actions)
        if self.maybe_cancel(heard):
            return True
        woke, rest = wake.match_wake(heard, self.cfg["wake"]["phrases"])
        ambient = False
        if not woke:
            if not self.ambient_ok():
                return False                          # mode says: "Hey Vini" first
            # Playback commands that TV dialogue almost never contains work without "Hey Vini" (Vi, 2026-12-15).
            allowed = set(self.cfg["wake"].get("ambient_actions", ["restart", "seek", "seek_to"]))
            it = intents.parse_rules(heard, self.apps) if heard.strip() else None
            if it and it.get("action") in set(self.cfg["wake"].get("ambient_when_paused", ["select", "play"])) \
                    and it.get("action") not in allowed:
                pb = self.tv.playback()                  # only while something is paused: that is when you say "play"/"ok"
                if pb is not None and pb[0] == "PAUSED":
                    allowed = allowed | {it["action"]}
            if not it or it.get("action") not in allowed:
                return False
            ambient, rest = True, heard
            log("ambient command")
        else:
            log("wake")
            self.sound("wake")                      # tells you right away that Vini is listening
        try:
            if not ambient:
                threading.Thread(target=self.tv.duck, daemon=True).start()     # don't make the user wait for ADB
            rest_audio = seg                          # the clip the words came from (for a second, multilingual listen)
            if not rest.strip():
                win_end = time.time() + float(self.cfg["wake"].get("command_window_s", 7))
                while True:
                    cmd_seg = next_segment(max(0.3, win_end - time.time()))
                    rest_audio = cmd_seg
                    rest = self.transcribe(cmd_seg) if cmd_seg is not None else ""
                    self.dbg("followup", rest)
                    # the wake chime itself is often heard as "[Music]": that is not a command, so keep waiting for the real one
                    if cmd_seg is not None and re.fullmatch(r"\W*(?:[\[\(][^\]\)]*[\]\)]\W*)+", rest or "") and time.time() < win_end - 0.5:
                        continue
                    break
                if self.maybe_cancel(rest):
                    rest = " "
            if not rest.strip():
                self.speak("I didn't hear a command.")
            else:
                self.tv.join_duck()
                done = self.handle_command(rest, audio=rest_audio)
                # Follow-up window (applies however the first command arrived): keep listening for a few seconds
                # without "Hey Vini". Only a command that parses is acted on (TV dialogue is ignored silently);
                # each success restarts the window.
                win = float(self.cfg["wake"].get("followup_s", 5))
                if not self.ambient_ok():
                    win = 0.0                         # no follow-up window in strict mode or while the TV plays
                deadline = time.time() + win
                armed = 0.0
                while done and win > 0:
                    if self.rest_enabled and self.rest.asleep:
                        break                             # resting: no follow-up window (rest started by "Hey Vini ... go offline")
                    left = deadline - time.time()
                    nxt = next_segment(left) if left > 0.3 else None
                    if nxt is None:
                        break
                    text = self.transcribe(nxt)
                    self.dbg("followup", text)
                    if self.is_own_voice(text):
                        continue
                    if self.rest_gate(text):
                        done = False                      # "shut up Vini" inside the window: resting now, the window closes
                        break
                    if self.maybe_cancel(text):
                        deadline = time.time() + win
                        continue
                    woke2, rest2 = wake.match_wake(text, self.cfg["wake"]["phrases"])
                    if woke2 and not rest2.strip():
                        # "Vini" said on its own inside the window = a fresh wake: chime, then the next thing Vi says is for Vini
                        armed = time.time() + float(self.cfg["wake"].get("command_window_s", 7))
                        deadline = max(deadline, armed)
                        self.sound("wake")
                        continue
                    text = rest2 if woke2 else text
                    addressed = bool(woke2) or time.time() < armed        # Vi called Vini, so this is meant for Vini
                    it = intents.parse(text, self.apps, self.cfg.get("llm"))
                    if self.tv.pending and it is None:
                        it = {"action": "choose"}             # let handle_command try the pending question first
                    if it is None:
                        # unknown words: when Vi just called Vini, or while a conversation with Claude is running
                        if not (self.chat.enabled and (addressed or self.chat.active()) and looks_like_speech(text, addressed)):
                            hcmd = self.hindi_followup(nxt, text) if self.cfg["stt"].get("hindi_followup", False) else None   # off: movie sound made it mute / dim by itself (2026-12-18)
                            if not hcmd:
                                continue
                            log("hindi command (follow-up)")
                            done = self.handle_command(hcmd, after_wake=False)
                            deadline = time.time() + win
                            continue
                    elif self.too_ambiguous(it, text) and not addressed:
                        continue
                    armed = 0.0
                    done = self.handle_command(text, after_wake=addressed, audio=nxt)
                    deadline = time.time() + win       # only a successful command restarts the window
                if done:
                    self.sound("end")                  # window closed: say "Hey Vini" again
        finally:
            self.tv.join_duck()
            self.tv.restore()
        return True


def make_transcriber(cfg):
    """Prefer the persistent whisper server; fall back to the CLI per clip if it is down."""
    srv = stt.Server(cfg["stt"])
    ok = srv.start()
    log("whisper server " + ("ready" if ok else "unavailable, using CLI (slower)"))
    rate = cfg["audio"]["sample_rate"]

    def tr(a):
        if srv.alive():
            try:
                return srv.transcribe(a, rate)
            except Exception:
                log("whisper server error, using CLI")
        return stt.transcribe(a, cfg["stt"], rate)
    return tr, srv


def run(cfg, dry_run=False):
    a = cfg["audio"]
    fallback = a.get("input_fallback", "MacBook Air Microphone")
    dev = audio.pick_input(a["input_device"], log, fallback)
    names0 = [n for i, n, _ in audio.list_devices()]
    using = audio.wanted_input(a["input_device"], fallback, names0)          # the name we really listen on
    route = {"changed": False}
    started = time.time()
    seg = audio.Segmenter(a["sample_rate"], a["energy_threshold"], a["silence_ms"], a["max_segment_s"])
    tr, srv = make_transcriber(cfg)
    vini = Vini(cfg, dry_run, transcribe=tr)

    def sync_loop():
        while True:
            try:
                vini.sync_apps()
            except Exception as e:
                log(f"app sync error {type(e).__name__}")
            time.sleep(600)
    threading.Thread(target=sync_loop, daemon=True).start()

    def trim_loop():
        path = Path.home() / "Library" / "Logs" / "vol1" / "hey-vini.log"
        days = int(cfg.get("log", {}).get("retention_days", 7))
        while True:
            try:
                n = logtrim.trim(path, days)
                if n:
                    log(f"log trimmed: dropped {n} lines older than {days} days")
            except Exception as e:
                log(f"log trim error {type(e).__name__}")
            time.sleep(6 * 3600)
    threading.Thread(target=trim_loop, daemon=True).start()
    try:
        phone.start(vini, cfg, log)                 # the phone app (127.0.0.1:8326), off unless [phone] enabled
    except OSError as e:
        log(f"phone app server could not start: {e}")
    import atexit; atexit.register(srv.stop)
    stream, q = audio.stream_blocks(dev, a["sample_rate"])
    hb = Path(config.APP_DIR.parents[1] / "logs" / "heartbeat" / "hey-vini.txt")
    last_hb = 0.0
    last_block = time.time()
    threading.Thread(target=lambda: (time.sleep(4), selffix.announce(config.APP_DIR, vini.speak, log)), daemon=True).start()   # result of the last self-fix
    def mic_watch():
        """Every 10 s: did the speakerphone leave (unplugged, taken by another Mac) or come back? Then exit; launchd restarts Vini on the right mic."""
        while True:
            time.sleep(10)
            names = audio.fresh_input_names()
            if time.time() - started > 45 and audio.input_changed(using, a["input_device"], fallback, names):
                log(f"input devices changed ({using or 'default'} -> {audio.wanted_input(a['input_device'], fallback, names) or 'default'}): restarting on the right mic")
                route["changed"] = True
                return
    threading.Thread(target=mic_watch, daemon=True).start()
    log(f"Hey Vini ready (config {cfg['_path']}, input {dev if dev is not None else 'default'}, dry_run={dry_run})")

    def next_segment(timeout):
        while not q.empty():                    # drop what the mic heard while Vini was speaking (its own voice)
            q.get_nowait()
        end = time.time() + timeout
        s = audio.Segmenter(a["sample_rate"], a["energy_threshold"], a["silence_ms"], a["max_segment_s"])
        while time.time() < end:
            try:
                r = s.feed(q.get(timeout=0.2))
            except queue.Empty:
                continue
            if r is not None:
                return r
        return None

    with stream:
        while True:
            if time.time() - last_hb > 30:
                try:
                    hb.parent.mkdir(parents=True, exist_ok=True); hb.write_text(str(int(time.time())))
                except OSError:
                    pass
                last_hb = time.time()
            if route["changed"]:
                return
            try:
                block = q.get(timeout=1)
                last_block = time.time()
            except queue.Empty:
                if time.time() - last_block > 15:      # mic vanished (device unplugged/asleep): exit, launchd restarts us
                    log("no audio for 15 s, exiting so launchd restarts")
                    return
                continue
            s = seg.feed(block)
            if s is not None:
                try:
                    if vini.on_segment(s, next_segment):
                        while not q.empty():            # drop audio captured while we were speaking
                            q.get_nowait()
                except Exception as e:                    # never die on one bad segment
                    log(f"error {type(e).__name__}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config"); ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--devices", action="store_true")
    args = ap.parse_args(argv)
    if args.devices:
        for i, n, ch in audio.list_devices():
            print(f"{i}: {n} ({ch} ch)")
        return 0
    run(config.load(args.config), args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
