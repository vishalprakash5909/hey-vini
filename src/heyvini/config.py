import tomllib
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[2]


def load(path=None):
    """Load config.local.toml if present, else config.example.toml. Relative model paths resolve to the app dir."""
    p = Path(path) if path else None
    if p is None:
        p = APP_DIR / "config.local.toml"
        if not p.exists():
            p = APP_DIR / "config.example.toml"
    with open(p, "rb") as f:
        cfg = tomllib.load(f)
    m = Path(cfg["stt"]["model"])
    if not m.is_absolute():
        cfg["stt"]["model"] = str(APP_DIR / m)
    cfg["_path"] = str(p)
    return cfg
