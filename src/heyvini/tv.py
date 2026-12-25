"""TV driver over ADB. Only ever talks to the one host in config. Spoken text is passed as ONE argv element
(never through a shell) and URL-encoded for search deep links."""
import re
import socket
import threading
import subprocess
import time
import urllib.parse
import xml.etree.ElementTree as ET

KEY = {"power_on": 224, "power_off": 223, "volume_up": 24, "volume_down": 25, "mute": 164, "play_pause": 85,
       "pause": 127, "play": 126, "home": 3, "back": 4,
       "select": 23, "previous": 88, "enter": 66, "backspace": 67, "up": 19, "down": 20, "left": 21, "right": 22}


def default_runner(argv, timeout=10):
    r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout or "").strip()


def wol_targets(host):
    """Where to send the Wake-on-LAN packet (Vi 2026-12-20: the TV in deep standby did not wake from the one limited broadcast): the limited
    broadcast, the directed broadcasts of the usual home subnets (/24 and /22: Vi's network is 192.168.68.0/22) and the TV itself."""
    out = ["255.255.255.255"]
    try:
        a, b, c, d = [int(x) for x in host.split(".")]
        out += [f"{a}.{b}.{c}.255", f"{a}.{b}.{c | 3}.255", host]
    except ValueError:
        pass
    return list(dict.fromkeys(out))


def wol_packet(mac):
    b = bytes.fromhex(mac.replace(":", "").replace("-", ""))
    if len(b) != 6:
        raise ValueError("bad MAC")
    return b"\xff" * 6 + b * 16


def clean_typed_text(text):
    return re.sub(r"[^A-Za-z0-9 .,@_+:/'?!#-]", "", str(text))[:120]


def norm_mac(m):
    try:
        return ":".join("%02x" % int(x, 16) for x in re.split(r"[:-]", str(m).strip()))
    except ValueError:
        return ""


