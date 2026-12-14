import queue

import numpy as np
import sounddevice as sd


def list_devices():
    return [(i, d["name"], d["max_input_channels"]) for i, d in enumerate(sd.query_devices()) if d["max_input_channels"] > 0]


def pick_input(name_substr, log=print):
    """Device index whose name contains name_substr; falls back to the system default (never crashes the service)."""
    want = (name_substr or "").lower()
    for i, name, _ in list_devices():
        if want and want in name.lower():
            return i
    log(f"WARN input device '{name_substr}' not found, using system default")
    return None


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
