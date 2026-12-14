"""Hey Vini main loop. `python -m heyvini.main [--dry-run] [--config path]`; CLI helper: bin/heyvini."""
import argparse
import queue
import sys
import time
from collections import deque
from pathlib import Path

from . import audio, config, intent as intents, stt, wake
from .speak import say
from .tv import TV


def log(msg):
    print(time.strftime("%Y-%m-%d %H:%M:%S ") + msg, flush=True)


class Vini:
    def __init__(self, cfg, dry_run=False, transcribe=None, speak=None):
        self.cfg, self.dry = cfg, dry_run
        self.tv = TV(cfg["tv"], dry_run=dry_run, log=log)
        self.apps = cfg["tv"]["apps"]
        self.transcribe = transcribe or (lambda a: stt.transcribe(a, cfg["stt"], cfg["audio"]["sample_rate"]))
        self.speak = speak or (lambda t: say(t, cfg["reply"].get("voice", ""), dry_run, log))
        self.recent = deque(maxlen=64)

    def rate_ok(self):
        now, lim = time.time(), int(self.cfg["reply"].get("max_commands_per_minute", 10))
        while self.recent and now - self.recent[0] > 60:
            self.recent.popleft()
        if len(self.recent) >= lim:
            return False
        self.recent.append(now)
        return True

    def dbg(self, label, text):
        if self.cfg.get("debug", {}).get("log_transcripts"):    # off by default: words are never logged normally
            log(f"heard[{label}]: {text}")

    def handle_command(self, text):
        self.dbg("command", text)
        it = intents.parse(text, self.apps, self.cfg.get("llm"))
        if not it:
            log("action=none")
            self.speak("Sorry, I didn't get that.")
            return None
        if not self.rate_ok():
            self.speak("Too many commands, please wait a moment.")
            return None
        log("action=" + it["action"])              # the action only, never the spoken words
        self.speak(self.tv.execute(it))
        return it

    def on_segment(self, seg, next_segment):
        """next_segment(timeout_s) -> audio or None; used to wait for the command after the wake phrase."""
        heard = self.transcribe(seg)
        self.dbg("segment", heard)
        woke, rest = wake.match_wake(heard, self.cfg["wake"]["phrases"])
        if not woke:
            return False
        log("wake")
        try:
            self.tv.duck()
            if not rest.strip():
                self.speak("Yes?")
                cmd_seg = next_segment(float(self.cfg["wake"].get("command_window_s", 7)))
                rest = self.transcribe(cmd_seg) if cmd_seg is not None else ""
                self.dbg("followup", rest)
            if rest.strip():
                self.handle_command(rest)
            else:
                self.speak("I didn't hear a command.")
        finally:
            self.tv.restore()
        return True


def run(cfg, dry_run=False):
    a = cfg["audio"]
    dev = audio.pick_input(a["input_device"], log)
    seg = audio.Segmenter(a["sample_rate"], a["energy_threshold"], a["silence_ms"], a["max_segment_s"])
    vini = Vini(cfg, dry_run)
    stream, q = audio.stream_blocks(dev, a["sample_rate"])
    hb = Path(config.APP_DIR.parents[1] / "logs" / "heartbeat" / "hey-vini.txt")
    last_hb = 0.0
    log(f"Hey Vini ready (config {cfg['_path']}, input {dev if dev is not None else 'default'}, dry_run={dry_run})")

    def next_segment(timeout):
        end = time.time() + timeout
        s = audio.Segmenter(a["sample_rate"], a["energy_threshold"], a["silence_ms"], a["max_segment_s"])
        while time.time() < end:
            try:
                r = s.feed(q.get(timeout=0.2))
            except queue.Empty:
                continue
            if r is not None:
                return r
        return None

    with stream:
        while True:
            if time.time() - last_hb > 30:
                try:
                    hb.parent.mkdir(parents=True, exist_ok=True); hb.write_text(str(int(time.time())))
                except OSError:
                    pass
                last_hb = time.time()
            try:
                block = q.get(timeout=1)
            except queue.Empty:
                continue
            s = seg.feed(block)
            if s is not None:
                try:
                    if vini.on_segment(s, next_segment):
                        while not q.empty():            # drop audio captured while we were speaking
                            q.get_nowait()
                except Exception as e:                    # never die on one bad segment
                    log(f"error {type(e).__name__}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config"); ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--devices", action="store_true")
    args = ap.parse_args(argv)
    if args.devices:
        for i, n, ch in audio.list_devices():
            print(f"{i}: {n} ({ch} ch)")
        return 0
    run(config.load(args.config), args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