def arp_lookup(mac):
    """The IP the Mac's ARP table has for this MAC, or None (read-only: no scan, no packets to other devices)."""
    want = norm_mac(mac)
    if not want:
        return None
    try:
        out = subprocess.run(["arp", "-an"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for line in out.splitlines():
        m = re.search(r"\(([\d.]+)\) at ([0-9a-fA-F:]+) on", line)
        if m and norm_mac(m.group(2)) == want:
            return m.group(1)
    return None


def arp_mac_of(ip):
    """The MAC the Mac's ARP table has for this IP, or None."""
    try:
        out = subprocess.run(["arp", "-n", ip], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r" at ([0-9a-fA-F:]+) on", out)
    return norm_mac(m.group(1)) if m else None


def local_hosts(max_hosts=1024, containing=None):
    """Every usable address of the Mac's own private networks (read from ifconfig), capped so a huge subnet is never swept."""
    import ipaddress
    try:
        out = subprocess.run(["ifconfig"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    hosts = []
    for ip, mask in re.findall(r"inet (\d+\.\d+\.\d+\.\d+) netmask (0x[0-9a-f]+)", out):
        net = ipaddress.ip_network(f"{ip}/{ipaddress.ip_address(int(mask, 16))}", strict=False)
        if containing and ipaddress.ip_address(containing) not in net:
            continue
        if net.is_private and not ip.startswith("127.") and net.num_addresses <= max_hosts + 2:
            hosts += [str(h) for h in net.hosts() if str(h) != ip]
    return hosts


def sweep_network(hosts=None, workers=64, containing=None):
    """Silent subnet sweep: one tiny UDP datagram to every address of the local network makes the Mac resolve each one (ARP), so every device's
    MAC lands in the ARP table. Nothing is read from or changed on those devices."""
    from concurrent.futures import ThreadPoolExecutor
    hosts = local_hosts(containing=containing) if hosts is None else hosts

    def poke(h):
        try:
            sk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sk.settimeout(0.2)
            sk.sendto(b"\0", (h, 9))
            sk.close()
        except OSError:
            pass
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(poke, hosts))
    time.sleep(1.0)                                     # let the ARP replies arrive
    return len(hosts)


class Cancelled(Exception):
    pass


class TV:
    def __init__(self, cfg, runner=default_runner, adb="adb", sleeper=time.sleep, dry_run=False, log=print):
        self.host, self.port = cfg["host"], int(cfg.get("adb_port", 5555))
        self.mac, self.apps = cfg.get("mac"), dict(cfg.get("apps", {}))
        self.host_file, self.arp = cfg.get("host_file"), cfg.get("arp", arp_lookup)
        self.arp_of, self.sweep, self.clock = cfg.get("arp_of", arp_mac_of), cfg.get("sweep", sweep_network), cfg.get("clock", time.time)
        self._last_sweep = 0.0
        try:                                            # the TV's last known address (the router may hand it a new one)
            saved = open(self.host_file).read().strip() if self.host_file else ""
            if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", saved):
                self.host = saved
        except OSError:
            pass
        self.serial = f"{self.host}:{self.port}"
        # Config volumes are the numbers on the TV's own volume bar ("screen units"); Android reports ~3x that.
        pass  # wake now MUTES the TV (duck_volume is no longer used)
        self.max_volume = int(cfg.get("max_volume", 20))      # screen units: voice can never set the TV louder than this
        self.run, self.adb, self.sleep, self.dry, self.log = runner, adb, sleeper, dry_run, log
        self.cancel = __import__("threading").Event()   # set by 'cancel' while a slow action (play <title>) runs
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

    def mac_ok(self):
        """False only when the Mac's ARP table says a DIFFERENT device now sits at the saved address (unknown = fine)."""
        if self.dry or not self.mac:
            return True
        seen = self.arp_of(self.host)
        return not seen or seen == norm_mac(self.mac)

    def rediscover(self):
        """Devices are found by MAC, never trusted by IP (Vi 2026-12-25: the router moved the TV from .56 to .58 and Vini said "can't reach the TV").
        Look the MAC up in the ARP table; if it is missing, sweep the local network (silent, at most once per 30 s) and look again. If the TV
        sits at another address, switch to it and remember it (state/tv-host.txt)."""
        if self.dry or not self.mac:
            return False
        ip = self.arp(self.mac)
        if not ip and self.clock() - self._last_sweep >= 30:
            self._last_sweep = self.clock()
            self.log("tv: not at its saved address; sweeping the local network to find it by MAC")
            self.sweep() if self.sweep is not sweep_network else sweep_network(containing=self.host)    # only the TV's own network
            ip = self.arp(self.mac)
        if not ip or ip == self.host:
            return False
        self.log(f"tv moved: {self.host} -> {ip} (found by MAC)")
        self.host, self.serial = ip, f"{ip}:{self.port}"
        if self.host_file:
            try:
                open(self.host_file, "w").write(ip + "\n")
            except OSError:
                pass
        return True

    def ensure(self):
        if not self.mac_ok():                           # another device took the TV's old address: do not talk to it
            self.log(f"tv: {self.host} now belongs to another device (MAC differs)")
            if self.rediscover() and self.connect() and self.reachable():
                return True
            return False
        if self.reachable() or (self.connect() and self.reachable()):
            return True
        return self.rediscover() and self.connect() and self.reachable()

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
        for addr in wol_targets(self.host):
            for port in (9, 7):
                try:
                    for _ in range(2):
                        s.sendto(pkt, (addr, port))
                except OSError:
                    pass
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

    # -- playback position (from the TV's media session) ----------------------------------------
    SEEK_STEP = 10      # seconds per left/right key in the players tested (Hotstar)

    def media_state(self):
        """"PLAYING" | "PAUSED" | "BUFFERING" | "IDLE" (reachable, nothing playing: menu or screen off) | "UNKNOWN" (TV did not answer)."""
        code, out = self._adb("shell", "dumpsys media_session", timeout=12)
        if code != 0:
            return "UNKNOWN"
        m = re.search(r"state=(PLAYING|PAUSED|BUFFERING)\(\d\)", out)
        return m.group(1) if m else "IDLE"

    def playback(self):
        """(state, position in seconds right now, speed) of the playing/paused/buffering media, or None.
        The TV reports the position as of its last update, so add the time since then (TV uptime clock)."""
        code, out = self._adb("shell", "cat /proc/uptime; dumpsys media_session", timeout=12)
        if code != 0:
            return None
        m_up = re.match(r"\s*([0-9.]+)", out)
        for m in re.finditer(r"state=(PLAYING|PAUSED|BUFFERING)\(\d\), position=(\d+), buffered position=\d+, speed=([0-9.]+), updated=(\d+)", out):
            state, pos, speed, upd = m.group(1), int(m.group(2)), float(m.group(3)), int(m.group(4))
            now = pos
            if m_up and state == "PLAYING":
                now = pos + max(0, int(float(m_up.group(1)) * 1000) - upd) * speed
            return state, now / 1000.0, speed
        return None

    def ensure_playing(self):
        """Players ignore left/right while paused: resume first (the pause was Vi's, so say so afterwards)."""
        pb = self.playback()
        if pb and pb[0] == "PAUSED":
            self.key("play")
            self.sleep(1.2)
            self.resumed = True

    resumed = False

    def seek_by(self, seconds):
        presses = min(180, round(abs(seconds) / self.SEEK_STEP))
        if presses == 0:
            return True
        self.press("right" if seconds > 0 else "left", presses)
        return True

    def seek_to(self, target):
        """Move to an absolute time with left/right keys, then check the position and correct once."""
        self.ensure_playing()
        last = None
        for _ in range(4):                      # each round moves at most 30 min (180 key presses)
            pb = self.playback()
            if pb is None:
                return False
            diff = target - pb[1]
            if abs(diff) <= self.SEEK_STEP:
                return True
            if last is not None and abs(diff) >= abs(last) - 1:
                return False                    # the last round did not get closer: this player ignores the keys, stop
            last = diff
            self.seek_by(diff)
            self.sleep(2.5)
        pb = self.playback()
        return pb is not None and abs(target - pb[1]) <= 2 * self.SEEK_STEP

    def restart_playback(self):
        """Start the current video from the beginning (the 'previous' media key does it in Hotstar); verify."""
        self.key("previous")
        self.sleep(2.5)
        pb = self.playback()
        if pb is not None and pb[1] < 15:
            return True
        return self.seek_to(0)

    # -- reading the screen + Google TV search -------------------------------------------------
    def ui_nodes(self):
        """What is on screen right now, as [{text, desc, cls, box}] (Google TV's own screens expose their text)."""
        if self.dry:
            return []
        self._adb("shell", "uiautomator", "dump", "/sdcard/hv.xml", timeout=15)
        code, out = self._adb("shell", "cat", "/sdcard/hv.xml", timeout=15)
        if code != 0 or "<hierarchy" not in out:
            return []
        try:
            root = ET.fromstring(out[out.index("<?xml"):] if "<?xml" in out else out)
        except ET.ParseError:
            return []
        nodes = []
        for n in root.iter("node"):
            m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", n.get("bounds", ""))
            if m:
                nodes.append({"text": n.get("text", ""), "desc": n.get("content-desc", ""), "cls": n.get("class", ""), "click": n.get("clickable") == "true", "focusable": n.get("focusable") == "true",
                              "box": tuple(int(g) for g in m.groups())})
        return nodes

    def launch(self, pkg):
        for cat in ("LAUNCHER", "LEANBACK_LAUNCHER"):           # Prime Video and Crunchyroll TV apps only have the leanback one
            code, out = self._adb("shell", "monkey", "-p", pkg, "-c", f"android.intent.category.{cat}", "1")
            if code == 0 and "No activities found" not in out:
                return True
        return False

    def type_text(self, text):
        t = clean_typed_text(text).replace("%", "").replace("'", "").replace(" ", "%s")
        return self._adb("shell", "input", "text", f"'{t}'")[0] == 0

    def tap(self, x, y):
        return self._adb("shell", "input", "tap", str(int(x)), str(int(y)))[0] == 0

    def screenshot(self):
        """(exit code, PNG bytes) of what the TV shows right now (adb exec-out screencap)."""
        if self.dry:
            return 1, b""
        try:
            p = subprocess.run([self.adb, "-s", self.serial, "exec-out", "screencap", "-p"], capture_output=True, timeout=15)
        except (subprocess.TimeoutExpired, OSError):
            return 1, b""
        return p.returncode, p.stdout

    def tap_box(self, box):
        x, y = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
        return self._adb("shell", "input", "tap", str(x), str(y))[0] == 0

    # Buttons on a Google TV title page: "JioHotstar, Watch now". Only free-to-play ones are ever pressed;
    # Rent / Buy are reported but NEVER pressed (they cost money).
    PLAY_WORDS = r"Watch now|Watch free|Watch with ads|Resume|Continue|Play|Start watching|Watch trailer"
    PAY_WORDS = r"Rent|Buy|Subscribe|Purchase"

    def _providers(self, nodes):
        free, paid = [], []
        for n in nodes:
            if n["cls"].endswith("Button") and n["desc"]:
                m = re.match(rf"^(.+?),\s*({self.PLAY_WORDS})\b", n["desc"], re.I)
                if m and "trailer" not in m.group(2).lower():
                    free.append((m.group(1).strip(), n["box"]))
                    continue
                m = re.match(rf"^(.+?),\s*({self.PAY_WORDS})\b", n["desc"], re.I)
                if m:
                    paid.append(m.group(1).strip())
        return free, paid

    pending = None
    agent = None            # set by main: agent(goal, query) -> reply, or None when Claude is unavailable

    def _after_play(self, said, restart):
        if not restart:
            return said
        for _ in range(12):                      # wait for the player to start (profile pickers can delay it)
            self._nap(2.5)
            pb = self.playback()
            if pb and pb[0] == "PLAYING" and pb[1] > 3:
                return said[:-1] + ", from the beginning." if self.restart_playback() else said + " I couldn't restart it."
        return said + " It didn't start playing, so I couldn't go back to the beginning."

    def _nap(self, seconds):
        """Sleep in short slices so a spoken 'cancel' stops a slow action within a fraction of a second."""
        left = float(seconds)
        while left > 0:
            if self.cancel.is_set():
                raise Cancelled()
            step = min(0.25, left)
            self.sleep(step)
            left -= step
        if self.cancel.is_set():
            raise Cancelled()

    def play_title(self, title, restart=False, provider=None):
        self.cancel.clear()
        try:
            return self._play_title(title, restart, provider)
        except Cancelled:
            self.pending = None
            return "Cancelled."

    def _play_title(self, title, restart=False, provider=None):
        """'play Doctor Strange': Google TV's own search (the Gemini tab), then press the provider's Watch now.
        restart=True: once it is playing, jump back to the start (otherwise it resumes where you stopped)."""
        self.pending = None
        if provider and provider not in self.IN_APP and self.agent is not None:   # Claude looks at the app's screen (Vi's ask)
            pkg = next((p for k, p in self.apps.items() if provider in re.sub(r"[^a-z0-9]", "", k.lower())), None)
            if pkg and self.launch(pkg):
                self._nap(3.5)
                goal = (f"The {provider} app is open on the TV. Find its search, search for the title, open the best matching "
                        f"result and start playing it. Stop (done) when it is playing or when it only needs a profile choice.")
                done = self.agent(goal, title)
                if done:
                    return self._after_play(done, restart) if restart else done
        if provider and provider in self.IN_APP:         # an app whose own search I can read: use it, not Gemini (Vi's ask)
            done = self.in_app_play(provider, title, restart)
            if done:
                return done
        self.key("home")
        self._nap(1.8)
        nodes = self.ui_nodes()
        field = next((n for n in nodes if n["cls"].endswith("EditText")), None)
        if field is None:
            tab = next((n for n in nodes if n["text"] == "Gemini"), None)
            if tab is None:
                return "I couldn't find Google TV's search."
            self.tap_box(tab["box"])
            self._nap(2.2)
            field = next((n for n in self.ui_nodes() if n["cls"].endswith("EditText")), None)
            if field is None:
                return "I couldn't find Google TV's search box."
        self.tap_box(field["box"])
        self._nap(1.2)
        t = title.replace("%", "").replace("'", "").replace(" ", "%s")
        self._adb("shell", "input", "text", f"'{t}'")
        self._nap(0.8)
        self.key("enter")
        free, paid = [], []
        for _ in range(6):                               # results take a few seconds
            self._nap(1.5)
            free, paid = self._providers(self.ui_nodes())
            if free or paid:
                break
        if provider:                                     # "play X on Prime Video": use that app or say it isn't there
            key = lambda n: re.sub(r"[^a-z0-9]", "", n.lower())
            mine = [(n, b) for n, b in free if provider in key(n)]
            if mine:
                free = mine[:1]
            elif any(provider in key(n) for n in paid):
                return f"{title} is only to rent or buy on {provider}. I won't pay for it."
            elif free:
                names = list(dict.fromkeys(n for n, _ in free))
                self.pending = {"time": __import__("time").time(), "options": free, "title": title, "restart": restart}
                return f"{title} isn't free on {provider}. It is on {', '.join(names[:-1]) + ' and ' if len(names) > 1 else ''}{names[-1]}. Which one?"
            else:
                return f"I couldn't find {title} on {provider}."
        if not free and paid:
            return f"{title} is only available to rent or buy on {', '.join(dict.fromkeys(paid))}. I won't pay for it."
        if not free:
            return f"I searched for {title}. Please pick from the screen, say select or move down."
        names = list(dict.fromkeys(n for n, _ in free))
        if len(names) == 1:
            self._nap(0)
            self.tap_box(free[0][1])
            return self._after_play(f"Playing {title} on {names[0]}.", restart)
        self.pending = {"time": __import__("time").time(), "options": free, "title": title, "restart": restart}
        return f"{title} is on {', '.join(names[:-1])} and {names[-1]}. Which one?"

    # -- searching INSIDE an app whose screens the TV can read (Vi: "it used gemini again": use the app you named) ----------
    # Verified live: Crunchyroll. Netflix, Prime Video and YouTube hide their screens, so they keep using Google TV's search.
    def _find(self, nodes, pattern, cls=None):
        rx = re.compile(pattern, re.I)
        return next((n for n in nodes if rx.search(n["text"] or n["desc"]) and (cls is None or n["cls"].endswith(cls))), None)

    def next_episode(self):
        """Fast path for apps whose player exposes a 'Next Episode' button (Crunchyroll). None = not possible here.
        Verified by the playback position: a new episode starts near 0."""
        before = self.playback()
        self.key("select")                      # shows the player controls (and may pause)
        self._nap(1.0)
        nodes = self.ui_nodes()
        node = self._find(nodes, r"Next Episode")
        if node is None:
            return None
        self.tap_box(self.button_for(node, nodes))
        self._nap(4.0)
        after = self.playback()
        if before and after and after[1] < before[1] - 30:
            if after[0] == "PAUSED":
                self.key("play")
            return "Playing the next episode."
        if after and after[0] == "PAUSED":
            self.key("play")                    # undo the pause my select caused
        return "I pressed Next Episode, but it didn't change. This may be the latest episode available."

    def button_for(self, label_node, nodes):
        """The smallest clickable/focusable node around a text label (the real button), else the label itself."""
        lx, ly = (label_node["box"][0] + label_node["box"][2]) // 2, (label_node["box"][1] + label_node["box"][3]) // 2
        around = [n for n in nodes if (n.get("click") or n.get("focusable")) and n["box"][0] <= lx <= n["box"][2] and n["box"][1] <= ly <= n["box"][3]]
        return min(around, key=lambda n: (n["box"][2] - n["box"][0]) * (n["box"][3] - n["box"][1]))["box"] if around else label_node["box"]

    def in_app_play(self, provider, title, restart):
        """Returns a spoken reply, or None when the app can't be driven this way (then Google TV's search is used)."""
        pkg = next((p for k, p in self.apps.items() if provider in re.sub(r"[^a-z0-9]", "", k.lower())), None)
        if not pkg or provider not in self.IN_APP:
            return None
        if not self.launch(pkg):
            return None
        self._nap(3.5)
        nodes = self.ui_nodes()
        if not nodes:
            return None                                     # screen not readable: caller falls back
        btn = self._find(nodes, r"Search\. Button|^Search$")
        if not btn:
            self.key("back"); self._nap(1.2)
            nodes = self.ui_nodes()
            btn = self._find(nodes, r"Search\. Button|^Search$")
        if not btn:
            return None
        self.tap_box(btn["box"]); self._nap(2.0)
        field = next((n for n in self.ui_nodes() if n["cls"].endswith("EditText")), None)
        if field is None:
            return None
        self.tap_box(field["box"]); self._nap(0.8)
        t = title.replace("%", "").replace("'", "").replace(" ", "%s")
        self._adb("shell", "input", "text", f"'{t}'")
        self._nap(0.8)
        self.key("enter")
        hit = None
        for _ in range(5):
            self._nap(1.5)
            hit = self._find(self.ui_nodes(), r"item 1 of \d+")
            if hit:
                break
        if not hit:
            return f"I searched {provider} for {title} but found nothing."
        self._nap(0)
        self.tap_box(hit["box"]); self._nap(3.0)
        nodes = self.ui_nodes()
        go = self._find(nodes, r"^(CONTINUE|START WATCHING|WATCH NOW|PLAY|RESUME|WATCH)\b")
        if go is None:
            return f"I opened {title} in {provider}. Say select to start it."
        self._nap(0)
        self.tap_box(self.button_for(go, nodes))
        return self._after_play(f"Playing {title} on {provider.capitalize()}.", restart)

    IN_APP = {"crunchyroll"}

    def pick_provider(self, text):
        """Answer to 'Which one?': provider name or 'first/second one'. Returns a reply or None if it isn't an answer."""
        pend = self.pending
        if not pend or __import__("time").time() - pend["time"] > 60:
            self.pending = None
            return None
        t = re.sub(r"[^a-z0-9 ]", " ", text.lower())
        words = t.split()
        ordinals = {"first": 0, "1st": 0, "one": 0, "second": 1, "2nd": 1, "two": 1, "third": 2, "3rd": 2, "three": 2}
        choice = None
        for i, (name, box) in enumerate(pend["options"]):
            key = re.sub(r"[^a-z0-9]", "", name.lower())
            if key and (key in t.replace(" ", "") or any(w and (w in key and len(w) >= 4) for w in words)):
                choice = (name, box)
                break
        if choice is None:
            for w in words:
                if w in ordinals and ordinals[w] < len(pend["options"]):
                    choice = pend["options"][ordinals[w]]
                    break
        if choice is None:
            return None
        self.pending = None
        self.tap_box(choice[1])
        return self._after_play(f"Playing {pend['title']} on {choice[0]}.", pend.get("restart", False))

    # -- intents ---------------------------------------------------------
    def execute(self, intent):
        """Run an intent. Returns the sentence Vini should say."""
        a = intent["action"]
        if a == "help":
            return ("I can turn the TV on or off, open YouTube or Netflix, search YouTube, change the volume, "
                    "mute, pause and play.")
        if a == "power_on":
            if self.ensure() and self.key("power_on"):
                self.log("power_on method=adb")
                return "Turning the TV on."
            self.log("power_on method=wol (adb unreachable: deep standby)")
            self.send_wol()
            for i in range(8):
                self.sleep(5)
                if i in (2, 5):
                    self.send_wol()                  # a TV in deep standby often needs the packet again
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
            ok = self.launch(pkg)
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
        if a == "play_title":
            self.forget_saved_volume()
            return self.play_title(intent["title"], intent.get("restart", False), intent.get("provider"))
        if a == "restart":
            return "Starting over." if self.restart_playback() else "I couldn't restart it."
        if a in ("seek", "seek_to"):
            if self.playback() is None:
                return "Nothing seems to be playing."
            self.resumed = False
            if a == "seek":
                self.ensure_playing()
                before = self.playback()
                self.seek_by(intent["seconds"])
                self.sleep(2.5)
                after = self.playback()
                moved = None if not before or not after else after[1] - before[1] - (2.5 if before[0] == "PLAYING" else 0)
                want = intent["seconds"]
                if moved is not None and abs(moved) < abs(want) * 0.3:
                    return "I pressed the keys, but this player barely moved. Try the arrows on the remote."
                m = abs(want)
                spoken = f"{m // 60} minutes" if m >= 60 and m % 60 == 0 else f"{m} seconds"
                return f"Skipping {'forward' if want > 0 else 'back'} {spoken}."
            ok = self.seek_to(intent["seconds"])
            return f"Jumping to {intent['seconds'] // 60} minutes." if ok else "I couldn't reach that time. This player may not accept seek keys."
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
