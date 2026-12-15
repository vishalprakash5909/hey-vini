"""Control WiZ smart bulbs on the home network (Vi's Philips/WiZ bulbs, no bridge): local UDP, port 38899, no cloud, no account,
no cost. Only the bulbs listed in config.local.toml [lights] are ever contacted. Needs "Allow local communication" ON in the
WiZ app (Settings > Security) on newer firmware; the five bulbs here already answer.
"""
import json
import pathlib
import re
import socket
import threading

PORT = 38899
SCENES = {"ocean": 1, "romance": 2, "romantic": 2, "sunset": 3, "party": 4, "fireplace": 5, "cozy": 6, "forest": 7, "pastel": 8,
          "wake up": 9, "bedtime": 10, "warm white": 11, "daylight": 12, "cool white": 13, "night light": 14, "night": 14,
          "focus": 15, "relax": 16, "tv": 18, "tv time": 18, "movie": 18, "plant growth": 19, "spring": 20, "summer": 21,
          "fall": 22, "deep dive": 23, "jungle": 24, "mojito": 25, "club": 26, "christmas": 27, "halloween": 28,
          "candlelight": 29, "candle": 29, "golden white": 30, "pulse": 31, "steampunk": 32}
COLORS = {"red": (255, 0, 0), "green": (0, 255, 0), "blue": (0, 0, 255), "yellow": (255, 200, 0), "orange": (255, 90, 0),
          "purple": (130, 0, 255), "pink": (255, 40, 120), "cyan": (0, 220, 255), "magenta": (255, 0, 200), "white": None}
TEMPS = {"warm": 2700, "warm white": 2700, "soft": 2700, "cool": 5000, "cool white": 5000, "daylight": 6200, "neutral": 4000}


def udp(ip, payload, timeout=1.5, retries=3):
    """Send one JSON message to a bulb and return its reply (dict) or None."""
    data = json.dumps(payload).encode()
    for _ in range(retries):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(timeout)
        try:
            s.sendto(data, (ip, PORT))
            reply, _ = s.recvfrom(2048)
            return json.loads(reply)
        except (OSError, ValueError):
            continue
        finally:
            s.close()
    return None


