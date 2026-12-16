import queue
import subprocess
import sys

import numpy as np
import sounddevice as sd


def list_devices():
    return [(i, d["name"], d["max_input_channels"]) for i, d in enumerate(sd.query_devices()) if d["max_input_channels"] > 0]


def pick_input(name_substr, log=print, fallback=None):
    """Device index whose name contains name_substr, else the one for `fallback` (e.g. the MacBook mic while the speakerphone is away),
    else the system default (never crashes the service)."""
    for want in (name_substr, fallback):
        w = (want or "").lower()
        for i, name, _ in list_devices():
            if w and w in name.lower():
                if want is fallback and name_substr:
                    log(f"input device '{name_substr}' not found, using '{name}'")
                return i
    log(f"WARN input device '{name_substr}' not found, using system default")
    return None


def fresh_input_names(timeout=10):
    """Input device names RIGHT NOW. PortAudio caches its device list inside a running process, so a small helper process asks
    the system again (a Bluetooth speakerphone that left or came back is only seen this way). None if the helper failed."""
    code = "import sounddevice as sd;print('\\n'.join(d['name'] for d in sd.query_devices() if d['max_input_channels']>0))"
    try:
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return [x for x in r.stdout.splitlines() if x.strip()] if r.returncode == 0 else None


def wanted_input(preferred, fallback, names):
    """Which name Vini should listen on given what is connected: the preferred mic when present, else the fallback, else None (system default)."""
    low = [n.lower() for n in names or []]
    for want in (preferred, fallback):
        if want and any(want.lower() in n for n in low):
            return want
    return None


def input_changed(current, preferred, fallback, names):
    """True when the mic Vini is using is no longer the right one: its own device left, or the preferred one came back while on the fallback."""
    if names is None:
        return False                                   # could not ask: change nothing
    return wanted_input(preferred, fallback, names) != current


class Segmenter:
    """Energy gate: yields speech segments cut after `silence_ms` of quiet. Pure/testable via feed()."""

    def __init__(self, rate=16000, threshold=0.012, silence_ms=600, max_s=6, min_ms=300):
        self.rate, self.th = rate, threshold
        self.sil_blocks = int(silence_ms / 30)
        self.max_blocks = int(max_s * 1000 / 30)
        self.min_blocks = int(min_ms / 30)
        self.buf, self.quiet, self.active = [], 0, False
        self.pre = []

    def feed(self, block):
        rms = float(np.sqrt(np.mean(np.square(block)))) if len(block) else 0.0
        loud = rms >= self.th
        if not self.active:
            self.pre = (self.pre + [block])[-4:]          # keep ~120 ms before the speech start
            if loud:
                self.active, self.buf, self.quiet = True, list(self.pre), 0
            return None
        self.buf.append(block)
        self.quiet = 0 if loud else self.quiet + 1
        if self.quiet >= self.sil_blocks or len(self.buf) >= self.max_blocks:
            seg, n = np.concatenate(self.buf), len(self.buf) - self.quiet
            self.active, self.buf, self.quiet, self.pre = False, [], 0, []
            return seg if n >= self.min_blocks else None
        return None


def stream_blocks(device, rate=16000, block_ms=30):
    q = queue.Queue(maxsize=200)

    def cb(indata, frames, t, status):
        try:
            q.put_nowait(indata[:, 0].copy())
        except queue.Full:
            pass

    stream = sd.InputStream(device=device, channels=1, samplerate=rate, blocksize=int(rate * block_ms / 1000),
                            dtype="float32", callback=cb)
    return stream, q
