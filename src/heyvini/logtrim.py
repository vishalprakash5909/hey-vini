"""Keep the agent log to the last N days. Trims IN PLACE (same file, same inode) because launchd keeps the file open
for append: renaming or recreating it would leave the running agent writing into a deleted file."""
import re
import time
from pathlib import Path

STAMP = re.compile(r"^(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2}):(\d{2}) ")


def trim(path, days=7, now=None):
    p = Path(path)
    if not p.exists():
        return 0
    cutoff = (now or time.time()) - days * 86400
    keep, dropped, old = [], 0, False
    with open(p, "r+b") as f:
        data = f.read()
        for line in data.splitlines(keepends=True):
            m = STAMP.match(line.decode("utf-8", "replace"))
            if m:
                ts = time.mktime(tuple(int(g) for g in m.groups()) + (0, 0, -1))
                old = ts < cutoff
            if old:                       # lines without a stamp follow the age of the line before them
                dropped += 1
            else:
                keep.append(line)
        if dropped:
            out = b"".join(keep)
            f.seek(0)
            f.write(out)
            f.truncate(len(out))
    return dropped
