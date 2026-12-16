"""Fix requests (Vi, 2026-12-16): "Hey Vini, fix this" / "that didn't work" saves what just happened so Claude can pick it up.

One entry is appended to state/fix-requests.md (git-ignored, it holds transcripts): the time, Vi's words and the last lines of
the agent log (what was heard, the action with its settings, what Vini answered). Then a short Telegram alert tells Vi it was saved
(no transcript in the alert). Claude, when Vi says "check Vini fix requests", reads the open entries, finds the cause, fixes it,
runs the tests and marks the entry done. Nothing here edits code or runs anything on its own.
"""
import pathlib
import subprocess
import time

LOG = pathlib.Path.home() / "Library" / "Logs" / "vol1" / "hey-vini.log"
ALERT = pathlib.Path(__file__).resolve().parents[4] / "monitoring" / "alerts" / "bin" / "alert"
CONTEXT_LINES = 60


def tail(path, n=CONTEXT_LINES):
    try:
        lines = pathlib.Path(path).read_text(errors="replace").splitlines()
    except OSError:
        return []
    return lines[-n:]


def save(text, out_path, log_path=LOG, alert=ALERT, now=None, runner=subprocess.run):
    """Append the entry and send the alert. Returns what Vini should say."""
    out = pathlib.Path(out_path)
    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))
    ctx = "\n".join(tail(log_path)) or "(no log lines found)"
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("a") as f:
            f.write(f"\n## {stamp} (open)\nVi said: {' '.join(str(text).split())[:300]}\n\nLog before the request:\n```\n{ctx}\n```\n")
    except OSError:
        return "Sorry, I couldn't save that."
    try:
        if pathlib.Path(alert).exists():
            runner([str(alert), "Vini: a fix request was saved. Tell Claude: check Vini fix requests."], timeout=20, capture_output=True)
    except Exception:
        pass                                              # the note is saved; the alert is only a nudge
    return "Noted. I saved what just happened so Claude can fix it."


def open_entries(path):
    """The titles of entries still marked (open), for `bin/heyvini fixes`."""
    try:
        return [l[3:] for l in pathlib.Path(path).read_text().splitlines() if l.startswith("## ") and l.rstrip().endswith("(open)")]
    except OSError:
        return []


def close_latest(path, note):
    """Mark the newest open entry as handled, e.g. (fixed ab12cd3: ...). Returns True if one was found."""
    p = pathlib.Path(path)
    try:
        lines = p.read_text().splitlines()
    except OSError:
        return False
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].startswith("## ") and lines[i].rstrip().endswith("(open)"):
            lines[i] = lines[i].rstrip()[:-len("(open)")] + f"({' '.join(note.split())[:200]})"
            p.write_text("\n".join(lines) + "\n")
            return True
    return False
