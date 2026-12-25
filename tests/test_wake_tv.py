import numpy as np
import pytest
from heyvini import wake, audio
from heyvini.tv import TV, wol_packet

PH = ["hey vini", "hey vinny", "hey winnie", "a vini"]


@pytest.mark.parametrize("text,woke,rest", [
    ("Hey Vini", True, ""),
    ("Hey, Vinny!", True, ""),
    ("hey winnie turn off the tv", True, "turn off the tv"),
    ("Hey Vini, volume up.", True, "volume up"),
    ("heyvini open youtube", True, "open youtube"),
    ("hey google", False, ""),
    ("turn off the tv", False, ""),
    ("the weather is nice today hey vini", False, ""),
    ("", False, ""),
])
def test_wake(text, woke, rest):
    assert wake.match_wake(text, PH) == (woke, rest)


class Fake:
    def __init__(self, vol=12, state="device"):
        self.calls, self.vol, self.state, self.muted = [], vol, state, False

    def __call__(self, argv, timeout=10):
        self.calls.append(argv)
        a = " ".join(argv)
        if "get-state" in a:
            return 0, self.state
        if "--get" in a:
            return 0, f"Volume is {self.vol}"
        if "dumpsys" in a and "audio" in a:
            return 0, "- STREAM_MUSIC:\n   Muted: %s\n   Muted Internally: false" % ("true" if self.muted else "false")
        if "dumpsys" in a:
            return 0, "  mCurrentFocus=Window{abc u0 %s/com.x.Main}" % getattr(self, "fg", "com.google.android.apps.tv.launcherx")
        if "monkey" in a and "LAUNCHER" in a and "LEANBACK" not in a and "leanbackonly" in a:
            return 0, "** No activities found to run, monkey aborted."
        if "monkey" in a or " am " in " " + a + " ":
            self.fg = argv[argv.index("-p") + 1]
        if "keyevent" in a:      # the real TV ignores `--set`; volume keys move it by 3
            for code in argv[argv.index("keyevent") + 1:]:
                if code == "164":
                    self.muted = not self.muted
                self.vol += 3 if code == "24" else -3 if code == "25" else 0
        if "connect" in a and "-s" not in argv:
            return 0, "connected to x"
        return 0, ""


CFG = {"host": "192.168.1.50", "adb_port": 5555, "mac": "00:00:00:00:00:00", "duck_volume": 1, "max_volume": 20,
       "apps": {"youtube": "com.google.android.youtube.tv", "netflix": "com.netflix.ninja"}}


def tv(fake):
    return TV(CFG, runner=fake, sleeper=lambda s: None, log=lambda m: None)


def test_every_call_targets_only_the_configured_tv():
    f = Fake(); t = tv(f)
    t.execute({"action": "open_app", "app": "netflix"}); t.execute({"action": "volume_up", "steps": 2})
    for argv in f.calls:
        if argv[1] == "-s":
            assert argv[2] == "192.168.1.50:5555"
    assert any("com.netflix.ninja" in c for c in sum(f.calls, []))


def test_search_is_single_quoted_and_encoded():
    f = Fake(); t = tv(f)
    t.execute({"action": "search", "app": "youtube", "query": "a & b; rm -rf /'x"})
    cmd = [c for c in f.calls if "am" in c][0]
    url = cmd[-1]
    assert url.startswith("'https://www.youtube.com/results?search_query=") and url.endswith("'")
    inner = url[1:-1]
    assert not any(ch in inner[len("https://www.youtube.com/results?search_query="):] for ch in " &;'\"`$")


def test_wake_mutes_and_command_unmutes_before_acting():
    f = Fake(vol=12); t = tv(f)
    t.duck(); assert f.muted
    t.execute({"action": "volume_up", "steps": 1})
    assert not f.muted and f.vol == 15          # un-muted, then the action ran


def test_restore_unmutes_if_no_command():
    f = Fake(); t = tv(f)
    t.duck(); assert f.muted
    t.restore(); assert not f.muted


def test_already_muted_tv_is_left_muted():
    f = Fake(); f.muted = True; t = tv(f)
    t.duck(); t.execute({"action": "volume_up", "steps": 1}); t.restore()
    assert f.muted


def test_user_unmute_while_listening_is_respected():
    f = Fake(); t = tv(f)
    t.duck(); f.muted = False          # Vi un-mutes with the remote
    t.restore()
    assert not f.muted                 # no second toggle (which would mute it again)


