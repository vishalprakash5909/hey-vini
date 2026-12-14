import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np


def write_wav(path, audio, rate=16000):
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(pcm.tobytes())


def transcribe_file(wav_path, cfg):
    """whisper.cpp on one short clip. Returns lower-case text ('' on failure)."""
    argv = [cfg["whisper_bin"], "-m", cfg["model"], "-f", str(wav_path), "-nt", "-np", "-l", "en", "-t", "4", "--prompt", "Hey Vini, turn off the TV. Hey Vini, open YouTube."]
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
