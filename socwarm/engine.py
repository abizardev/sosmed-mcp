"""Warmup engine: human pacing, dwell, daily quota, dry-run, challenge stop."""
from __future__ import annotations

import asyncio
import random
import time
from typing import Awaitable, Callable

from .config import Config
from .platform.base import ChallengeDetected
from .store import Store

WRITE_ACTIONS = {"like", "comment", "follow"}


class QuotaExceeded(RuntimeError):
    pass


class Engine:
    def __init__(self, cfg: Config, store: Store):
        self.cfg = cfg
        self.store = store
        # One lock for the whole browser side: write actions, feed reads, login, status.
        self.lock = asyncio.Lock()
        self._last = 0.0
        self._since_cooldown = 0

    async def _pace(self) -> None:
        now = time.monotonic()
        gap = max(0.0, self.cfg.min_gap - (now - self._last))
        await asyncio.sleep(gap + random.uniform(0, self.cfg.jitter))

    def _raise_if_blocked(self, platform: str, account: str) -> None:
        if self.store.status(platform, account) == "blocked":
            raise ChallengeDetected(
                f"{platform}/{account} blocked: solve challenge manually, then call reset_account"
            )

    async def run(
        self,
        platform: str,
        account: str,
        action: str,
        target: str,
        fn: Callable[[], Awaitable[tuple[bool, str]]],
    ) -> dict:
        write = action in WRITE_ACTIONS
        self._raise_if_blocked(platform, account)
        if write and self.cfg.dry_run:
            self.store.log(platform, account, action, target, ok=True, dry_run=True, detail="dry_run")
            return {"ok": True, "dry_run": True, "detail": "dry_run: logged, not sent"}

        async with self.lock:
            self._raise_if_blocked(platform, account)
            # A limit of 0 disables the action; an absent action has no cap.
            limit = self.cfg.limits[platform].get(action)
            used = self.store.today_count(platform, account, action)
            if limit is not None and used >= limit:
                raise QuotaExceeded(f"{platform}/{account} {action} quota reached {used}/{limit}")

            await self._pace()
            if write:
                await asyncio.sleep(random.uniform(*self.cfg.dwell))
            try:
                ok, detail = await fn()
            except ChallengeDetected as exc:
                self.store.set_status(platform, account, "blocked")
                self.store.log(platform, account, action, target, ok=False, detail=str(exc))
                raise
            except Exception as exc:
                # A browser error (click timeout, missing page) is a failed action, not a server crash.
                ok = False
                detail = f"{type(exc).__name__}: {str(exc).splitlines()[0][:200]}"
            finally:
                self._last = time.monotonic()
            self.store.log(platform, account, action, target, ok=ok, detail=detail)
            self._since_cooldown += 1
            if self.cfg.cooldown_every and self._since_cooldown % self.cfg.cooldown_every == 0:
                await asyncio.sleep(random.uniform(*self.cfg.cooldown))
        return {"ok": ok, "detail": detail}