def test_mute_and_unmute_commands_follow_the_real_state():
    f = Fake(); t = tv(f)
    t.execute({"action": "mute"}); assert f.muted
    t.execute({"action": "mute"}); assert f.muted
    t.execute({"action": "unmute"}); assert not f.muted


def test_unreachable_tv_message_and_no_command():
    f = Fake(state="offline")
    f2 = lambda argv, timeout=10: (1, "unable to connect") if "connect" in argv else f(argv, timeout)
    t = TV(CFG, runner=f2, sleeper=lambda s: None, log=lambda m: None)
    assert "can't reach" in t.execute({"action": "volume_up", "steps": 1}).lower()


def test_wol_packet():
    p = wol_packet("00:00:00:00:00:00")
    assert len(p) == 102 and p[:6] == b"\xff" * 6 and p[6:12] == bytes.fromhex("000000000000")


def test_segmenter_cuts_speech():
    s = audio.Segmenter(threshold=0.01)
    out = []
    loud = np.full(480, 0.1, dtype="float32"); quiet = np.zeros(480, dtype="float32")
    for b in [quiet] * 5 + [loud] * 20 + [quiet] * 25:
        r = s.feed(b)
        if r is not None:
            out.append(r)
    assert len(out) == 1 and len(out[0]) >= 20 * 480


def test_segmenter_ignores_blip():
    s = audio.Segmenter(threshold=0.01)
    out = [s.feed(b) for b in [np.full(480, 0.1, dtype="float32")] * 2 + [np.zeros(480, dtype="float32")] * 25]
    assert all(r is None for r in out)


def test_voice_volume_capped():
    f = Fake(); t = tv(f)
    t.execute({"action": "volume_set", "level": 100})
    assert t.to_screen(f.vol) == 20          # capped at bar 20


def test_open_app_verified_and_failure_reported():
    f = Fake(); t = tv(f)
    assert t.execute({"action": "open_app", "app": "netflix"}) == "Opening netflix."
    f2 = Fake(); t2 = tv(f2)
    f2.fg = "x"
    orig = f2.__call__
    def never_opens(argv, timeout=10):
        r = orig(argv, timeout)
        if "-p" in argv and ("monkey" in argv): f2.fg = "com.other"
        return r
    t2 = TV(CFG, runner=never_opens, sleeper=lambda s: None, log=lambda m: None)
    assert "doesn't look open" in t2.execute({"action": "open_app", "app": "netflix"})


def test_bar_number_conversion():
    assert [TV.to_android(n) for n in (0, 1, 2, 6)] == [0, 2, 5, 17]
    assert [TV.to_screen(x) for x in (0, 2, 5, 17, 20)] == [0, 1, 2, 6, 7]
    f = Fake(vol=5); t = tv(f)
    assert t.execute({"action": "volume_set", "level": 6}) == "Volume 6."
    assert t.to_screen(f.vol) == 6


def test_leanback_only_app_falls_back():
    f = Fake(); cfg = {**CFG, "apps": {"prime": "leanbackonly.pkg"}}
    t = TV(cfg, runner=f, sleeper=lambda s: None, log=lambda m: None)
    assert t.execute({"action": "open_app", "app": "prime"}) == "Opening prime."
    assert any("LEANBACK_LAUNCHER" in " ".join(c) for c in f.calls)


def test_typing_is_one_quoted_argument():
    f = Fake(); t = tv(f)
    t.execute({"action": "type", "text": "Arijit Singh songs"})
    cmd = [c for c in f.calls if "text" in c][0]
    assert cmd[-1] == "'Arijit%sSingh%ssongs'"


def test_wol_goes_to_every_usual_target_and_is_repeated_while_waiting():
    from heyvini.tv import wol_targets
    assert wol_targets("192.168.68.56") == ["255.255.255.255", "192.168.68.255", "192.168.71.255", "192.168.68.56"]
    assert wol_targets("not-an-ip") == ["255.255.255.255"]


