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

    def __init__(self, cfg, port=18721):
        self.cfg, self.port, self.proc = cfg, port, None
        self.url = f"http://127.0.0.1:{port}/inference"

    def start(self):
        binary = self.cfg.get("whisper_server_bin", "/opt/homebrew/bin/whisper-server")
        try:
            self.proc = subprocess.Popen([binary, "-m", self.cfg["model"], "--host", "127.0.0.1", "--port", str(self.port),
                                          "-t", "4", "--prompt", prompt_for(self.cfg), "-nt"],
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

    def transcribe(self, audio, rate=16000):
        with tempfile.TemporaryDirectory(prefix="heyvini-") as d:
            wav = Path(d) / "seg.wav"
            write_wav(wav, audio, rate)
            b = uuid.uuid4().hex
            body = b""
            for k, v in (("response_format", "json"), ("temperature", "0.0")):
                body += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
            body += (f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="seg.wav"\r\n'
                     f'Content-Type: audio/wav\r\n\r\n').encode() + wav.read_bytes() + f"\r\n--{b}--\r\n".encode()
            req = urllib.request.Request(self.url, data=body, headers={"Content-Type": f"multipart/form-data; boundary={b}"})
            with urllib.request.urlopen(req, timeout=30) as r:
                txt = json.load(r).get("text", "")
        for junk in ("[BLANK_AUDIO]", "(silence)", "[ Silence ]"):
            txt = txt.replace(junk, "")
        return " ".join(txt.split())
