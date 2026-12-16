import io
import json
import subprocess
import tempfile
import time
import urllib.request
import uuid
import wave
from pathlib import Path

import numpy as np


def write_wav(path, audio, rate=16000):
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(pcm.tobytes())


def transcribe_file(wav_path, cfg):
    """whisper.cpp on one short clip. Returns lower-case text ('' on failure)."""
    argv = [cfg["whisper_bin"], "-m", cfg["model"], "-f", str(wav_path), "-nt", "-np", "-l", "en", "-t", "4", "--prompt", prompt_for(cfg)]
    r = subprocess.run(argv, capture_output=True, text=True, timeout=60)
    txt = r.stdout.strip()
    for junk in ("[BLANK_AUDIO]", "(silence)", "[ Silence ]"):
        txt = txt.replace(junk, "")
    return " ".join(txt.split())


def transcribe(audio, cfg, rate=16000):
    """Audio lives in a temp file only for the duration of the call, then it is deleted."""
    with tempfile.TemporaryDirectory(prefix="heyvini-") as d:
        p = Path(d) / "seg.wav"
        write_wav(p, audio, rate)
        return transcribe_file(p, cfg)


PROMPT = "Hey Vini, turn off the TV. Hey Vini, open YouTube."


def prompt_for(cfg):
    """Base wake prompt plus the names Vi uses often (cfg stt.vocab) so they are spelled right."""
    vocab = cfg.get("vocab") or []
    return PROMPT + (" " + ". ".join(vocab) + "." if vocab else "")


class Server:
    """whisper.cpp server kept running so the model stays loaded (0.1 s per clip instead of 1-10 s when memory is tight).
    Listens on 127.0.0.1 only. Falls back to the one-shot CLI if it is not available."""

    def __init__(self, cfg, port=18721, model=None, language=None):
        self.cfg, self.port, self.proc = cfg, port, None
        self.model, self.language = model or cfg["model"], language
        self.url = f"http://127.0.0.1:{port}/inference"

    def start(self):
        binary = self.cfg.get("whisper_server_bin", "/opt/homebrew/bin/whisper-server")
        try:
            self.proc = subprocess.Popen([binary, "-m", self.model, "--host", "127.0.0.1", "--port", str(self.port),
                                          "-t", "4", "-bs", str(self.cfg.get("beam_size", 5)), "--prompt", prompt_for(self.cfg), "-nt"],
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            self.proc = None
            return False
        for _ in range(60):
            if self.proc.poll() is not None:
                return False
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=1)
                return True
            except urllib.error.HTTPError:
                return True
            except Exception:
                time.sleep(0.5)
        return False

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def transcribe(self, audio, rate=16000, language=None, prompt=None):
        with tempfile.TemporaryDirectory(prefix="heyvini-") as d:
            wav = Path(d) / "seg.wav"
            write_wav(wav, audio, rate)
            b = uuid.uuid4().hex
            body = b""
            lang = language or self.language
            fields = [("response_format", "json"), ("temperature", "0.0")] + ([("language", lang)] if lang else []) \
                + ([("prompt", prompt)] if prompt else [])
            for k, v in fields:
                body += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
            body += (f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="seg.wav"\r\n'
                     f'Content-Type: audio/wav\r\n\r\n').encode() + wav.read_bytes() + f"\r\n--{b}--\r\n".encode()
            req = urllib.request.Request(self.url, data=body, headers={"Content-Type": f"multipart/form-data; boundary={b}"})
            with urllib.request.urlopen(req, timeout=30) as r:
                txt = json.load(r).get("text", "")
        for junk in ("[BLANK_AUDIO]", "(silence)", "[ Silence ]"):
            txt = txt.replace(junk, "")
        return " ".join(txt.split())


class Multi:
    """The bigger multilingual model (Hindi + English) for what is not a plain command: questions and Hindi.
    Starts on first use and shuts down after `multi_idle_s` of silence, because this Mac's memory is tight.
    If the model file is not there, `available()` is False and Vini behaves exactly as before."""

    def __init__(self, cfg, log=lambda m: None, clock=time.time, factory=None, app_dir=None):
        self.cfg, self.log, self.clock = cfg, log, clock
        m = cfg.get("multi_model")
        self.model = None
        if m:
            path = Path(m)
            self.model = path if path.is_absolute() else Path(app_dir or ".") / path
            fb = cfg.get("multi_model_fallback")          # e.g. the smaller model when the big one is missing
            if fb and not self.model.exists():
                fp = Path(fb)
                self.model = fp if fp.is_absolute() else Path(app_dir or ".") / fp
        self.idle_s = float(cfg.get("multi_idle_s", 300))
        self.factory = factory or (lambda: Server(cfg, port=int(cfg.get("multi_port", 18722)), model=str(self.model),
                                                  language=cfg.get("multi_language", "auto")))
        self.srv, self.last = None, 0.0

    def available(self):
        return bool(self.model) and self.model.exists()

    def transcribe(self, audio, rate=16000, language=None, prompt=None):
        """Text, or '' if the model is missing or the server failed (the caller then keeps the quick transcript).
        `language`/`prompt` override the server defaults for this one clip (Hindi pass: language "hi" plus a Hindi prompt)."""
        if not self.available():
            return ""
        try:
            if self.srv is None or not self.srv.alive():
                self.srv = self.factory()
                self.log("multilingual model loading")
                if not self.srv.start():
                    self.srv = None
                    return ""
            self.last = self.clock()
            return self.srv.transcribe(audio, rate, language, prompt) if (language or prompt) else self.srv.transcribe(audio, rate)
        except Exception:
            self.log("multilingual model error")
            return ""

    def reap(self):
        if self.srv is not None and self.clock() - self.last > self.idle_s:
            self.log("multilingual model unloaded (idle)")
            self.srv.stop()
            self.srv = None

    def stop(self):
        if self.srv is not None:
            self.srv.stop()
            self.srv = None
