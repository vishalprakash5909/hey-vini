import base64
import hashlib
import http.client
import io
import json
import random
import threading
import time
import wave

import numpy as np
import pytest

from heyvini import phone
from tests.test_flow import make, CONF

# ---- a throw-away RSA key, pure Python (the real check also needs no packages)


def _prime(bits, rnd):
    while True:
        n = rnd.getrandbits(bits) | (1 << (bits - 1)) | 1
        if all(pow(a, n - 1, n) == 1 for a in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29)) and all(n % p for p in (3, 5, 7, 11, 13)):
            return n


def _key():
    rnd = random.Random(7)
    while True:
        p, q = _prime(512, rnd), _prime(512, rnd)
        e, phi = 65537, (p - 1) * (q - 1)
        if p != q and np.gcd(e, phi % (2 ** 62)) == 1 and pow(e, -1, phi):
            return p * q, e, pow(e, -1, phi)


N, E, D = _key()


def b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def jwk(kid="k1", n=None):
    n = n or N
    return {"kty": "RSA", "kid": kid, "n": b64(n.to_bytes((n.bit_length() + 7) // 8, "big")), "e": b64(E.to_bytes(3, "big"))}


def token(claims=None, kid="k1", alg="RS256", sign_d=None):
    c = {"iss": "https://team.example.cloudflareaccess.com", "aud": ["AUD1"], "exp": time.time() + 600, "email": "vi@example.com", **(claims or {})}
    h64, p64 = b64(json.dumps({"alg": alg, "kid": kid}).encode()), b64(json.dumps(c).encode())
    k = (N.bit_length() + 7) // 8
    dig = hashlib.sha256(f"{h64}.{p64}".encode()).digest()
    em = b"\x00\x01" + b"\xff" * (k - len(phone.SHA256_PREFIX) - len(dig) - 3) + b"\x00" + phone.SHA256_PREFIX + dig
    sig = pow(int.from_bytes(em, "big"), sign_d or D, N).to_bytes(k, "big")
    return f"{h64}.{p64}.{b64(sig)}"


@pytest.fixture
def access_file(tmp_path):
    p = tmp_path / "access.json"
    p.write_text(json.dumps({"cf": {"team_domain": "team.example.cloudflareaccess.com", "auds": {"vini.vedassync.in": "AUD1"}},
                             "users": {"vi@example.com": {"admin": True}, "kid@example.com": {"admin": False}}}))
    return p


def mk_access(path, **kw):
    fetched = []
    a = phone.Access("vini.vedassync.in", path=path, fetch=lambda u: (fetched.append(u) or {"keys": [jwk()]}), **kw)
    return a, fetched


def test_a_valid_token_is_accepted_and_the_keys_are_fetched_once(access_file):
    a, fetched = mk_access(access_file)
    assert a.verify(token()) == "vi@example.com" and a.verify(token()) == "vi@example.com"
    assert fetched == ["https://team.example.cloudflareaccess.com/cdn-cgi/access/certs"]


@pytest.mark.parametrize("claims,why", [
    ({"aud": ["OTHER"]}, "audience"), ({"exp": time.time() - 5}, "expired"),
    ({"iss": "https://evil.example.com"}, "issuer"), ({"email": "kid@example.com"}, "not allowed"),
    ({"email": "stranger@example.com"}, "not allowed"),
])
def test_bad_claims_are_refused(access_file, claims, why):
    a, _ = mk_access(access_file)
    with pytest.raises(ValueError, match=why):
        a.verify(token(claims))


def test_a_forged_or_tampered_token_is_refused(access_file):
    a, _ = mk_access(access_file)
    t = token()
    h, p, s = t.split(".")
    other = json.loads(base64.urlsafe_b64decode(p + "==")); other["email"] = "kid@example.com"
    with pytest.raises(ValueError, match="signature"):
        a.verify(f"{h}.{b64(json.dumps(other).encode())}.{s}")            # payload changed after signing
    with pytest.raises(ValueError, match="signature"):
        a.verify(token(sign_d=D + 2))                                      # signed with the wrong key
    with pytest.raises(ValueError, match="alg"):
        a.verify(token(alg="none"))
    with pytest.raises(ValueError, match="malformed"):
        a.verify("not.a.jwt.at.all")
    with pytest.raises(ValueError, match="unknown key"):
        a.verify(token(kid="zzz"))


def test_it_fails_closed_when_access_is_not_configured(tmp_path):
    a, _ = mk_access(tmp_path / "missing.json")
    with pytest.raises(ValueError, match="not configured"):
        a.verify(token())


def test_the_admins_in_users_yaml_are_the_default_but_config_can_narrow_it(access_file):
    a, _ = mk_access(access_file, emails=["kid@example.com"])
    assert a.verify(token({"email": "kid@example.com"})) == "kid@example.com"
    with pytest.raises(ValueError):
        a.verify(token())


# ---- wav in, words out

def wav_bytes(samples, rate=16000, ch=1):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(ch); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes((np.asarray(samples) * 32767).astype("<i2").tobytes())
    return b.getvalue()


def test_wav_parsing():
    a = phone.wav_to_audio(wav_bytes(np.zeros(16000)))
    assert a.dtype == np.float32 and len(a) == 16000
    for bad in (wav_bytes(np.zeros(16000), rate=44100), wav_bytes(np.zeros(16000), ch=2), wav_bytes(np.zeros(100)), b"RIFFxxxx", b""):
        with pytest.raises(ValueError):
            phone.wav_to_audio(bad)


# ---- the brain: answers are collected for the phone, never spoken on the Mac

def test_phone_say_returns_the_answer_and_does_not_speak_on_the_mac():
    v, spoken, f = make(["unused"])
    reply, it = v.phone_say("volume up")
    assert it["action"] == "volume_up" and reply and spoken == []
    assert v.cap is None and v.background is not None


def test_a_question_goes_to_claude_and_comes_back_as_text():
    v, spoken, f = make(["unused"])
    reply, it = v.phone_say("what is the capital of france")
    assert reply and spoken == [] and it == {"action": "chat"}


def test_the_mac_speaks_again_after_a_phone_request():
    v, spoken, f = make(["unused"])
    v.phone_say("volume up")
    v.speak("hello from the mic")
    assert spoken == ["hello from the mic"]


# ---- HTTP: who gets in

class FakeVini:
    def __init__(self):
        self.cfg, self.asked = CONF, []

    def transcribe(self, audio):
        return "hey vini volume up"

    def hear_again(self, audio, text):
        return text

    def phone_say(self, text, audio=None):
        self.asked.append((text, audio is not None))
        return f"ok {text}", {"action": "x"}


@pytest.fixture
def srv(access_file):
    v = FakeVini()
    a, _ = mk_access(access_file)
    s = phone.make_server(v, {"phone": {"hosts": ["vini.vedassync.in"]}}, log=lambda m: None, port=0, access=a)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s, v
    s.shutdown(); s.server_close()


def call(s, method, path, body=None, headers=None, host="localhost"):
    c = http.client.HTTPConnection("127.0.0.1", s.server_address[1], timeout=5)
    h = {"Host": host, **(headers or {})}
    c.request(method, path, body=body, headers=h)
    r = c.getresponse(); data = r.read(); c.close()
    return r.status, data, r


APP = {"X-Vini-App": "1", "Content-Type": "application/json"}


def test_health_is_open_and_says_nothing_else(srv):
    s, _ = srv
    st, body, _ = call(s, "GET", "/health", headers={"Cf-Ray": "x"}, host="vini.vedassync.in")
    assert st == 200 and json.loads(body) == {"ok": True}


def test_this_mac_can_use_it_without_a_token_but_the_tunnel_cannot(srv):
    s, v = srv
    assert call(s, "GET", "/")[0] == 200
    assert call(s, "GET", "/", headers={"Cf-Ray": "abc"}, host="vini.vedassync.in")[0] == 403        # came through Cloudflare, no token
    assert call(s, "GET", "/", headers={"Cf-Ray": "abc", "Cf-Access-Jwt-Assertion": "junk"}, host="vini.vedassync.in")[0] == 403
    st, body, _ = call(s, "POST", "/api/say", json.dumps({"text": "mute"}), {**APP, "Cf-Ray": "abc"}, "vini.vedassync.in")
    assert st == 403 and v.asked == []


def test_a_valid_token_gets_in_through_the_tunnel_header_or_cookie(srv):
    s, v = srv
    h = {"Cf-Ray": "abc", "Cf-Access-Jwt-Assertion": token()}
    assert call(s, "GET", "/", headers=h, host="vini.vedassync.in")[0] == 200
    h2 = {"Cf-Ray": "abc", "Cookie": f"a=b; CF_Authorization={token()}"}
    assert call(s, "GET", "/app.js", headers=h2, host="vini.vedassync.in")[0] == 200
    st, body, _ = call(s, "POST", "/api/say", json.dumps({"text": "mute"}), {**APP, **h}, "vini.vedassync.in")
    assert st == 200 and json.loads(body)["reply"] == "ok mute" and v.asked == [("mute", False)]


def test_other_host_names_are_refused(srv):
    s, _ = srv
    assert call(s, "GET", "/", host="evil.example.com")[0] == 403


def test_a_forged_forwarding_header_does_not_open_the_door(srv):
    s, _ = srv
    assert call(s, "GET", "/", headers={"X-Forwarded-For": "1.2.3.4"}, host="vini.vedassync.in")[0] == 403


def test_posts_need_the_app_header_and_a_matching_origin(srv):
    s, v = srv
    assert call(s, "POST", "/api/say", json.dumps({"text": "mute"}), {"Content-Type": "application/json"})[0] == 403
    assert call(s, "POST", "/api/say", json.dumps({"text": "mute"}), {**APP, "Origin": "https://evil.example.com"})[0] == 403
    assert call(s, "POST", "/api/say", json.dumps({"text": "mute"}), {**APP, "Origin": "https://vini.vedassync.in"})[0] == 200
    assert v.asked == [("mute", False)]


def test_quick_buttons_send_only_fixed_phrases(srv):
    s, v = srv
    st, body, _ = call(s, "POST", "/api/say", json.dumps({"quick": "lights_off"}), APP)
    assert st == 200 and v.asked == [("lights off", False)]
    assert call(s, "POST", "/api/say", json.dumps({"quick": "rm -rf"}), APP)[0] == 400


def test_audio_goes_through_recognition_and_the_wake_word_is_dropped(srv):
    s, v = srv
    st, body, _ = call(s, "POST", "/api/audio", wav_bytes(np.zeros(16000)), {"X-Vini-App": "1", "Content-Type": "audio/wav"})
    assert st == 200 and v.asked == [("volume up", True)] and json.loads(body)["heard"] == "volume up"


def test_bad_audio_and_big_bodies_are_rejected(srv):
    s, v = srv
    h = {"X-Vini-App": "1", "Content-Type": "audio/wav"}
    assert call(s, "POST", "/api/audio", b"not audio at all", h)[0] == 400
    assert call(s, "POST", "/api/audio", b"x", {**h, "Content-Length": str(phone.MAX_BODY + 1)})[0] == 413      # refused before reading it
    assert v.asked == []


def test_text_is_capped_and_empty_text_does_nothing(srv):
    s, v = srv
    call(s, "POST", "/api/say", json.dumps({"text": "a" * 5000}), APP)
    assert len(v.asked[0][0]) == phone.MAX_TEXT
    st, body, _ = call(s, "POST", "/api/say", json.dumps({"text": "   "}), APP)
    assert json.loads(body)["reply"] == "I didn't catch that." and len(v.asked) == 1


def test_unknown_paths_and_files_outside_the_web_folder_are_not_served(srv):
    s, _ = srv
    assert call(s, "GET", "/../config.local.toml")[0] == 404
    assert call(s, "GET", "/%2e%2e/config.local.toml")[0] == 404
    assert call(s, "GET", "/nope")[0] == 404
    assert call(s, "PUT", "/api/say")[0] in (501, 405)


def test_the_page_files_exist_and_the_manifest_is_valid():
    for name, _ in phone.STATIC.values():
        assert (phone.WEB / name).is_file(), name
    m = json.loads((phone.WEB / "manifest.webmanifest").read_text())
    assert m["display"] == "standalone" and m["start_url"] == "/" and {i["sizes"] for i in m["icons"]} == {"192x192", "512x512"}
    for sc in m["shortcuts"]:
        assert sc["url"].startswith("/?q=") and sc["url"][4:] in phone.QUICK


def test_security_headers_are_set(srv):
    s, _ = srv
    _, _, r = call(s, "GET", "/")
    assert "frame-ancestors 'none'" in r.getheader("Content-Security-Policy") and r.getheader("Cache-Control") == "no-store"
