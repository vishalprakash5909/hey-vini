import os, time
from heyvini import logtrim


def stamp(ts):
    return time.strftime("%Y-%m-%d %H:%M:%S ", time.localtime(ts))


def test_trim_keeps_recent_and_inode_and_append_writer(tmp_path):
    now = time.time()
    p = tmp_path / "x.log"
    p.write_text(stamp(now - 9 * 86400) + "old a\nunstamped follows old\n" + stamp(now - 8 * 86400) + "old b\n"
                 + stamp(now - 3600) + "new a\ncontinuation of new\n" + stamp(now) + "new b\n")
    w = open(p, "ab", buffering=0)               # stands in for launchd's append-mode stdout
    inode = os.stat(p).st_ino
    assert logtrim.trim(p, 7, now) == 3
    w.write((stamp(now) + "after trim\n").encode())
    assert os.stat(p).st_ino == inode
    lines = p.read_text().splitlines()
    assert [l for l in lines if l.startswith("20")] and len(lines) == 4
    assert lines[0].endswith("new a") and lines[1] == "continuation of new" and lines[3].endswith("after trim")
    assert "old" not in p.read_text() and "\x00" not in p.read_text()


def test_missing_file_ok(tmp_path):
    assert logtrim.trim(tmp_path / "nope.log") == 0
