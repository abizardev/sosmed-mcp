"""SQLite state: action log, per-day quota counts, account status."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

RETENTION_DAYS = 90

SCHEMA = """
CREATE TABLE IF NOT EXISTS actions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL,
  platform TEXT NOT NULL,
  account TEXT NOT NULL,
  action TEXT NOT NULL,
  target TEXT,
  ok INTEGER NOT NULL,
  dry_run INTEGER NOT NULL DEFAULT 0,
  detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_actions_day ON actions(platform, account, action, ts);
CREATE TABLE IF NOT EXISTS accounts (
  platform TEXT NOT NULL,
  account TEXT NOT NULL,
  status TEXT NOT NULL,
  updated REAL NOT NULL,
  PRIMARY KEY (platform, account)
);
"""


def _day_start() -> float:
    return time.mktime(time.strptime(time.strftime("%Y-%m-%d"), "%Y-%m-%d"))


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.executescript(SCHEMA)
        self.db.execute("DELETE FROM actions WHERE ts < ?", (time.time() - RETENTION_DAYS * 86400,))
        self.db.commit()

    def log(
        self,
        platform: str,
        account: str,
        action: str,
        target: str,
        *,
        ok: bool,
        dry_run: bool = False,
        detail: str = "",
    ) -> None:
        self.db.execute(
            "INSERT INTO actions(ts, platform, account, action, target, ok, dry_run, detail)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (time.time(), platform, account, action, target, int(ok), int(dry_run), detail),
        )
        self.db.commit()

    def today_count(self, platform: str, account: str, action: str) -> int:
        # Only real landings count: dry-run rows, failed attempts and no-op "already liked" likes do not.
        row = self.db.execute(
            "SELECT COUNT(*) FROM actions WHERE platform=? AND account=? AND action=?"
            " AND dry_run=0 AND ok=1 AND NOT (action='like' AND detail='already liked')"
            " AND ts>=?",
            (platform, account, action, _day_start()),
        ).fetchone()
        return int(row[0])

    def set_status(self, platform: str, account: str, status: str) -> None:
        self.db.execute(
            "INSERT INTO accounts(platform, account, status, updated) VALUES(?,?,?,?)"
            " ON CONFLICT(platform, account) DO UPDATE SET status=excluded.status, updated=excluded.updated",
            (platform, account, status, time.time()),
        )
        self.db.commit()

    def status(self, platform: str, account: str) -> str:
        row = self.db.execute(
            "SELECT status FROM accounts WHERE platform=? AND account=?", (platform, account)
        ).fetchone()
        return str(row[0]) if row else "ok"

    def recent(self, limit: int = 20) -> list[dict]:
        rows = self.db.execute(
            "SELECT ts, platform, account, action, target, ok, dry_run, detail"
            " FROM actions ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [
            {
                "ts": r[0],
                "platform": r[1],
                "account": r[2],
                "action": r[3],
                "target": r[4],
                "ok": bool(r[5]),
                "dry_run": bool(r[6]),
                "detail": r[7],
            }
            for r in rows
        ]

    def close(self) -> None:
        self.db.close()