def scan(timeout=2.0, broadcast=("255.255.255.255",)):
    """Find bulbs by broadcasting getPilot. Returns {ip: state}. (Only used by `bin/heyvini lights-scan`.)"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.settimeout(0.5)
    msg = json.dumps({"method": "getPilot", "params": {}}).encode()
    found = {}
    import time
    for _ in range(3):
        for dst in broadcast:
            try:
                s.sendto(msg, (dst, PORT))
            except OSError:
                pass
        end = time.time() + timeout
        while time.time() < end:
            try:
                d, a = s.recvfrom(2048)
                found[a[0]] = json.loads(d).get("result", {})
            except (socket.timeout, ValueError):
                break
    s.close()
    return found


class Lights:
    """A bulb is found by its address, but a router can hand a bulb a new address after a power cut. Every bulb therefore also has a
    `mac` in the config: when a bulb does not answer, the network is scanned once, the bulb is found again by its mac and the new
    address is remembered (in memory and in a small cache file), so switching bulbs off and on never breaks Vini."""

    def __init__(self, cfg, send=udp, scanner=scan, cache=None, clock=None):
        import time as _t
        self.cfg = cfg or {}
        self.send, self.scanner = send, scanner
        self.clock = clock or _t.time
        self.bulbs = [b for b in self.cfg.get("bulbs", []) if b.get("ip")]
        self.cache = pathlib.Path(cache) if cache else pathlib.Path.home() / "Library" / "Caches" / "hey-vini" / "lights-ip.json"
        self.ips, self._last_scan = {}, -1e9
        try:
            self.ips = {m: ip for m, ip in json.loads(self.cache.read_text()).items() if any(b.get("mac") == m for b in self.bulbs)}
        except (OSError, ValueError, AttributeError):
            self.ips = {}

    def _ip(self, b):
        return self.ips.get(b.get("mac")) or b["ip"]

    def _rescan(self):
        """Look for bulbs again (at most once every 30 s). True if any address was learned."""
        if self.clock() - self._last_scan < 30:
            return False
        self._last_scan = self.clock()
        try:
            found = self.scanner(timeout=2.0) or {}
        except OSError:
            return False
        changed = False
        for ip, st in found.items():
            mac = (st or {}).get("mac")
            mine = [b for b in self.bulbs if mac and b.get("mac") == mac]
            if not mine:
                continue
            if ip == mine[0]["ip"]:                      # back at its configured address: no override needed
                changed = self.ips.pop(mac, None) is not None or changed
            elif self.ips.get(mac) != ip:
                self.ips[mac], changed = ip, True
        if changed:
            try:
                self.cache.parent.mkdir(parents=True, exist_ok=True)
                self.cache.write_text(json.dumps(self.ips))
            except OSError:
                pass
        return changed

    def _call(self, b, payload):
        """Send to a bulb; if it does not answer, find it again by its mac and try its new address once."""
        used = self._ip(b)
        r = self.send(used, payload)
        if r is None and b.get("mac") and self._rescan():
            new = self._ip(b)
            if new != used:
                r = self.send(new, payload)
        return r

    def rooms(self):
        return sorted({str(b.get("room", "")).lower() for b in self.bulbs if b.get("room")} |
                      {str(b.get("name", "")).lower() for b in self.bulbs if b.get("name")})

    def pick(self, room):
        if not room:
            return self.bulbs
        r = room.lower()
        return [b for b in self.bulbs if r in (str(b.get("room", "")).lower(), str(b.get("name", "")).lower())]

    def _each(self, bulbs, fn):
        out, lock = [], threading.Lock()

        def work(b):
            r = fn(b)
            with lock:
                out.append(r)
        ts = [threading.Thread(target=work, args=(b,), daemon=True) for b in bulbs]
        for t in ts:
            t.start()
        for t in ts:
            t.join(4)
        return out

    def _set(self, bulbs, params):
        res = self._each(bulbs, lambda b: self._call(b, {"method": "setPilot", "params": params}))
        return sum(1 for r in res if r and not r.get("error")), len(bulbs)

    def apply(self, it):
        """it = {'op': power|bright|bright_rel|color|temp|scene, 'value': ..., 'room': optional}. Returns a sentence to speak."""
        if not self.bulbs:
            return "I don't have any lights set up yet."
        bulbs = self.pick(it.get("room"))
        if not bulbs:
            return f"I don't know a light called {it.get('room')}."
        op, v = it.get("op"), it.get("value")
        what = (it.get("room") or "lights")
        if op == "power":
            ok, n = self._set(bulbs, {"state": bool(v)})
            msg = f"{what.capitalize()} {'on' if v else 'off'}."
        elif op == "bright":
            ok, n = self._set(bulbs, {"state": True, "dimming": max(10, min(100, int(v)))})
            msg = f"{what.capitalize()} at {max(10, min(100, int(v)))} percent."
        elif op == "bright_rel":
            def one(b):
                cur = self._call(b, {"method": "getPilot", "params": {}})
                d = (cur or {}).get("result", {}).get("dimming")
                if d is None:
                    return None
                return self._call(b, {"method": "setPilot", "params": {"state": True, "dimming": max(10, min(100, int(d) + int(v)))}})
            res = self._each(bulbs, one)
            ok, n = sum(1 for r in res if r and not r.get("error")), len(bulbs)
            msg = f"{what.capitalize()} {'brighter' if int(v) > 0 else 'dimmer'}."
        elif op == "color":
            rgb = COLORS.get(str(v))
            if rgb is None and str(v) != "white":
                return "I don't know that colour."
            params = {"state": True, "temp": 4000} if rgb is None else {"state": True, "r": rgb[0], "g": rgb[1], "b": rgb[2]}
            ok, n = self._set(bulbs, params)
            msg = f"{what.capitalize()} {v}."
        elif op == "temp":
            ok, n = self._set(bulbs, {"state": True, "temp": max(2200, min(6500, int(v)))})
            msg = f"{what.capitalize()} {'warm' if int(v) <= 3000 else 'cool'} white."
        elif op == "scene":
            sid = SCENES.get(str(v))
            if sid is None:
                return "I don't know that lighting mode."
            ok, n = self._set(bulbs, {"state": True, "sceneId": sid})
            msg = f"{str(v).capitalize()} mode."
        else:
            return "I can't do that with the lights."
        if ok == 0:
            return "The lights didn't answer. Are they on Wi-Fi?"
        if ok < n:
            return msg + f" {n - ok} of {n} didn't answer."
        return msg
