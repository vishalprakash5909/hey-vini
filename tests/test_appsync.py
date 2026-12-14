from heyvini import appsync

OUT = """3 activities found:
  Activity #0:
    priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true
    com.android.vending/com.google.android.finsky.tvmainactivity.TvMainActivity
  Activity #1:
    com.newstreaming.livingroom/.Main
  Activity #2:
    com.tcl.dashboard/.MainActivity
"""


def test_parse_and_names(tmp_path):
    pk = appsync.parse_activities(OUT)
    assert pk == ["com.android.vending", "com.newstreaming.livingroom", "com.tcl.dashboard"]
    apps = appsync.build(pk)
    assert apps["play store"] == "com.android.vending" and apps["newstreaming"] == "com.newstreaming.livingroom"
    assert "dashboard" not in apps          # TCL plumbing is skipped


def test_sync_reports_new_apps(tmp_path):
    class T:
        def __init__(self, out): self.out = out
        def _adb(self, *a, timeout=10): return 0, self.out
    logs = []
    st = tmp_path / "s.json"
    appsync.sync(T(OUT), st, logs.append)
    assert logs == []                       # first run: nothing to compare
    appsync.sync(T(OUT + "    com.brand.newapp/.Main\n"), st, logs.append)
    assert logs == ["new app on the TV: newapp"]