def test_tv_found_again_by_mac_when_the_router_gives_it_a_new_address(tmp_path):
    calls = []

    def fake(argv, timeout=10):
        calls.append(argv)
        if "get-state" in argv:
            return (0, "device\n") if "192.168.68.58:5555" in argv else (1, "")
        if "connect" in argv:
            return (0, "connected to " + argv[-1]) if argv[-1] == "192.168.68.58:5555" else (1, "failed to connect")
        return 0, ""
    cfg = dict(CFG, host="192.168.68.56", mac="AA-BB-CC-00-11-22", host_file=str(tmp_path / "h.txt"), arp=lambda mac: "192.168.68.58")
    t = TV(cfg, runner=fake, sleeper=lambda s: None, log=lambda m: None)
    assert t.ensure()
    assert t.serial == "192.168.68.58:5555" and (tmp_path / "h.txt").read_text().strip() == "192.168.68.58"
    t2 = TV(dict(cfg, host="192.168.68.56"), runner=fake, sleeper=lambda s: None, log=lambda m: None)
    assert t2.host == "192.168.68.58"                  # remembered across restarts


def test_arp_lookup_matches_macs_written_in_any_style(monkeypatch):
    import subprocess as sp
    from heyvini import tv as tvmod
    out = "? (192.168.68.58) at a:bb:cc:0:11:22 on en0 ifscope [ethernet]\n? (192.168.68.9) at 1:2:3:4:5:6 on en0 ifscope [ethernet]\n"
    monkeypatch.setattr(tvmod.subprocess, "run", lambda *a, **k: sp.CompletedProcess(a, 0, out, ""))
    assert tvmod.arp_lookup("0A-BB-CC-00-11-22") == "192.168.68.58"
    assert tvmod.arp_lookup("11:22:33:44:55:66") is None


def _moved_tv(tmp_path, arp, arp_of, sweeps, now=[1000.0]):
    def fake(argv, timeout=10):
        if "get-state" in argv:
            return (0, "device\n") if "192.168.68.58:5555" in argv else (1, "")
        if "connect" in argv:
            return (0, "connected to " + argv[-1]) if argv[-1] == "192.168.68.58:5555" else (1, "failed to connect")
        return 0, ""
    cfg = dict(CFG, host="192.168.68.56", mac="AA:BB:CC:00:11:22", host_file=str(tmp_path / "h.txt"), arp=arp, arp_of=arp_of,
               sweep=lambda: sweeps.append(1), clock=lambda: now[0])
    return TV(cfg, runner=fake, sleeper=lambda s: None, log=lambda m: None), now


def test_tv_not_in_arp_table_triggers_one_silent_sweep_then_is_found(tmp_path):
    sweeps, table = [], {}
    t, now = _moved_tv(tmp_path, lambda mac: table.get("ip"), lambda ip: None, sweeps)
    t.sweep = lambda: (sweeps.append(1), table.update(ip="192.168.68.58"))
    assert t.ensure() and t.serial == "192.168.68.58:5555" and len(sweeps) == 1


def test_sweeps_are_rate_limited_to_one_per_30_seconds(tmp_path):
    sweeps = []
    t, now = _moved_tv(tmp_path, lambda mac: None, lambda ip: None, sweeps)
    assert not t.ensure() and not t.ensure() and len(sweeps) == 1
    now[0] += 31
    assert not t.ensure() and len(sweeps) == 2


def test_a_different_device_at_the_saved_address_is_detected_by_mac(tmp_path):
    sweeps = []
    t, now = _moved_tv(tmp_path, lambda mac: "192.168.68.58", lambda ip: "de:ad:be:ef:00:01", sweeps)
    assert not t.mac_ok()
    assert t.ensure() and t.host == "192.168.68.58"


def test_local_hosts_stay_within_private_small_networks(monkeypatch):
    import subprocess as sp
    from heyvini import tv as tvmod
    out = "inet 127.0.0.1 netmask 0xff000000\ninet 192.168.68.60 netmask 0xfffffc00 broadcast 192.168.71.255\ninet 10.0.0.5 netmask 0xff000000\n"
    monkeypatch.setattr(tvmod.subprocess, "run", lambda *a, **k: sp.CompletedProcess(a, 0, out, ""))
    h = tvmod.local_hosts()
    assert len(h) == 1021 and "192.168.68.60" not in h and "192.168.70.1" in h and not any(x.startswith("10.") for x in h)


def test_sweep_is_limited_to_the_network_that_holds_the_device(monkeypatch):
    import subprocess as sp
    from heyvini import tv as tvmod
    out = "inet 192.168.68.60 netmask 0xfffffc00\ninet 172.16.5.2 netmask 0xffffff00\n"
    monkeypatch.setattr(tvmod.subprocess, "run", lambda *a, **k: sp.CompletedProcess(a, 0, out, ""))
    h = tvmod.local_hosts(containing="192.168.68.56")
    assert len(h) == 1021 and not any(x.startswith("172.") for x in h)
