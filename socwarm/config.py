"""Config for socwarm: pacing, quotas, account names, dry_run switch."""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(os.environ.get("SOCWARM_HOME") or Path(__file__).resolve().parent.parent)
DATA_DIR = ROOT / "data"
PROFILES_DIR = DATA_DIR / "profiles"
DB_PATH = DATA_DIR / "socwarm.db"
CONFIG_PATH = ROOT / "config.json"

PLATFORMS = ("instagram", "threads", "facebook", "x", "tiktok")

DEFAULT_LIMITS: dict[str, dict[str, int]] = {
    "instagram": {"like": 80, "comment": 15, "follow": 20, "scroll": 200},
    "threads": {"like": 100, "comment": 20, "follow": 20, "scroll": 200},
    "facebook": {"like": 100, "comment": 20, "follow": 20, "scroll": 200},
    "x": {"like": 150, "comment": 20, "follow": 20, "scroll": 200},
    "tiktok": {"like": 100, "comment": 10, "follow": 20, "scroll": 200},
}


class Config:
    def __init__(self, path: Path = CONFIG_PATH):
        self.path = path
        raw: dict = {}
        if path.exists():
            raw = json.loads(path.read_text())
        self._raw = raw
        pacing = raw.get("pacing", {})
        self.dry_run = bool(raw.get("dry_run", True))
        self.headless = bool(raw.get("headless", False))
        self.min_gap = float(pacing.get("min_gap", 2.5))
        self.jitter = float(pacing.get("jitter", 3.0))
        self.dwell = [float(x) for x in pacing.get("dwell", [2, 8])]
        self.cooldown_every = int(pacing.get("cooldown_every", 25))
        self.cooldown = [float(x) for x in pacing.get("cooldown", [30, 120])]
        overrides = raw.get("limits", {})
        self.limits = {p: {**DEFAULT_LIMITS[p], **overrides.get(p, {})} for p in PLATFORMS}
        accounts = raw.get("accounts", {})
        self.accounts = {p: accounts.get(p, "main") for p in PLATFORMS}
        browser = raw.get("browser", {})
        # Extra Chromium launch args and env for headed runs, e.g. a Wayland compositor socket.
        self.launch_args = [str(x) for x in browser.get("args", [])]
        self.launch_env = {str(k): str(v) for k, v in browser.get("env", {}).items()}
        if not path.exists():
            self.save()

    def save(self) -> None:
        # Update known keys in place so extra keys a user added survive a save.
        self._raw["dry_run"] = self.dry_run
        self._raw["headless"] = self.headless
        self._raw["pacing"] = {
            "min_gap": self.min_gap,
            "jitter": self.jitter,
            "dwell": self.dwell,
            "cooldown_every": self.cooldown_every,
            "cooldown": self.cooldown,
        }
        self._raw["limits"] = self.limits
        self._raw["accounts"] = self.accounts
        self._raw["browser"] = {"args": self.launch_args, "env": self.launch_env}
        self.path.write_text(json.dumps(self._raw, indent=2) + "\n")

    def set_dry_run(self, value: bool) -> None:
        self.dry_run = value
        self.save()
