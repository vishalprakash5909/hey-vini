"""Vini on the phone (Vi, 2026-12-15): a small web app served from the Hey Vini agent on 127.0.0.1 only.

The page (phone_web/) has a hold-to-talk button; the phone records, this server understands the clip with the same
Whisper models as the Mac microphone and runs the same Vini brain (TV, lights, Hindi, Claude chat). The answer comes back
as text and the phone speaks it. Nothing is spoken on the Mac and no audio is kept.

Who may call it
  * Through the Cloudflare tunnel (vini.vedassync.in): a valid Cloudflare Access token for an admin's email (signature,
    expiry, issuer, audience, email all checked here, the same way the dashboard does it). Anything else is a 403.
  * From this Mac itself (curl, tests): a request that carries no Cloudflare headers and comes from loopback.
  * Fails closed: if the Access data (team domain / audience) is missing, tunnel requests are refused.
"""
import base64
import hashlib
import hmac
import io
import json
import pathlib
import re
import threading
import time
import urllib.request
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

from . import config, wake

WEB = pathlib.Path(__file__).resolve().parent / "phone_web"
SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")
MAX_BODY = 1_000_000                        # ~30 s of 16 kHz mono 16-bit audio
MAX_TEXT = 500
RATE = 16000
# Quick buttons and the app-icon shortcuts only ever send one of these fixed phrases.
QUICK = {
    "pause": "pause", "play": "play", "volume_up": "volume up", "volume_down": "volume down", "mute": "mute",
    "lights_off": "lights off", "lights_on": "lights on", "movie": "movie mode",
}
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"), "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"), "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/icon-192.png": ("icon-192.png", "image/png"), "/icon-512.png": ("icon-512.png", "image/png"),
    "/icon-maskable.png": ("icon-maskable.png", "image/png"),
}


def b64u(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def rs256_ok(signing_input, sig, n, e):
    """RSASSA-PKCS1-v1_5 with SHA-256, in plain Python (no extra packages on this Mac)."""
    k = (n.bit_length() + 7) // 8
    if len(sig) != k or int.from_bytes(sig, "big") >= n:
        return False
    em = pow(int.from_bytes(sig, "big"), e, n).to_bytes(k, "big")
    digest = hashlib.sha256(signing_input).digest()
    pad = k - len(SHA256_PREFIX) - len(digest) - 3
    if pad < 8:
        return False
    return hmac.compare_digest(em, b"\x00\x01" + b"\xff" * pad + b"\x00" + SHA256_PREFIX + digest)


def default_fetch(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "vini-phone"}), timeout=8) as r:
        return json.loads(r.read().decode())


class Access:
    """Checks the Cloudflare Access token. Team domain, audience and admin emails come from security/access/compiled/access.json."""

    def __init__(self, host, path=None, fetch=default_fetch, clock=time.time, emails=None):
        self.host, self.fetch, self.clock = host, fetch, clock
        self.path = pathlib.Path(path) if path else config.APP_DIR.parents[1] / "security" / "access" / "compiled" / "access.json"
        self.override = {e.lower() for e in (emails or [])}
        self.keys, self.keys_at, self.forced_at = {}, 0.0, 0.0

    def settings(self):
        try:
            d = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return None, None, set()
        cf = d.get("cf") or {}
        emails = self.override or {e.lower() for e, u in (d.get("users") or {}).items() if u.get("admin")}
        return cf.get("team_domain"), (cf.get("auds") or {}).get(self.host), emails

    def _keys(self, team, force=False):
        now = self.clock()
        if force and now - self.forced_at < 60:
            force = False                                  # at most one forced refresh a minute
        if self.keys and not force and now - self.keys_at < 3600:
            return self.keys
        if force:
            self.forced_at = now
        data = self.fetch(f"https://{team}/cdn-cgi/access/certs")
        self.keys = {k["kid"]: k for k in data.get("keys", []) if k.get("kty") == "RSA"}
        self.keys_at = now
        return self.keys

    def verify(self, token):
        """Returns the email, or raises ValueError with a short reason (logged, never shown with the token)."""
        team, aud, emails = self.settings()
        if not team or not aud:
            raise ValueError("access not configured")
        try:
            h64, p64, s64 = token.split(".")
            head, claims, sig = json.loads(b64u(h64)), json.loads(b64u(p64)), b64u(s64)
        except Exception:
            raise ValueError("malformed")
        if head.get("alg") != "RS256":
            raise ValueError("alg")
        keys = self._keys(team)
        if head.get("kid") not in keys:
            keys = self._keys(team, force=True)
        key = keys.get(head.get("kid"))
        if not key:
            raise ValueError("unknown key")
        if not rs256_ok(f"{h64}.{p64}".encode(), sig, int.from_bytes(b64u(key["n"]), "big"), int.from_bytes(b64u(key["e"]), "big")):
            raise ValueError("signature")
        if claims.get("iss") != f"https://{team}":
            raise ValueError("issuer")
        if aud not in ([claims.get("aud")] if isinstance(claims.get("aud"), str) else (claims.get("aud") or [])):
            raise ValueError("audience")
        if float(claims.get("exp", 0)) < self.clock():
            raise ValueError("expired")
        email = str(claims.get("email", "")).lower()
        if email not in emails:
            raise ValueError("not allowed")
        return email


def wav_to_audio(body):
    """16 kHz mono 16-bit WAV bytes -> float32 samples. Raises ValueError for anything else."""
    try:
        with wave.open(io.BytesIO(body), "rb") as w:
            if w.getnchannels() != 1 or w.getsampwidth() != 2 or w.getframerate() != RATE:
                raise ValueError("need 16 kHz mono 16-bit wav")
            frames = w.readframes(w.getnframes())
    except (wave.Error, EOFError):
        raise ValueError("not a wav file")
    if len(frames) < 3200:
        raise ValueError("too short")
    return np.frombuffer(frames, dtype="<i2").astype("float32") / 32768.0


