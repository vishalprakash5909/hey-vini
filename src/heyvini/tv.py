"""TV driver over ADB. Only ever talks to the one host in config. Spoken text is passed as ONE argv element
(never through a shell) and URL-encoded for search deep links."""
import socket
import threading
import subprocess
import time
import urllib.parse

KEY = {"power_on": 224, "power_off": 223, "volume_up": 24, "volume_down": 25, "mute": 164, "play_pause": 85,
       "pause": 127, "play": 126, "home": 3, "back": 4,
       "select": 23, "enter": 66, "backspace": 67, "up": 19, "down": 20, "left": 21, "right": 22}


def default_runner(argv, timeout=10):
    r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout or "").strip()


def wol_packet(mac):
    b = bytes.fromhex(mac.replace(":", "").replace("-", ""))
    if len(b) != 6:
        raise ValueError("bad MAC")
    return b"\xff" * 6 + b * 16


class TV:
    def __init__(self, cfg, runner=default_runner, adb="adb", sleeper=time.sleep, dry_run=False, log=print):
        self.host, self.port = cfg["host"], int(cfg.get("adb_port", 5555))
        self.serial = f"{self.host}:{self.port}"
        self.mac, self.apps = cfg.get("mac"), dict(cfg.get("apps", {}))
        # Config volumes are the numbers on the TV's own volume bar ("screen units"); Android reports ~3x that.
        pass  # wake now MUTES the TV (duck_volume is no longer used)
        self.max_volume = int(cfg.get("max_volume", 20))      # screen units: voice can never set the TV louder than this
        self.run, self.adb, self.sleep, self.dry, self.log = runner, adb, sleeper, dry_run, log
        self._muted_by_us = False
        self._lock = threading.Lock()

    # -- low level -------------------------------------------------------
    def _adb(self, *args, timeout=10):
        argv = [self.adb, "-s", self.serial, *args]
        if self.dry:
            self.log("DRY adb " + " ".join(args))
            return 0, ""
        return self.run(argv, timeout)

    def connect(self):
        if self.dry:
            return True
        code, out = self.run([self.adb, "connect", self.serial], 10)
        return code == 0 and ("connected" in out) and "unable" not in out and "failed" not in out

    def reachable(self):
        if self.dry:
            return True
        code, out = self._adb("get-state", timeout=5)
        return code == 0 and out.strip() == "device"

    def ensure(self):
        return self.reachable() or (self.connect() and self.reachable())

    def key(self, name):
        return self._adb("shell", "input", "keyevent", str(KEY[name]))[0] == 0

    def send_wol(self):
        if not self.mac:
            return False
        if self.dry:
            self.log("DRY wol " + self.mac)
            return True
        pkt = wol_packet(self.mac)
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for _ in range(3):
            s.sendto(pkt, ("255.255.255.255", 9))
        s.close()
        return True

    # -- volume ----------------------------------------------------------
    def get_volume(self):
        code, out = self._adb("shell", "cmd", "media_session", "volume", "--stream", "3", "--get")
        for tok in out.replace(":", " ").split():
            if tok.isdigit():
                return int(tok)
        return None

    @staticmethod
    def to_android(screen):
        """TV bar number -> Android stream level (measured: bar 2 = level 5, so level = 3*bar - 1)."""
        return 0 if screen <= 0 else 3 * screen - 1

    @staticmethod
    def to_screen(level):
        return max(0, round((level + 1) / 3))

    VOL_STEP = 3   # measured on the TCL C72K: one volume key = 3 units on the 0-100 scale

    def press(self, name, times=1):
        """Separate key calls: sending several volume keys in ONE call is read as a held key and the TV accelerates
        (measured: 2 presses moved 10 -> 20). One key is a predictable 3 units."""
        ok = True
        for _ in range(max(1, times)):
            ok = self._adb("shell", "input", "keyevent", str(KEY[name]))[0] == 0 and ok
        return ok

    def set_volume(self, n):
        """`cmd media_session volume --set` is silently ignored by this TV, so go there with volume keys and verify."""
        target = int(n)
        for _ in range(3):
            cur = self.get_volume()
            if cur is None:
                return False
            diff = target - cur
            presses = round(abs(diff) / self.VOL_STEP)
            if presses == 0:
                return True
            self.press("volume_up" if diff > 0 else "volume_down", min(presses, 40))
            self.sleep(0.7)       # the TV reports the new level a moment after the key
        cur = self.get_volume()
        return cur is not None and abs(cur - target) <= self.VOL_STEP

    def is_muted(self):
        """STREAM_MUSIC mute state from `dumpsys audio` (the mute key is a toggle, so we must know the state)."""
        code, out = self._adb("shell", "dumpsys", "audio", timeout=8)
        grab = False
        for line in out.splitlines():
            if "STREAM_MUSIC:" in line and "aliased" not in line:
                grab = True
            elif grab and "Muted:" in line and "Internally" not in line:
                return "true" in line.lower()
        return None

    def duck(self):
        """Wake: mute the TV instantly (one key press) so Vini can hear. restore() un-mutes. Much faster than
        stepping the volume down, which took several seconds."""
        with self._lock:
            if self._muted_by_us or not self.reachable():
                return
            if self.is_muted():                 # already muted by Vi: leave it alone
                return
            self.press("mute")
            self._muted_by_us = True

    def join_duck(self):
        with self._lock:      # waits for a running duck() to finish before commands/restore
            pass

    def restore(self):
        """Un-mute, but only if WE muted it and it is still muted (if Vi un-muted or changed volume, keep that)."""
        with self._lock:
            if self._muted_by_us:
                self._muted_by_us = False
                # the TV reports the mute a moment late (measured ~0.5-1 s): poll briefly before concluding
                # that someone else already un-muted it.
                for _ in range(6):
                    if self.is_muted():
                        self.press("mute")
                        return
                    self.sleep(0.25)

    def forget_saved_volume(self):
        self._muted_by_us = False

    def foreground_app(self):
        """Package in focus on the TV (read back through ADB, so Vini can tell whether a command worked)."""
        code, out = self._adb("shell", "dumpsys", "window", timeout=8)
        for line in out.splitlines():
            if "mCurrentFocus" in line and "/" in line:
                tok = line.split()[-1].rstrip("}")
                return tok.split("/")[0]
        return None

    def _opened(self, pkg, tries=4):
        if self.dry:
            return True
        for _ in range(tries):
            self.sleep(0.7)
            if self.foreground_app() == pkg:
                return True
        return False

    # -- intents ---------------------------------------------------------
    def execute(self, intent):
        """Run an intent. Returns the sentence Vini should say."""
        a = intent["action"]
        if a == "help":
            return ("I can turn the TV on or off, open YouTube or Netflix, search YouTube, change the volume, "
                    "mute, pause and play.")
        if a == "power_on":
            if self.ensure() and self.key("power_on"):
                return "Turning the TV on."
            self.send_wol()
            for _ in range(6):
                self.sleep(5)
                if self.ensure():
                    self.key("power_on")
                    return "Turning the TV on."
            return "I couldn't wake the TV. It may be in deep standby, please use the remote."
        if not self.ensure():
            return "I can't reach the TV. Is it on, and is debugging enabled?"
        if a not in ("mute", "unmute"):
            self.join_duck()
            self.restore()                  # "unmute it and perform the action"
        if a == "power_off":
            self.forget_saved_volume()
            return "Turning the TV off." if self.key("power_off") else "That didn't work."
        if a == "open_app":
            pkg = self.apps[intent["app"]]
            ok = False
            for cat in ("LAUNCHER", "LEANBACK_LAUNCHER"):       # Prime Video and Crunchyroll TV apps only have the leanback one
                code, out = self._adb("shell", "monkey", "-p", pkg, "-c", f"android.intent.category.{cat}", "1")
                ok = code == 0 and "No activities found" not in out
                if ok:
                    break
            if not ok:
                return f"I couldn't open {intent['app']}."
            return f"Opening {intent['app']}." if self._opened(pkg) else f"I sent the command, but {intent['app']} doesn't look open."
        if a == "search":
            url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(intent["query"])
            # adb joins args and the TV's shell re-parses them: the URL is percent-encoded (no quotes, & or spaces
            # survive) and single-quoted as one word.
            pkg = self.apps.get("youtube", "com.google.android.youtube.tv")
            ok = self._adb("shell", "am", "start", "-a", "android.intent.action.VIEW", "-p", pkg, "-d", f"'{url}'")[0] == 0
            if not ok:
                return "The search didn't work."
            return f"Searching YouTube for {intent['query']}." if self._opened(pkg) else "I sent the search, but YouTube doesn't look open."
        if a in ("volume_up", "volume_down"):
            self.forget_saved_volume()
            self.press(a, intent.get("steps", 1))
            return "Volume up." if a == "volume_up" else "Volume down."
        if a == "volume_set":
            self.forget_saved_volume()
            want = min(intent["level"], self.max_volume)           # what Vi sees on the TV's volume bar
            if not self.set_volume(self.to_android(want)):
                return "That didn't work."
            self.sleep(0.5)
            cur = self.get_volume()
            shown = None if cur is None else self.to_screen(cur)
            if shown is None or shown == want:
                return f"Volume {want}."
            return f"Volume is {shown}, the closest I can get to {want}."
        if a in ("mute", "unmute"):
            self.join_duck()
            self._muted_by_us = False
            muted = self.is_muted()
            if (a == "mute") != bool(muted):
                self.key("mute")
            return "Muted." if a == "mute" else "Unmuted."
        if a == "type":
            # `adb shell input text` re-parses its argument on the TV: spaces become %s, the whole thing is one
            # single-quoted word, and clean_typed() already removed every character that could end the quote.
            t = intent["text"].replace("%", "").replace("'", "").replace(" ", "%s")
            ok = self._adb("shell", "input", "text", f"'{t}'")[0] == 0
            return f"Typed {intent['text']}." if ok else "Typing didn't work."
        if a == "backspace":
            self.press("backspace", intent.get("steps", 1))
            return "Deleted."
        if a == "enter":
            return "Enter." if self.key("enter") else "That didn't work."
        if a == "select":
            return "Selecting." if self.key("select") else "That didn't work."
        if a == "dpad":
            self.press(intent["dir"], intent.get("steps", 1))
            return f"{intent['dir'].capitalize()}."
        if a in ("pause", "play", "home", "back"):
            self.key(a)
            return {"pause": "Paused.", "play": "Playing.", "home": "Going home.", "back": "Going back."}[a]
        return "Sorry, I can't do that."
