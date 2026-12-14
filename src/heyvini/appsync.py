"""Keep Vini's app list in sync with what is really installed on the TV.

`cmd package query-activities` lists every launchable app (normal + TV launcher). The TV gives no human labels over ADB,
so each package gets spoken names derived from its package id, plus a small map of friendly names for well-known ones.
Names set by hand in config.toml ([tv].apps) always win."""
import json
import re
from pathlib import Path

FRIENDLY = {
    "com.android.vending": ["play store"], "com.android.tv.settings": ["settings"],
    "com.google.android.youtube.tvmusic": ["youtube music"], "com.google.android.play.games": ["play games"],
    "com.google.android.videos": ["google tv", "play movies"], "com.tcl.tv": ["live tv"],
    "com.google.android.youtube.tv": ["youtube"], "com.netflix.ninja": ["netflix"],
    "com.amazon.amazonvideo.livingroom": ["prime", "prime video"], "in.startv.hotstar": ["hotstar"],
    "com.crunchyroll.crunchyroid": ["crunchyroll"], "com.sonyliv": ["sonyliv", "sony liv"],
    "com.graymatrix.did": ["zee5", "zee 5"], "com.jio.media.jiotvplus": ["jiotv", "jio tv"],
    "com.suntv.sunnxt": ["sunnxt", "sun nxt"], "com.apple.atve.androidtv.appletv": ["appletv", "apple tv"],
    "com.mxtech.videoplayer.television": ["mxplayer", "mx player"], "com.spotify.tv.android": ["spotify"],
    "com.plexapp.android": ["plex"], "com.discoveryplus.tv.android": ["discovery plus"],
}
GENERIC = {"com", "org", "net", "in", "io", "tv", "app", "apps", "android", "google", "tcl", "main", "television",
           "livingroom", "ninja", "atve", "player", "media", "mobile", "client", "www", "co"}
# Apps that are system plumbing, not something to open by voice.
SKIP_PREFIX = ("com.tcl.", "com.mediatek", "com.android.", "com.droidlogic", "com.amlogic")   # TV-maker plumbing; names in FRIENDLY still work


def parse_activities(text):
    return sorted({m.group(1) for m in re.finditer(r"^\s+([A-Za-z0-9_.]+)/\S+\s*$", text, re.M)})


def names_for(pkg):
    if pkg in FRIENDLY:
        return FRIENDLY[pkg]
    toks = [t for t in re.split(r"[._]", pkg.lower()) if t and t not in GENERIC and not t.isdigit()]
    return [toks[-1]] if toks else []


def build(packages):
    apps = {}
    for pkg in packages:
        if pkg.startswith(SKIP_PREFIX) and pkg not in FRIENDLY:
            continue
        for n in names_for(pkg):
            apps.setdefault(n, pkg)
    return apps


def sync(tv, state_path, log=print):
    """Returns the dict of {spoken name: package} found on the TV; logs apps that are new since the last sync."""
    pkgs = set()
    for cat in ("LEANBACK_LAUNCHER", "LAUNCHER"):
        code, out = tv._adb("shell", "cmd", "package", "query-activities", "--brief", "-a", "android.intent.action.MAIN",
                            "-c", f"android.intent.category.{cat}", timeout=15)
        if code == 0:
            pkgs |= set(parse_activities(out))
    if not pkgs:
        return None
    found = build(pkgs)
    state = Path(state_path)
    try:
        old = json.loads(state.read_text())
    except (OSError, ValueError):
        old = None
    if old is not None:
        for n in sorted(set(found) - set(old)):
            log(f"new app on the TV: {n}")
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps(found, indent=1, sort_keys=True))
    return found