def lang_of(text):
    return "hi" if len(re.findall(r"[ऀ-ॿ]", text)) >= 2 else "en"


class Phone:
    """What a request does, separate from HTTP so it is easy to test."""

    def __init__(self, vini, cfg):
        self.vini, self.cfg = vini, cfg
        self.lock = threading.Lock()

    def say(self, text, audio=None):
        text = " ".join(str(text).split())[:MAX_TEXT]
        if not text:
            return {"heard": "", "reply": "I didn't catch that.", "lang": "en"}
        if not self.lock.acquire(timeout=90):
            return {"heard": text, "reply": "I'm busy with another request.", "lang": "en"}
        try:
            reply, it = self.vini.phone_say(text, audio)
        finally:
            self.lock.release()
        reply = reply or ("Done." if it else "Sorry, I didn't get that.")
        return {"heard": text, "reply": reply, "lang": lang_of(reply), "action": (it or {}).get("action")}

    def hear(self, audio):
        """A voice clip from the phone: the same recognition as the Mac microphone, then the same brain."""
        v = self.vini
        text = v.transcribe(audio)
        woke, rest = wake.match_wake(text, v.cfg["wake"]["phrases"])
        text = (rest if woke else text).strip()
        if not text:
            text = v.hear_again(audio, "")
        return self.say(text, audio)

    def quick(self, key):
        if key not in QUICK:
            return None
        return self.say(QUICK[key])


class Handler(BaseHTTPRequestHandler):
    server_version = "vini-phone"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *a):                       # never log paths with spoken text; one short line per API call
        pass

    # ---- plumbing
    def send(self, code, body=b"", ctype="application/json", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; media-src 'self' blob:; manifest-src 'self'; worker-src 'self'; frame-ancestors 'none'")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def authorized(self):
        s = self.server
        host = (self.headers.get("Host") or "").split(":")[0].lower()
        if host not in s.hosts:
            return False
        remote = any(self.headers.get(h) for h in ("Cf-Ray", "Cf-Connecting-Ip", "Cf-Access-Jwt-Assertion", "X-Forwarded-For"))
        if not remote:
            return s.allow_local and self.client_address[0] in ("127.0.0.1", "::1")
        tok = self.headers.get("Cf-Access-Jwt-Assertion")
        if not tok:
            m = re.search(r"(?:^|;\s*)CF_Authorization=([^;]+)", self.headers.get("Cookie") or "")
            tok = m.group(1) if m else None
        if not tok:
            return False
        try:
            s.access.verify(tok)
            return True
        except ValueError as e:
            s.log(f"phone: token rejected ({e})")
            return False
        except Exception as e:
            s.log(f"phone: token check failed ({type(e).__name__})")
            return False

    # ---- routes
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/health":
            return self.send(200, {"ok": True})
        if not self.authorized():
            return self.send(403, {"error": "forbidden"})
        if path in STATIC:
            name, ctype = STATIC[path]
            try:
                return self.send(200, (WEB / name).read_bytes(), ctype)
            except OSError:
                return self.send(404, {"error": "missing"})
        return self.send(404, {"error": "not found"})

    def do_POST(self):
        path = self.path.split("?")[0]
        if not self.authorized():
            return self.send(403, {"error": "forbidden"})
        if self.headers.get("X-Vini-App") != "1":           # a plain cross-site form post cannot set this header
            return self.send(403, {"error": "forbidden"})
        origin = self.headers.get("Origin")
        if origin and (re.sub(r"^https?://", "", origin).split(":")[0].lower() not in self.server.hosts):
            return self.send(403, {"error": "forbidden"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0 or n > MAX_BODY:
            return self.send(413, {"error": "too big"})
        body = self.rfile.read(n) if n else b""
        s = self.server
        try:
            if path == "/api/say":
                j = json.loads(body or b"{}")
                if "quick" in j:
                    out = s.phone.quick(str(j["quick"]))
                    if out is None:
                        return self.send(400, {"error": "unknown button"})
                    return self.send(200, out)
                return self.send(200, s.phone.say(j.get("text", "")))
            if path == "/api/audio":
                return self.send(200, s.phone.hear(wav_to_audio(body)))
        except ValueError as e:
            return self.send(400, {"error": str(e)})
        except Exception as e:
            s.log(f"phone: error {type(e).__name__}")
            return self.send(500, {"error": "Vini hit a problem."})
        return self.send(404, {"error": "not found"})


class PhoneServer(ThreadingHTTPServer):
    daemon_threads = True


def make_server(vini, cfg, log=print, port=None, access=None):
    pc = cfg.get("phone", {})
    srv = PhoneServer(("127.0.0.1", int(pc.get("port", 8326)) if port is None else port), Handler)
    srv.hosts = {h.lower() for h in pc.get("hosts", ["vini.vedassync.in"])} | {"localhost", "127.0.0.1"}
    srv.allow_local = bool(pc.get("allow_local", True))
    srv.access = access or Access(pc.get("hosts", ["vini.vedassync.in"])[0], emails=pc.get("emails"))
    srv.phone = Phone(vini, cfg)
    srv.log = log
    return srv


def start(vini, cfg, log=print):
    """Called by the agent at start-up. Returns the server (or None when switched off)."""
    if not cfg.get("phone", {}).get("enabled", False):
        return None
    srv = make_server(vini, cfg, log)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    log(f"phone app server on 127.0.0.1:{srv.server_address[1]}")
    return srv
